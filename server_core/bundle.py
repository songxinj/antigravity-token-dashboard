"""Zero-dependency in-memory CSS/JS bundler and live HTML template rewriter for server.py.

Composes modular `templates/` HTML partials on the fly (falling back to on-disk `index.html`
when `templates/` is absent), collapses 66+ HTTP/1.1 requests down to 1 HTML + 1
`/assets/bundle.css` + 1 `/assets/bundle.js` with automatic mtime invalidation, strong
ETag/304, and gzip compression, while preserving `file://` offline parity and `?raw=1` debugging.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from server_core.cache import (
    CachedFile,
    compress_if_beneficial,
    file_stat_sig,
    read_file_bytes_and_stat_with_retry,
)
from server_core.html_assembler import assemble_html_with_stats, has_modular_templates

_LINK_CSS_RE = re.compile(
    r'^[ \t]*<link\s+rel="stylesheet"\s+href="(assets/[^"]+\.css)"\s*/?>[ \t]*\r?$',
    re.MULTILINE,
)
_SCRIPT_JS_RE = re.compile(
    r'^[ \t]*<script\s+defer\s+src="(assets/[^"]+\.js)"\s*></script>[ \t]*\r?$',
    re.MULTILINE,
)


@dataclass(frozen=True)
class _BundleSnapshot:
    signature: tuple[tuple[str, int, int], ...]
    css: CachedFile
    js: CachedFile
    html: CachedFile
    raw_html: CachedFile


_BUNDLE_LOCK = threading.Lock()
_BUNDLE_CACHE: dict[Path, _BundleSnapshot] = {}


def clear_bundle_cache() -> None:
    """Clear in-memory asset bundle cache (used in tests)."""
    with _BUNDLE_LOCK:
        _BUNDLE_CACHE.clear()


def _extract_safe_asset_paths(base_dir: Path, raw_rels: list[str], suffix: str) -> list[tuple[str, Path]]:
    assets_root = (base_dir / "assets").resolve()
    out: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for rel in raw_rels:
        if rel in seen or ".." in rel or "\\" in rel or not rel.endswith(suffix):
            continue
        target = (base_dir / rel).resolve()
        if not target.is_relative_to(assets_root) or not target.is_file():
            continue
        seen.add(rel)
        out.append((rel, target))
    return out


def _replace_tag_block(html_text: str, pattern: re.Pattern[str], replacement_tag: str) -> str:
    matches = list(pattern.finditer(html_text))
    if not matches:
        return html_text
    first_replaced = False

    def _sub(match: re.Match[str]) -> str:
        nonlocal first_replaced
        if not first_replaced:
            first_replaced = True
            return replacement_tag
        return ""

    rewritten = pattern.sub(_sub, html_text)
    return re.sub(r"\n{3,}", "\n\n", rewritten)


def _make_cached_virtual(raw: bytes, content_type: str, tag_prefix: str) -> CachedFile:
    digest = hashlib.sha256(raw).hexdigest()[:20]
    etag = f'"{tag_prefix}-{digest}"'
    gz = compress_if_beneficial(raw, content_type)
    return CachedFile(mtime_ns=0, size=len(raw), etag=etag, raw=raw, gz=gz)


def _load_source_html_with_stats(
    base_dir: Path,
    *,
    sleep_fn: Callable[[float], None],
) -> tuple[str, tuple[tuple[str, int, int], ...]] | None:
    if has_modular_templates(base_dir):
        return assemble_html_with_stats(base_dir, include_banner=False, sleep_fn=sleep_fn)
    index_path = (base_dir / "index.html").resolve()
    if not index_path.is_file():
        return None
    raw_bytes, mtime_ns, size = read_file_bytes_and_stat_with_retry(index_path, sleep_fn=sleep_fn)
    return raw_bytes.decode("utf-8"), (("index.html", mtime_ns, size),)


def _build_bundle_snapshot(
    base_dir: Path,
    *,
    sleep_fn: Callable[[float], None],
) -> _BundleSnapshot | None:
    loaded = _load_source_html_with_stats(base_dir, sleep_fn=sleep_fn)
    if loaded is None:
        return None
    html_text, html_stats = loaded
    css_rels = [m.group(1) for m in _LINK_CSS_RE.finditer(html_text)]
    js_rels = [m.group(1) for m in _SCRIPT_JS_RE.finditer(html_text)]
    css_files = _extract_safe_asset_paths(base_dir, css_rels, ".css")
    js_files = _extract_safe_asset_paths(base_dir, js_rels, ".js")
    if not css_files or not js_files:
        return None

    sig_parts: list[tuple[str, int, int]] = list(html_stats)

    css_parts: list[bytes] = []
    for rel, path in css_files:
        raw, mtime_ns, size = read_file_bytes_and_stat_with_retry(path, sleep_fn=sleep_fn)
        sig_parts.append((rel, mtime_ns, size))
        css_parts.append(f"/* === {rel} === */\n".encode("utf-8"))
        css_parts.append(raw)
        css_parts.append(b"\n")
    css_raw = b"".join(css_parts)

    js_parts: list[bytes] = []
    for rel, path in js_files:
        raw, mtime_ns, size = read_file_bytes_and_stat_with_retry(path, sleep_fn=sleep_fn)
        sig_parts.append((rel, mtime_ns, size))
        js_parts.append(f"/* === {rel} === */\n".encode("utf-8"))
        js_parts.append(raw)
        js_parts.append(b"\n;\n")
    js_raw = b"".join(js_parts)

    css_cached = _make_cached_virtual(css_raw, "text/css; charset=utf-8", "css")
    js_cached = _make_cached_virtual(js_raw, "application/javascript; charset=utf-8", "js")
    css_ver = css_cached.etag.strip('"')
    js_ver = js_cached.etag.strip('"')

    rewritten_html = _replace_tag_block(
        html_text,
        _LINK_CSS_RE,
        f'  <link rel="stylesheet" href="assets/bundle.css?v={css_ver}" />',
    )
    rewritten_html = _replace_tag_block(
        rewritten_html,
        _SCRIPT_JS_RE,
        f'  <script defer src="assets/bundle.js?v={js_ver}"></script>',
    )
    html_cached = _make_cached_virtual(
        rewritten_html.encode("utf-8"),
        "text/html; charset=utf-8",
        "html",
    )
    raw_html_cached = _make_cached_virtual(
        html_text.encode("utf-8"),
        "text/html; charset=utf-8",
        "raw-html",
    )
    return _BundleSnapshot(
        signature=tuple(sig_parts),
        css=css_cached,
        js=js_cached,
        html=html_cached,
        raw_html=raw_html_cached,
    )


def _is_snapshot_fresh(
    base_dir: Path,
    snap: _BundleSnapshot,
    *,
    sleep_fn: Callable[[float], None],
) -> bool:
    for rel, old_mtime, old_size in snap.signature:
        st = file_stat_sig((base_dir / rel).resolve(), sleep_fn=sleep_fn)
        if st is None or st[0] != old_mtime or st[1] != old_size:
            return False
    return True


def get_bundled_resource(
    base_dir: Path,
    kind: str,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[CachedFile, str] | None:
    """Return `(CachedFile, content_type)` for `'html' | 'raw_html' | 'css' | 'js'` with mtime caching."""
    root = base_dir.resolve()
    with _BUNDLE_LOCK:
        cached = _BUNDLE_CACHE.get(root)
    if cached is not None and _is_snapshot_fresh(root, cached, sleep_fn=sleep_fn):
        snap = cached
    else:
        built = _build_bundle_snapshot(root, sleep_fn=sleep_fn)
        if built is None:
            return None
        with _BUNDLE_LOCK:
            existing = _BUNDLE_CACHE.get(root)
            if existing is not None and existing is not cached and _is_snapshot_fresh(root, existing, sleep_fn=sleep_fn):
                snap = existing
            else:
                _BUNDLE_CACHE[root] = built
                snap = built

    if kind == "css":
        return snap.css, "text/css; charset=utf-8"
    if kind == "js":
        return snap.js, "application/javascript; charset=utf-8"
    if kind == "html":
        return snap.html, "text/html; charset=utf-8"
    if kind == "raw_html":
        return snap.raw_html, "text/html; charset=utf-8"
    return None
