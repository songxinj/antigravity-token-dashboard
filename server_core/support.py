"""HTTP negotiation, ETag, static whitelist resolver, and compatibility facade for server.py."""

from __future__ import annotations

import hashlib
import mimetypes
import time
import urllib.parse
from collections.abc import Callable
from pathlib import Path

from server_core.cache import (  # noqa: F401
    _DB_VERSION_CACHE,
    _DB_VERSION_LOCK,
    _FILE_CACHE,
    _FILE_CACHE_LOCK,
    API_RESPONSE_CACHE,
    COMPRESSIBLE_PREFIXES,
    FILE_READ_RETRY_ATTEMPTS,
    GZIP_MIN_BYTES,
    MAX_API_CACHE_ENTRIES,
    MAX_FILE_CACHE_ENTRIES,
    MAX_SINGLE_FILE_CACHE_BYTES,
    MAX_TOTAL_FILE_CACHE_BYTES,
    ApiResponseCache,
    CachedApiResponse,
    CachedFile,
    TransientFileLockError,
    clear_file_cache,
    clear_file_cache_under,
    compress_if_beneficial,
    file_stat_sig,
    get_cached_file,
    get_dashboard_data_version,
    invalidate_db_version_cache,
    is_compressible,
    is_transient_win_lock,
    prime_db_version_cache,
    read_file_bytes_and_stat_with_retry,
    read_file_bytes_with_retry,
)
from server_core.reload import (  # noqa: F401
    COLLECTOR_SUBMODULE_ORDER,
    MODULE_RWLOCK,
    CompiledCollectBundle,
    ReadWriteLock,
    collect_watch_sig,
    compile_isolated_collect_sources,
    exec_compiled_collect_module,
    format_code_sig,
    load_isolated_collect_module,
)

EXTENSIONS_MAP: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".woff2": "font/woff2",
}

ALLOWED_ASSET_EXTENSIONS = frozenset((".css", ".js"))


def _parse_gzip_qvalue(params: list[str]) -> float:
    q_val = 1.0
    for param in params:
        if param.startswith("q="):
            try:
                q_val = float(param[2:].strip())
            except ValueError:
                return 0.0
    return q_val


def accepts_gzip(header_val: str | None) -> bool:
    """Return True if Accept-Encoding allows gzip (respecting q=0 opt-out)."""
    if not header_val:
        return False
    for raw_part in header_val.split(","):
        parts = [p.strip().lower() for p in raw_part.split(";") if p.strip()]
        if parts and parts[0] == "gzip":
            return _parse_gzip_qvalue(parts[1:]) > 0.0
    return False


def etag_matches(if_none_match: str | None, current_etag: str) -> bool:
    """Check whether If-None-Match header matches current_etag."""
    if not if_none_match:
        return False
    stripped = if_none_match.strip()
    if stripped == "*":
        return True
    norm_cur = current_etag.strip()
    if norm_cur.startswith("W/"):
        norm_cur = norm_cur[2:].strip()
    for token in stripped.split(","):
        cand = token.strip()
        if cand.startswith("W/"):
            cand = cand[2:].strip()
        if cand == norm_cur:
            return True
    return False


def canonical_query_str(raw_query: str) -> str:
    """Legacy query string normalizer (prefer `normalize_http_query_params` for API keys)."""
    canon_pairs = sorted(urllib.parse.parse_qsl(raw_query, keep_blank_values=False))
    return urllib.parse.urlencode(canon_pairs)


def make_api_etag(
    data_version: str,
    route_key: str,
    canon_qs: str,
    *,
    code_sig: str = "",
    extra: str = "",
) -> str:
    raw = f"{data_version}|{code_sig}|{route_key}|{canon_qs}|{extra}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f'"{digest}"'


def guess_content_type(file_path: Path) -> str:
    ext = file_path.suffix.lower()
    if ext in EXTENSIONS_MAP:
        return EXTENSIONS_MAP[ext]
    ctype, _ = mimetypes.guess_type(str(file_path))
    return ctype or "application/octet-stream"


def _stat_whitelisted_target(
    target: Path,
    not_found_msg: str,
    *,
    sleep_fn: Callable[[float], None],
) -> tuple[int, Path | None, str]:
    try:
        sig = file_stat_sig(target, sleep_fn=sleep_fn, raise_on_lock=True)
    except TransientFileLockError:
        return 503, None, "资源正在同步更新中，请稍后重试"
    if sig is None:
        return 404, None, not_found_msg
    return 200, target, ""


def _resolve_asset_static(
    unquoted: str,
    base_dir: Path,
    *,
    sleep_fn: Callable[[float], None],
) -> tuple[int, Path | None, str]:
    rel = unquoted[len("/assets/") :]
    if not rel or rel.endswith("/") or rel.startswith("/") or "//" in rel:
        return 403, None, "禁止目录浏览"
    assets_root = (base_dir / "assets").resolve()
    target = (assets_root / rel).resolve()
    if not target.is_relative_to(assets_root) or target == assets_root:
        return 403, None, "禁止访问该路径"
    if target.suffix.lower() not in ALLOWED_ASSET_EXTENSIONS:
        return 403, None, "禁止访问该文件类型"
    status, found, err = _stat_whitelisted_target(target, "静态资源不存在", sleep_fn=sleep_fn)
    if status == 404:
        try:
            if target.is_dir():
                return 403, None, "禁止目录浏览"
        except OSError:
            pass
    return status, found, err


def resolve_whitelisted_static(
    raw_path: str,
    *,
    base_dir: Path,
    out_dir: Path,
    is_cross_site: bool,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[int, Path | None, str]:
    """Resolve a GET/HEAD path strictly against the static whitelist."""
    unquoted = urllib.parse.unquote(raw_path)
    if "\x00" in unquoted or "\\" in unquoted:
        return 403, None, "禁止访问该路径"
    segments = unquoted.split("/")
    if ".." in segments or "." in segments:
        return 403, None, "禁止访问该路径"

    if unquoted == "/favicon.ico":
        target = (base_dir / "favicon.ico").resolve()
        st, found, err = _stat_whitelisted_target(target, "", sleep_fn=sleep_fn)
        return (204, None, "") if st == 404 else (st, found, err)
    if unquoted.startswith("/assets/"):
        return _resolve_asset_static(unquoted, base_dir, sleep_fn=sleep_fn)
    return 403, None, "禁止访问未授权路径"
