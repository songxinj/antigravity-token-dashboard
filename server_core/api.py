"""SQLite read API execution and `/api/sync` response packaging for server.py."""

from __future__ import annotations

import json
import sys
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from server_core import support as sup


@dataclass(frozen=True)
class ApiExecutionResult:
    status: int = 200
    error_msg: str = ""
    not_modified_etag: str | None = None
    entry: sup.CachedApiResponse | None = None
    exception_logged: bool = False


def match_sqlite_route(path: str) -> str:
    if path == "/api/meta":
        return "meta"
    if path == "/api/overview":
        return "overview"
    if path == "/api/conversations":
        return "convs"
    if path == "/api/export/conversations.csv":
        return "export_csv"
    if path.startswith("/api/conversations/"):
        return "detail"
    return ""


def compute_sqlite_api_response(
    mod: Any,
    db_path: Path,
    route_kind: str,
    conv_id: str,
    params: Any,
    route_key: str,
    canon_qs: str,
    data_version: str,
    *,
    code_sig: str,
    extra_tag: str = "",
    live_sync_ms: int | None = None,
) -> tuple[sup.CachedApiResponse, str] | None:
    """Execute read-only SQLite query and package (CachedApiResponse, actual_data_version)."""
    extra_hdrs: tuple[tuple[str, str], ...] = ()
    eff_extra = extra_tag
    if route_kind == "export_csv":
        raw_bytes, actual_ver = mod.export_conversations_csv(db_path, params)
        ct = "text/csv; charset=utf-8"
        extra_hdrs = (("Content-Disposition", 'attachment; filename="antigravity-conversations.csv"'),)
        ver = actual_ver or data_version
    else:
        if route_kind == "meta":
            payload = mod.query_meta(db_path)
            if live_sync_ms is not None:
                payload = dict(payload)
                payload["last_sync_ms"] = live_sync_ms
        elif route_kind == "overview":
            payload = mod.query_overview(db_path, params)
            # Single-day `preset=all` / open-ended range hitting today depends on `now_ts`:
            # vary ETag per 60s bucket so stale early-day buckets are never cached or 304'd.
            if (
                isinstance(payload, dict)
                and (payload.get("trend") or {}).get("mode") == "today"
                and '"now":' not in canon_qs
            ):
                raw_now = getattr(params, "now_ts", None)
                q_now = ((int(raw_now) if isinstance(raw_now, (int, float)) else int(time.time())) // 60) * 60
                eff_extra = f"{extra_tag}|today:{q_now}" if extra_tag else f"today:{q_now}"
        elif route_kind == "convs":
            payload = mod.query_conversations(db_path, params)
        else:
            payload = mod.query_conversation_detail(db_path, conv_id, params)
            if payload is None:
                return None
        ver = str(payload.get("data_version") or data_version)
        raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ct = "application/json; charset=utf-8"

    etag = sup.make_api_etag(ver, route_key, canon_qs, code_sig=code_sig, extra=eff_extra)
    gz = sup.compress_if_beneficial(raw_bytes, ct)
    return sup.CachedApiResponse(etag=etag, content_type=ct, extra_headers=extra_hdrs, raw=raw_bytes, gz=gz), ver


def execute_sqlite_api_request(
    *,
    path: str,
    raw_query: str,
    route_kind: str,
    conv_id: str,
    if_none_match: str | None,
    out_dir: Path,
    live_sync_ms: int | None,
    get_module_and_sig: Callable[[], tuple[Any, tuple[tuple[str, int, int], ...] | None]],
    sleep_fn: Callable[[float], None] = time.sleep,
    log_exception: Callable[[str], None] | None = None,
) -> ApiExecutionResult:
    """Run a SQLite read API under MODULE_RWLOCK.read() with canonical ETag & TOCTOU-safe LRU."""
    qs = urllib.parse.parse_qs(raw_query, keep_blank_values=False)

    with sup.MODULE_RWLOCK.read():
        mod, stat_sig = get_module_and_sig()
        code_sig = sup.format_code_sig(stat_sig)
        param_err_cls = getattr(mod, "QueryParamError", ValueError)

        params = None
        if route_kind != "meta":
            parse_fn = getattr(mod, "parse_query_params", None)
            if not callable(parse_fn):
                return ApiExecutionResult(status=500, error_msg="查询引擎未就绪")
            try:
                params = parse_fn(qs)
            except param_err_cls as exc:
                return ApiExecutionResult(status=400, error_msg=str(exc))

        norm_fn = getattr(mod, "normalize_http_query_params", None)
        if not callable(norm_fn):
            qc_mod = sys.modules.get("collector.query_common")
            norm_fn = getattr(qc_mod, "normalize_http_query_params", None) if qc_mod is not None else None
        if callable(norm_fn):
            params, canon_qs = norm_fn(route_kind, params)
        else:
            canon_qs = "" if route_kind == "meta" else sup.canonical_query_str(raw_query)

        db_path = (out_dir / getattr(mod, "DB_FILENAME", "dashboard.sqlite")).resolve()
        gen_before = sup.API_RESPONSE_CACHE.db_generation(db_path)
        data_version = sup.get_dashboard_data_version(db_path, mod, sleep_fn=sleep_fn)
        if data_version is None:
            return ApiExecutionResult(status=404, error_msg="dashboard.sqlite 不存在，请先执行同步")

        route_key = f"detail:{conv_id}" if route_kind == "detail" else path
        meta_sync_ms = live_sync_ms if route_kind == "meta" else None
        extra_tag = f"sync:{meta_sync_ms}" if route_kind == "meta" else ""
        expected_etag = sup.make_api_etag(
            data_version, route_key, canon_qs, code_sig=code_sig, extra=extra_tag
        )
        if route_kind != "detail" and sup.etag_matches(if_none_match, expected_etag):
            return ApiExecutionResult(status=304, not_modified_etag=expected_etag)

        use_cache = route_kind != "export_csv"
        cache_key = (db_path, data_version, code_sig, route_key, canon_qs, extra_tag)
        if use_cache:
            cached = sup.API_RESPONSE_CACHE.get(cache_key)
            if cached is not None:
                return ApiExecutionResult(status=200, entry=cached)

        try:
            res = compute_sqlite_api_response(
                mod,
                db_path,
                route_kind,
                conv_id,
                params,
                route_key,
                canon_qs,
                data_version,
                code_sig=code_sig,
                extra_tag=extra_tag,
                live_sync_ms=meta_sync_ms,
            )
            if res is None:
                return ApiExecutionResult(status=404, error_msg="未找到该会话")
            entry, actual_ver = res
            if use_cache:
                if actual_ver != data_version:
                    # Sync replaced DB mid-flight: never store V2 response under V1 key.
                    sup.invalidate_db_version_cache(db_path)
                elif entry.etag == expected_etag:
                    sup.API_RESPONSE_CACHE.put_if_generation(cache_key, entry, db_path, gen_before)
            return ApiExecutionResult(status=200, entry=entry)
        except FileNotFoundError:
            return ApiExecutionResult(status=404, error_msg="dashboard.sqlite 不存在，请先执行同步")
        except param_err_cls as exc:
            return ApiExecutionResult(status=400, error_msg=str(exc))
        except Exception:
            if log_exception is not None:
                log_exception(f"sqlite api failed ({path})")
            return ApiExecutionResult(status=500, error_msg="查询数据失败，请稍后重试", exception_logged=True)


def parse_sync_full_flag(raw_query: str, body_bytes: bytes) -> bool:
    """Parse full-sync flag from `?full=1|true` query param or JSON body `{"full": true}`."""
    if raw_query:
        for raw_val in urllib.parse.parse_qs(raw_query, keep_blank_values=False).get("full", []):
            val = raw_val.strip().lower()
            if val in ("1", "true", "yes"):
                return True
            if val in ("0", "false", "no"):
                return False
    if body_bytes and body_bytes.strip():
        try:
            parsed = json.loads(body_bytes.decode("utf-8"))
            if isinstance(parsed, dict):
                flag = parsed.get("full")
                if isinstance(flag, bool):
                    return flag
                if isinstance(flag, int) and flag in (0, 1):
                    return bool(flag)
                if isinstance(flag, str) and flag.strip().lower() in ("1", "true", "yes"):
                    return True
        except Exception:
            pass
    return False


def parse_sync_offline_flag(raw_query: str, body_bytes: bytes, default: bool = True) -> bool:
    """Parse optional offline-bundle flag (`?offline=0|1` or JSON `{"offline": false}`)."""
    if raw_query:
        for raw_val in urllib.parse.parse_qs(raw_query, keep_blank_values=False).get("offline", []):
            val = raw_val.strip().lower()
            if val in ("0", "false", "no"):
                return False
            if val in ("1", "true", "yes"):
                return True
    if body_bytes and body_bytes.strip():
        try:
            parsed = json.loads(body_bytes.decode("utf-8"))
            if isinstance(parsed, dict) and "offline" in parsed:
                flag = parsed.get("offline")
                if isinstance(flag, bool):
                    return flag
                if isinstance(flag, int) and flag in (0, 1):
                    return bool(flag)
                if isinstance(flag, str):
                    s = flag.strip().lower()
                    if s in ("0", "false", "no"):
                        return False
                    if s in ("1", "true", "yes"):
                        return True
        except Exception:
            pass
    return default


def parse_pricing_sync_families(body_bytes: bytes) -> list[str]:
    """Parse optional `{"families": [...]}` JSON body for `/api/pricing/sync` safely."""
    if not body_bytes or not body_bytes.strip():
        return []
    try:
        parsed = json.loads(body_bytes.decode("utf-8"))
    except Exception:
        return []
    if not isinstance(parsed, dict):
        return []
    raw_families = parsed.get("families")
    if not isinstance(raw_families, list):
        return []
    families: list[str] = []
    seen: set[str] = set()
    for item in raw_families:
        if not isinstance(item, str):
            continue
        cleaned = " ".join(item.split()).strip()
        if not cleaned or len(cleaned) > 160 or cleaned in seen:
            continue
        seen.add(cleaned)
        families.append(cleaned)
        if len(families) >= 200:
            break
    return families


def is_allowed_loopback_host(host_header: str | None, port: int) -> bool:
    host = (host_header or "").strip().lower()
    return host in {
        "127.0.0.1", f"127.0.0.1:{port}",
        "localhost", f"localhost:{port}",
        "[::1]", f"[::1]:{port}",
    }


def is_cross_site_request(sec_fetch_site: str | None) -> bool:
    val = (sec_fetch_site or "").strip().lower()
    return bool(val) and val not in ("same-origin", "none")


def is_allowed_sync_origin(origin_header: str | None, port: int) -> bool:
    origin = (origin_header or "").strip().lower()
    if not origin:
        return True
    allowed = {f"http://127.0.0.1:{port}", f"http://localhost:{port}", f"http://[::1]:{port}"}
    if port == 80:
        allowed.update({"http://127.0.0.1", "http://localhost", "http://[::1]"})
    return origin in allowed


def read_bounded_request_body(
    headers: Any,
    rfile: Any,
    *,
    max_body_bytes: int,
) -> tuple[int, str, bytes]:
    """Read request body up to `max_body_bytes`; return `(status, error_msg, body_bytes)`.

    Status 200 means success; 400 rejects invalid/truncated Content-Length; 408 timeout;
    413 rejects chunked or oversized bodies; 0 means socket OSError (caller closes silently).
    """
    te = (headers.get("Transfer-Encoding") or "").strip().lower()
    if te and te != "identity":
        return 413, "不支持流式分块请求体", b""

    raw_len = headers.get("Content-Length")
    if not raw_len:
        return 200, "", b""
    try:
        length = int(raw_len.strip())
    except ValueError:
        return 400, "无效的 Content-Length", b""
    if length < 0:
        return 400, "无效的 Content-Length", b""
    if length > max_body_bytes:
        return 413, "请求体超过 64KB 上限", b""
    if length == 0:
        return 200, "", b""

    chunks: list[bytes] = []
    remaining = length
    try:
        while remaining > 0:
            chunk = rfile.read(min(remaining, 8192))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
    except TimeoutError as exc:
        return 408, f"TIMEOUT:{exc!r}", b""
    except OSError:
        return 0, "", b""

    if remaining > 0:
        return 400, "请求体不完整", b""
    return 200, "", b"".join(chunks)


def finalize_sync_response(
    stats: dict[str, Any],
    *,
    sync_mode: str,
    duration_ms: int,
    out_dir: Path,
    get_module_and_sig: Callable[[], tuple[Any, tuple[tuple[str, int, int], ...] | None]],
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[dict[str, Any], int]:
    """Invalidate stale caches if changed, resolve data_version, and package `/api/sync` payload."""
    elapsed_ms = int(stats.get("elapsed_ms", duration_ms))
    with sup.MODULE_RWLOCK.read():
        mod, _ = get_module_and_sig()
        db_name = getattr(mod, "DB_FILENAME", "dashboard.sqlite")
        db_path = (out_dir / db_name).resolve()
        if not stats.get("unchanged"):
            sup.invalidate_db_version_cache(db_path)
            sup.API_RESPONSE_CACHE.clear_for_db(db_path)
        sync_data_version = str(stats.get("data_version") or "")
        if not sync_data_version:
            sync_data_version = sup.get_dashboard_data_version(db_path, mod, sleep_fn=sleep_fn) or ""

    payload = {
        "ok": True,
        "mode": sync_mode,
        "unchanged": bool(stats.get("unchanged", False)),
        "data_version": sync_data_version,
        "generated_at": stats["generated_at"],
        "conversations": stats["conversations"],
        "records": stats["records"],
        "total": stats["total"],
        "duration_ms": duration_ms,
        "elapsed_ms": elapsed_ms,
        "cache_hits": int(stats.get("cache_hits", 0)),
        "cache_misses": int(stats.get("cache_misses", 0)),
    }
    return payload, elapsed_ms
