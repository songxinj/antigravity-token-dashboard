"""SQLite read API execution and `/api/sync` response packaging for `server.py`."""

from __future__ import annotations

import json
import sys
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from server_core import api_cache as sacache
from server_core import cache as scache
from server_core import http_negotiation as hneg
from server_core import reload as sreload
from server_core.request_guards import (  # noqa: F401
    is_allowed_loopback_headers,
    is_allowed_loopback_host,
    is_allowed_sync_origin,
    is_cross_site_request,
    is_json_content_type,
    parse_json_object_body,
    parse_pricing_sync_families,
    parse_sync_full_flag,
    read_bounded_request_body,
)


@dataclass(frozen=True)
class ApiExecutionResult:
    status: int = 200
    error_msg: str = ""
    not_modified_etag: str | None = None
    entry: sacache.CachedApiResponse | None = None
    exception_logged: bool = False


@dataclass(frozen=True)
class _SqliteRequestContext:
    mod: Any
    db_path: Path
    path: str
    route_kind: str
    conv_id: str
    params: Any
    route_key: str
    canon_qs: str
    data_version: str
    code_sig: str
    extra_tag: str
    meta_sync_ms: int | None
    gen_before: tuple[int, int]


def match_sqlite_route(path: str) -> str:
    routes = {
        "/api/meta": "meta",
        "/api/overview": "overview",
        "/api/heatmap": "heatmap",
        "/api/conversations": "convs",
    }
    if path in routes:
        return routes[path]
    return "detail" if path.startswith("/api/conversations/") else ""


def _quantize_now_minute(params: Any) -> int:
    raw_now = getattr(params, "now_ts", None)
    now_sec = int(raw_now) if isinstance(raw_now, (int, float)) else int(time.time())
    return (now_sec // 60) * 60


def _append_extra_tag(base_extra: str, suffix: str) -> str:
    return f"{base_extra}|{suffix}" if base_extra else suffix


def _query_heatmap_payload(mod: Any, db_path: Path, params: Any) -> dict[str, Any]:
    heatmap_fn = getattr(mod, "query_heatmap", None)
    if callable(heatmap_fn):
        return heatmap_fn(db_path, params)
    overview = mod.query_overview(db_path, params)
    return {
        "ok": True,
        "data_version": overview.get("data_version", ""),
        "generated_at": overview.get("generated_at", ""),
        "heatmap": overview.get("heatmap"),
    }


def _query_json_route_payload(
    mod: Any,
    db_path: Path,
    route_kind: str,
    conv_id: str,
    params: Any,
    canon_qs: str,
    extra_tag: str,
    live_sync_ms: int | None,
) -> tuple[dict[str, Any] | None, str]:
    if route_kind == "meta":
        payload = mod.query_meta(db_path)
        if live_sync_ms is not None:
            payload = {**payload, "last_sync_ms": live_sync_ms}
        return payload, extra_tag
    if route_kind == "overview":
        payload = mod.query_overview(db_path, params)
        if isinstance(payload, dict) and (payload.get("trend") or {}).get("mode") == "today" and '"now":' not in canon_qs:
            return payload, _append_extra_tag(extra_tag, f"today:{_quantize_now_minute(params)}")
        return payload, extra_tag
    if route_kind == "heatmap":
        return _query_heatmap_payload(mod, db_path, params), extra_tag
    if route_kind == "convs":
        return mod.query_conversations(db_path, params), extra_tag
    return mod.query_conversation_detail(db_path, conv_id, params), extra_tag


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
) -> tuple[sacache.CachedApiResponse, str, str] | None:
    """Execute read-only SQLite query and return `(CachedApiResponse, actual_ver, eff_extra)`."""
    payload, eff_extra = _query_json_route_payload(
        mod, db_path, route_kind, conv_id, params, canon_qs, extra_tag, live_sync_ms
    )
    if payload is None:
        return None
    ver = str(payload.get("data_version") or data_version)
    raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ct = "application/json; charset=utf-8"
    etag = hneg.make_api_etag(ver, route_key, canon_qs, code_sig=code_sig, extra=eff_extra)
    gz = scache.compress_if_beneficial(raw_bytes, ct)
    return sacache.CachedApiResponse(etag=etag, content_type=ct, extra_headers=(), raw=raw_bytes, gz=gz), ver, eff_extra


def _normalize_query_for_route(norm_fn: Any, route_kind: str, params: Any) -> tuple[Any, str]:
    try:
        return norm_fn(route_kind, params)
    except (ValueError, KeyError):
        if route_kind == "heatmap":
            return norm_fn("overview", params)
        raise


def _prepare_normalized_params(mod: Any, route_kind: str, raw_query: str) -> tuple[int, str, Any, str]:
    qs = urllib.parse.parse_qs(raw_query, keep_blank_values=False)
    param_err_cls = getattr(mod, "QueryParamError", ValueError)
    params = None
    if route_kind != "meta":
        parse_fn = getattr(mod, "parse_query_params", None)
        if not callable(parse_fn):
            return 500, "查询引擎未就绪", None, ""
        try:
            params = parse_fn(qs)
        except param_err_cls as exc:
            return 400, str(exc), None, ""

    norm_fn = getattr(mod, "normalize_http_query_params", None)
    if not callable(norm_fn):
        qc_mod = sys.modules.get("collector.query_common")
        norm_fn = getattr(qc_mod, "normalize_http_query_params", None) if qc_mod is not None else None
    if callable(norm_fn):
        params, canon_qs = _normalize_query_for_route(norm_fn, route_kind, params)
    else:
        canon_qs = "" if route_kind == "meta" else hneg.canonical_query_str(raw_query)
    return 200, "", params, canon_qs


def _check_pre_query_cache_or_304(ctx: _SqliteRequestContext, if_none_match: str | None) -> ApiExecutionResult | None:
    base_etag = hneg.make_api_etag(ctx.data_version, ctx.route_key, ctx.canon_qs, code_sig=ctx.code_sig, extra=ctx.extra_tag)
    base_key = (ctx.db_path, ctx.data_version, ctx.code_sig, ctx.route_key, ctx.canon_qs, ctx.extra_tag)

    if ctx.route_kind == "overview" and '"now":' not in ctx.canon_qs:
        today_extra = _append_extra_tag(ctx.extra_tag, f"today:{_quantize_now_minute(ctx.params)}")
        today_etag = hneg.make_api_etag(ctx.data_version, ctx.route_key, ctx.canon_qs, code_sig=ctx.code_sig, extra=today_extra)
        today_key = (ctx.db_path, ctx.data_version, ctx.code_sig, ctx.route_key, ctx.canon_qs, today_extra)
        if if_none_match and if_none_match.strip() != "*":
            if hneg.etag_matches(if_none_match, today_etag):
                return ApiExecutionResult(status=304, not_modified_etag=today_etag)
            if hneg.etag_matches(if_none_match, base_etag):
                return ApiExecutionResult(status=304, not_modified_etag=base_etag)
        cached = sacache.API_RESPONSE_CACHE.get_first((base_key, today_key))
        return ApiExecutionResult(status=200, entry=cached) if cached is not None else None

    if ctx.route_kind != "detail" and hneg.etag_matches(if_none_match, base_etag):
        return ApiExecutionResult(status=304, not_modified_etag=base_etag)
    cached = sacache.API_RESPONSE_CACHE.get(base_key)
    if cached is not None:
        return ApiExecutionResult(status=200, entry=cached)
    return None


def _run_and_cache_sqlite_query(
    ctx: _SqliteRequestContext,
    log_exception: Callable[[str], None] | None,
) -> ApiExecutionResult:
    param_err_cls = getattr(ctx.mod, "QueryParamError", ValueError)
    try:
        res = compute_sqlite_api_response(
            ctx.mod, ctx.db_path, ctx.route_kind, ctx.conv_id, ctx.params,
            ctx.route_key, ctx.canon_qs, ctx.data_version,
            code_sig=ctx.code_sig, extra_tag=ctx.extra_tag, live_sync_ms=ctx.meta_sync_ms,
        )
    except FileNotFoundError:
        return ApiExecutionResult(status=404, error_msg="dashboard.sqlite 不存在，请先执行同步")
    except param_err_cls as exc:
        return ApiExecutionResult(status=400, error_msg=str(exc))
    except Exception as exc:
        if scache.is_transient_win_lock(exc):
            return ApiExecutionResult(status=503, error_msg="数据库正在同步更新中，请稍后重试")
        if log_exception is not None:
            log_exception(f"sqlite api failed ({ctx.path})")
        return ApiExecutionResult(status=500, error_msg="查询数据失败，请稍后重试", exception_logged=True)

    if res is None:
        return ApiExecutionResult(status=404, error_msg="未找到该会话")
    entry, actual_ver, eff_extra = res
    if actual_ver != ctx.data_version:
        scache.invalidate_db_version_cache(ctx.db_path)
    else:
        store_key = (ctx.db_path, ctx.data_version, ctx.code_sig, ctx.route_key, ctx.canon_qs, eff_extra)
        sacache.API_RESPONSE_CACHE.put_if_generation(store_key, entry, ctx.db_path, ctx.gen_before)
    return ApiExecutionResult(status=200, entry=entry)


def execute_sqlite_api_request(
    *, path: str, raw_query: str, route_kind: str, conv_id: str,
    if_none_match: str | None, out_dir: Path, live_sync_ms: int | None,
    get_module_and_sig: Callable[[], tuple[Any, tuple[tuple[str, int, int], ...] | None]],
    sleep_fn: Callable[[float], None] = time.sleep,
    log_exception: Callable[[str], None] | None = None,
) -> ApiExecutionResult:
    """Run a SQLite read API under `MODULE_RWLOCK.read()` with canonical ETag & TOCTOU-safe LRU."""
    with sreload.MODULE_RWLOCK.read():
        mod, stat_sig = get_module_and_sig()
        prep_status, prep_err, params, canon_qs = _prepare_normalized_params(mod, route_kind, raw_query)
        if prep_status != 200:
            return ApiExecutionResult(status=prep_status, error_msg=prep_err)

        db_path = (out_dir / getattr(mod, "DB_FILENAME", "dashboard.sqlite")).resolve()
        try:
            data_version = scache.get_dashboard_data_version(db_path, mod, sleep_fn=sleep_fn)
        except scache.TransientFileLockError:
            return ApiExecutionResult(status=503, error_msg="数据库正在同步更新中，请稍后重试")
        if data_version is None:
            return ApiExecutionResult(status=404, error_msg="dashboard.sqlite 不存在，请先执行同步")

        meta_sync_ms = live_sync_ms if route_kind == "meta" else None
        ctx = _SqliteRequestContext(
            mod=mod, db_path=db_path, path=path, route_kind=route_kind, conv_id=conv_id,
            params=params, route_key=f"detail:{conv_id}" if route_kind == "detail" else path,
            canon_qs=canon_qs, data_version=data_version, code_sig=sreload.format_code_sig(stat_sig),
            extra_tag=f"sync:{meta_sync_ms}" if route_kind == "meta" else "",
            meta_sync_ms=meta_sync_ms, gen_before=sacache.API_RESPONSE_CACHE.db_generation(db_path),
        )
        fast_hit = _check_pre_query_cache_or_304(ctx, if_none_match)
        if fast_hit is not None:
            return fast_hit
        sf_key = (ctx.db_path, ctx.data_version, ctx.code_sig, ctx.route_key, ctx.canon_qs, ctx.extra_tag, ctx.gen_before)
        return sacache.API_SINGLEFLIGHT.do(sf_key, lambda: _run_and_cache_sqlite_query(ctx, log_exception))


def _try_load_inline_meta(mod: Any, db_path: Path, elapsed_ms: int) -> dict[str, Any] | None:
    query_meta_fn = getattr(mod, "query_meta", None)
    if not callable(query_meta_fn) or not db_path.is_file():
        return None
    try:
        meta_obj = query_meta_fn(db_path)
    except Exception:
        return None
    if isinstance(meta_obj, dict) and meta_obj.get("ok") is True:
        return {**meta_obj, "last_sync_ms": elapsed_ms}
    return None


def _resolve_sync_version_and_meta(
    mod: Any,
    db_path: Path,
    *,
    stats_ver: str,
    unchanged: bool,
    elapsed_ms: int,
    sleep_fn: Callable[[float], None],
) -> tuple[str, dict[str, Any] | None]:
    """Read inline `/api/meta` on changed syncs in a single SQLite pass and prime version cache."""
    inline_meta = None if unchanged else _try_load_inline_meta(mod, db_path, elapsed_ms)
    data_ver = stats_ver or (str(inline_meta.get("data_version") or "") if inline_meta else "")
    if data_ver:
        scache.prime_db_version_cache(db_path, data_ver, sleep_fn=sleep_fn)
        return data_ver, inline_meta
    try:
        data_ver = scache.get_dashboard_data_version(db_path, mod, sleep_fn=sleep_fn) or ""
    except scache.TransientFileLockError:
        data_ver = ""
    return data_ver, inline_meta


def finalize_sync_response(
    stats: dict[str, Any],
    *,
    sync_mode: str,
    duration_ms: int,
    out_dir: Path,
    get_module_and_sig: Callable[[], tuple[Any, tuple[tuple[str, int, int], ...] | None]],
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[dict[str, Any], int]:
    """Invalidate stale caches if changed, resolve data_version & inline meta, and package `/api/sync`."""
    raw_elapsed = stats.get("elapsed_ms")
    is_num = isinstance(raw_elapsed, (int, float)) and not isinstance(raw_elapsed, bool)
    elapsed_ms = max(int(raw_elapsed), duration_ms) if is_num else duration_ms
    unchanged = bool(stats.get("unchanged", False))
    with sreload.MODULE_RWLOCK.read():
        mod, _ = get_module_and_sig()
        db_path = (out_dir / getattr(mod, "DB_FILENAME", "dashboard.sqlite")).resolve()
        if not unchanged:
            scache.invalidate_db_version_cache(db_path)
            sacache.API_RESPONSE_CACHE.clear_for_db(db_path)
            scache.clear_file_cache_under(out_dir)
        sync_data_version, inline_meta = _resolve_sync_version_and_meta(
            mod, db_path, stats_ver=str(stats.get("data_version") or ""),
            unchanged=unchanged, elapsed_ms=elapsed_ms, sleep_fn=sleep_fn,
        )

    resp: dict[str, Any] = {
        "ok": True, "mode": sync_mode, "unchanged": unchanged,
        "data_version": sync_data_version, "generated_at": stats["generated_at"],
        "conversations": stats["conversations"], "records": stats["records"],
        "total": stats["total"], "duration_ms": duration_ms, "elapsed_ms": elapsed_ms,
        "cache_hits": int(stats.get("cache_hits", 0)), "cache_misses": int(stats.get("cache_misses", 0)),
    }
    if inline_meta is not None:
        resp["meta"] = inline_meta
    return resp, elapsed_ms
