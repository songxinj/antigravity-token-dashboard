"""Zero-dependency in-memory CSS/JS bundler and live HTML template rewriter for server.py.

Composes modular `templates/` HTML partials on the fly, collapsing static HTTP/1.1 requests
down to 1 HTML + 1 `/assets/bundle.css` + 1 `/assets/bundle.js` with automatic mtime
invalidation, strong ETag/304, and gzip compression, while preserving `?raw=1` debugging.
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

BUNDLE_FRESH_TTL_SEC = 0.25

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
    stat_entries: tuple[tuple[Path, int, int], ...]
    css: CachedFile
    js: CachedFile
    html: CachedFile
    raw_html: CachedFile


_BUNDLE_LOCK = threading.Lock()
_BUNDLE_CACHE: dict[Path, _BundleSnapshot] = {}
_BUNDLE_VERIFIED_MONO: dict[Path, float] = {}
_BUNDLE_INFLIGHT: dict[Path, threading.Event] = {}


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

    def _sub(_match: re.Match[str]) -> str:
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
    if not has_modular_templates(base_dir):
        return None
    return assemble_html_with_stats(base_dir, sleep_fn=sleep_fn)


def _concat_asset_group(
    files: list[tuple[str, Path]],
    separator: bytes,
    *,
    sleep_fn: Callable[[float], None],
) -> tuple[bytes, list[tuple[str, int, int]], list[tuple[Path, int, int]]]:
    parts: list[bytes] = []
    sigs: list[tuple[str, int, int]] = []
    stats: list[tuple[Path, int, int]] = []
    for rel, resolved_path in files:
        raw, mtime_ns, size = read_file_bytes_and_stat_with_retry(resolved_path, sleep_fn=sleep_fn)
        sigs.append((rel, mtime_ns, size))
        stats.append((resolved_path, mtime_ns, size))
        parts.append(f"/* === {rel} === */\n".encode("utf-8"))
        parts.append(raw)
        parts.append(separator)
    return b"".join(parts), sigs, stats


def _rewrite_bundled_html(html_text: str, css_etag: str, js_etag: str) -> str:
    css_ver = css_etag.strip('"')
    js_ver = js_etag.strip('"')
    with_css = _replace_tag_block(
        html_text,
        _LINK_CSS_RE,
        f'  <link rel="stylesheet" href="assets/bundle.css?v={css_ver}" />',
    )
    return _replace_tag_block(
        with_css,
        _SCRIPT_JS_RE,
        f'  <script defer src="assets/bundle.js?v={js_ver}"></script>',
    )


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

    html_stat_entries = [((base_dir / rel).resolve(), m_ns, sz) for rel, m_ns, sz in html_stats]
    css_raw, css_sigs, css_stats = _concat_asset_group(css_files, b"\n", sleep_fn=sleep_fn)
    js_raw, js_sigs, js_stats = _concat_asset_group(js_files, b"\n;\n", sleep_fn=sleep_fn)

    css_cached = _make_cached_virtual(css_raw, "text/css; charset=utf-8", "css")
    js_cached = _make_cached_virtual(js_raw, "application/javascript; charset=utf-8", "js")
    rewritten_html = _rewrite_bundled_html(html_text, css_cached.etag, js_cached.etag)
    html_cached = _make_cached_virtual(rewritten_html.encode("utf-8"), "text/html; charset=utf-8", "html")
    raw_html_cached = _make_cached_virtual(html_text.encode("utf-8"), "text/html; charset=utf-8", "raw-html")

    return _BundleSnapshot(
        signature=(*html_stats, *css_sigs, *js_sigs),
        stat_entries=(*html_stat_entries, *css_stats, *js_stats),
        css=css_cached,
        js=js_cached,
        html=html_cached,
        raw_html=raw_html_cached,
    )


def _is_snapshot_fresh(
    snap: _BundleSnapshot,
    *,
    sleep_fn: Callable[[float], None],
) -> bool:
    for resolved_path, old_mtime, old_size in snap.stat_entries:
        st = file_stat_sig(resolved_path, sleep_fn=sleep_fn, raise_on_lock=True)
        if st is None or st[0] != old_mtime or st[1] != old_size:
            return False
    return True


def _select_bundle_kind(snap: _BundleSnapshot, kind: str) -> tuple[CachedFile, str] | None:
    if kind == "css":
        return snap.css, "text/css; charset=utf-8"
    if kind == "js":
        return snap.js, "application/javascript; charset=utf-8"
    if kind == "html":
        return snap.html, "text/html; charset=utf-8"
    if kind == "raw_html":
        return snap.raw_html, "text/html; charset=utf-8"
    return None


def _refresh_snapshot_unlocked(
    root: Path,
    cached: _BundleSnapshot | None,
    *,
    sleep_fn: Callable[[float], None],
) -> _BundleSnapshot | None:
    if cached is not None and _is_snapshot_fresh(cached, sleep_fn=sleep_fn):
        with _BUNDLE_LOCK:
            if _BUNDLE_CACHE.get(root) is cached:
                _BUNDLE_VERIFIED_MONO[root] = time.monotonic()
        return cached

    built = _build_bundle_snapshot(root, sleep_fn=sleep_fn)
    with _BUNDLE_LOCK:
        if built is None:
            _BUNDLE_CACHE.pop(root, None)
            _BUNDLE_VERIFIED_MONO.pop(root, None)
            return None
        _BUNDLE_CACHE[root] = built
        _BUNDLE_VERIFIED_MONO[root] = time.monotonic()
        return built


def _resolve_active_snapshot(root: Path, *, sleep_fn: Callable[[float], None]) -> _BundleSnapshot | None:
    use_ttl = sleep_fn is time.sleep
    while True:
        with _BUNDLE_LOCK:
            cached = _BUNDLE_CACHE.get(root)
            verified_at = _BUNDLE_VERIFIED_MONO.get(root, 0.0)
            if cached is not None and use_ttl and (time.monotonic() - verified_at) < BUNDLE_FRESH_TTL_SEC:
                return cached
            wait_ev = _BUNDLE_INFLIGHT.get(root)
            if wait_ev is None:
                my_ev = threading.Event()
                _BUNDLE_INFLIGHT[root] = my_ev
                break
        wait_ev.wait()

    try:
        return _refresh_snapshot_unlocked(root, cached, sleep_fn=sleep_fn)
    finally:
        with _BUNDLE_LOCK:
            if _BUNDLE_INFLIGHT.get(root) is my_ev:
                _BUNDLE_INFLIGHT.pop(root, None)
        my_ev.set()


def get_bundled_resource(
    base_dir: Path,
    kind: str,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[CachedFile, str] | None:
    """Return `(CachedFile, content_type)` for `'html' | 'raw_html' | 'css' | 'js'` with mtime caching."""
    snap = _resolve_active_snapshot(base_dir.resolve(), sleep_fn=sleep_fn)
    return _select_bundle_kind(snap, kind) if snap is not None else None
