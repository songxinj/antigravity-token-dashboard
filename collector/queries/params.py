"""HTTP query parameter parsing, IANA fallback validation, and 60s ETag cache-key normalization."""

from __future__ import annotations

import json
import re
import time
from dataclasses import replace
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfoNotFoundError

from collector.queries.filters import (
    DEFAULT_PAGE_SIZE,
    MAX_FILTER_LIST_SIZE,
    MAX_MODEL_IDX,
    MAX_PAGE,
    MAX_PAGE_SIZE,
    MAX_SEARCH_LEN,
    MAX_TZ_NAME_LEN,
    MAX_WORKSPACE_NAME_LEN,
    NOW_TS_CACHE_QUANTUM_SEC,
    SORT_KEY_MAP,
    VALID_HEATMAP_SCOPES,
    VALID_PRESETS,
    QueryParamError,
    QueryParams,
)
from collector.queries.pop_bounds import _resolve_time_bounds
from collector.queries.time_math import (
    MAX_QUERY_TS,
    MIN_QUERY_TS,
    _UTC_TZ_NAMES,
    _default_tz_offset,
    _get_zoneinfo,
    _load_zoneinfo_cached,
    _local_day_str,
    _zoneinfo_tz_offset,
)

_TZ_NAME_RE = re.compile(r"^[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*$")


def _first_param(qs: dict[str, list[str]], key: str) -> str | None:
    vals = qs.get(key)
    if not vals:
        return None
    raw = str(vals[0]).strip()
    return raw if raw != "" else None


def _parse_int_param(
    qs: dict[str, list[str]],
    key: str,
    *,
    default: int | None = None,
    min_val: int | None = None,
    max_val: int | None = None,
) -> int | None:
    raw = _first_param(qs, key)
    if raw is None:
        return default
    if len(raw) > 32:
        raise QueryParamError(f"参数 {key} 超出允许范围")
    try:
        val = int(raw)
    except ValueError as exc:
        raise QueryParamError(f"参数 {key} 必须为整数") from exc
    if min_val is not None and val < min_val:
        raise QueryParamError(f"参数 {key} 不能小于 {min_val}")
    if max_val is not None and val > max_val:
        raise QueryParamError(f"参数 {key} 不能大于 {max_val}")
    return val


@lru_cache(maxsize=1)
def _has_iana_timezone_data() -> bool:
    try:
        ZoneInfo_check = _load_zoneinfo_cached("America/New_York")
        return ZoneInfo_check is not None
    except ZoneInfoNotFoundError:
        return False


def _parse_tz_param(
    qs: dict[str, list[str]],
    *,
    load_tz_fn: Any = None,
    has_iana_fn: Any = None,
) -> str:
    raw_tz = _first_param(qs, "tz")
    if raw_tz is None:
        return ""
    if len(raw_tz) > MAX_TZ_NAME_LEN or ".." in raw_tz or not _TZ_NAME_RE.match(raw_tz):
        raise QueryParamError(f"无效的 tz 参数: {raw_tz}")
    has_offset = _first_param(qs, "tz_offset") is not None
    check_iana = has_iana_fn or _has_iana_timezone_data
    if load_tz_fn is None and has_offset and raw_tz not in _UTC_TZ_NAMES and not check_iana():
        return ""
    do_load = load_tz_fn or _load_zoneinfo_cached
    try:
        do_load(raw_tz)
    except ZoneInfoNotFoundError as exc:
        if has_offset:
            return ""
        raise QueryParamError(f"无效的 tz 参数: {raw_tz}") from exc
    except (KeyError, ValueError, OSError) as exc:
        raise QueryParamError(f"无效的 tz 参数: {raw_tz}") from exc
    return raw_tz


def _parse_models_param(qs: dict[str, list[str]]) -> frozenset[int] | None:
    raw_models = _first_param(qs, "models")
    if raw_models is None:
        return None
    if raw_models.lower() == "none":
        return frozenset()
    parts = raw_models.split(",")
    if len(parts) > MAX_FILTER_LIST_SIZE:
        raise QueryParamError(f"models 参数项数不能超过 {MAX_FILTER_LIST_SIZE}")
    parsed: set[int] = set()
    for part in parts:
        tok = part.strip()
        if not tok:
            continue
        if len(tok) > 16:
            raise QueryParamError(f"无效的 models 项: {tok}")
        try:
            m_idx = int(tok)
        except ValueError as exc:
            raise QueryParamError(f"无效的 models 项: {tok}") from exc
        if m_idx < 0 or m_idx > MAX_MODEL_IDX:
            raise QueryParamError(f"models 索引超出范围: {tok}")
        parsed.add(m_idx)
    return frozenset(parsed)


def _validate_ws_list(vals: list[str], param_name: str) -> list[str]:
    clean = [str(v) for v in vals if str(v) != ""]
    if len(clean) > MAX_FILTER_LIST_SIZE:
        raise QueryParamError(f"{param_name} 参数项数不能超过 {MAX_FILTER_LIST_SIZE}")
    for wv in clean:
        if len(wv) > MAX_WORKSPACE_NAME_LEN:
            raise QueryParamError(f"{param_name} 名称过长")
    return clean


def _parse_workspaces_param(qs: dict[str, list[str]]) -> frozenset[str] | None:
    raw_ws_none = _first_param(qs, "workspaces_none")
    if raw_ws_none is not None:
        low_wn = raw_ws_none.lower()
        if low_wn in ("1", "true", "yes"):
            return frozenset()
        if low_wn not in ("0", "false", "no"):
            raise QueryParamError(f"无效的 workspaces_none 参数: {raw_ws_none}")
    if "workspace" in qs:
        ws_vals = _validate_ws_list(qs.get("workspace", []), "workspace")
        if ws_vals:
            return frozenset(ws_vals)
    return None


def _parse_exclude_workspaces_param(qs: dict[str, list[str]]) -> frozenset[str] | None:
    if "exclude_workspace" not in qs:
        return None
    ws_vals = _validate_ws_list(qs.get("exclude_workspace", []), "exclude_workspace")
    return frozenset(ws_vals) if ws_vals else None


def _parse_enum_and_bool_params(
    params: dict[str, list[str]],
    start: int | None,
    end: int | None,
) -> tuple[str, str, str, str, bool | None]:
    raw_preset = _first_param(params, "preset")
    if raw_preset is None:
        preset = "all" if (start is None and end is None) else "custom"
    else:
        preset = raw_preset.lower()
        if preset not in VALID_PRESETS:
            raise QueryParamError(f"无效的 preset 参数: {raw_preset}")

    raw_sort = _first_param(params, "sort")
    sort_key = "total" if raw_sort is None else SORT_KEY_MAP.get(raw_sort, "")
    if not sort_key:
        raise QueryParamError(f"无效的 sort 参数: {raw_sort}")

    raw_dir = _first_param(params, "dir")
    direction = "desc" if raw_dir is None else raw_dir.lower()
    if direction not in ("asc", "desc"):
        raise QueryParamError(f"无效的 dir 参数: {raw_dir}")

    raw_hm = _first_param(params, "heatmap_scope")
    heatmap_scope = "follow" if raw_hm is None else raw_hm.lower()
    if heatmap_scope not in VALID_HEATMAP_SCOPES:
        raise QueryParamError(f"无效的 heatmap_scope 参数: {raw_hm}")

    raw_rollup = _first_param(params, "rollup")
    rollup: bool | None = None
    if raw_rollup is not None:
        low_r = raw_rollup.lower()
        if low_r in ("1", "true", "yes"):
            rollup = True
        elif low_r in ("0", "false", "no"):
            rollup = False
        else:
            raise QueryParamError(f"无效的 rollup 参数: {raw_rollup}")

    return preset, sort_key, direction, heatmap_scope, rollup


def parse_query_params(
    qs: dict[str, list[str]] | None,
    *,
    now_ts_override: int | None = None,
    load_tz_fn: Any = None,
    has_iana_fn: Any = None,
) -> QueryParams:
    """Parse and validate HTTP query parameters into a normalized QueryParams object."""
    params = qs or {}
    now_default = now_ts_override if now_ts_override is not None else int(time.time())
    now_default = max(MIN_QUERY_TS, min(MAX_QUERY_TS, int(now_default)))
    now_ts_explicit = _first_param(params, "now_ts") is not None
    now_ts = _parse_int_param(
        params, "now_ts", default=now_default, min_val=MIN_QUERY_TS, max_val=MAX_QUERY_TS
    )
    assert now_ts is not None

    tz_name = _parse_tz_param(params, load_tz_fn=load_tz_fn, has_iana_fn=has_iana_fn)
    tz_info = _get_zoneinfo(tz_name, load_tz_fn=load_tz_fn)
    default_tz_off = _zoneinfo_tz_offset(tz_info, now_ts) if tz_info is not None else _default_tz_offset(now_ts)
    tz_offset = _parse_int_param(params, "tz_offset", default=default_tz_off, min_val=-840, max_val=840)
    assert tz_offset is not None

    start = _parse_int_param(params, "start", min_val=MIN_QUERY_TS, max_val=MAX_QUERY_TS)
    end = _parse_int_param(params, "end", min_val=MIN_QUERY_TS, max_val=MAX_QUERY_TS)
    if start is not None and end is not None and end <= start:
        raise QueryParamError("参数 end 必须晚于 start")

    preset, sort_key, direction, heatmap_scope, rollup = _parse_enum_and_bool_params(params, start, end)
    page = _parse_int_param(params, "page", default=1, min_val=1, max_val=MAX_PAGE)
    page_size = _parse_int_param(params, "page_size", default=DEFAULT_PAGE_SIZE, min_val=1, max_val=MAX_PAGE_SIZE)
    assert page is not None and page_size is not None

    search = (_first_param(params, "search") or "").strip()
    if len(search) > MAX_SEARCH_LEN:
        raise QueryParamError(f"search 参数长度不能超过 {MAX_SEARCH_LEN}")

    return QueryParams(
        start=start,
        end=end,
        preset=preset,
        tz_offset=tz_offset,
        now_ts=now_ts,
        models=_parse_models_param(params),
        workspaces=_parse_workspaces_param(params),
        exclude_workspaces=_parse_exclude_workspaces_param(params),
        search=search,
        sort=sort_key,
        direction=direction,
        page=page,
        page_size=page_size,
        rollup=rollup,
        tz=tz_name,
        now_ts_explicit=now_ts_explicit,
        heatmap_scope=heatmap_scope,
    )


def normalize_http_query_params(
    route_kind: str,
    params: QueryParams | None,
) -> tuple[QueryParams | None, str]:
    """Normalize `QueryParams` for HTTP execution & return a collision-free canonical cache key."""
    if route_kind == "meta" or params is None:
        return params, ""

    tz_info = _get_zoneinfo(params.tz)
    q_now = (params.now_ts // NOW_TS_CACHE_QUANTUM_SEC) * NOW_TS_CACHE_QUANTUM_SEC
    quantized_params = replace(params, now_ts=q_now)
    key_bounds = _resolve_time_bounds(quantized_params)
    today_str = _local_day_str(q_now, params.tz_offset, tz_info)

    is_hm_today_dep = route_kind == "overview" and params.heatmap_scope in ("7d", "30d")
    is_open_to_today = (
        key_bounds.end_ts is None and bool(key_bounds.start_day) and key_bounds.start_day <= today_str
    )
    is_overview_today_dep = (
        route_kind == "overview"
        and (
            is_hm_today_dep
            or (
                params.preset != "all"
                and not key_bounds.is_rolling_24h
                and (key_bounds.end_day == today_str or is_open_to_today)
            )
        )
    )

    is_auto_24h = params.preset == "24h" and params.start is None and params.end is None
    eff_params = (
        quantized_params
        if (not params.now_ts_explicit and (is_auto_24h or is_overview_today_dep))
        else params
    )

    tz_key = f"tz:{eff_params.tz}" if eff_params.tz else f"off:{eff_params.tz_offset}"
    models_key = None if eff_params.models is None else sorted(eff_params.models)
    ws_key = None if eff_params.workspaces is None else sorted(eff_params.workspaces)
    xws_key = None if eff_params.exclude_workspaces is None else sorted(eff_params.exclude_workspaces)

    key_obj: dict[str, Any]
    if route_kind == "overview":
        key_obj = {
            "p": eff_params.preset, "s": key_bounds.start_ts, "e": key_bounds.end_ts,
            "tz": tz_key, "m": models_key, "w": ws_key,
        }
        if xws_key is not None:
            key_obj["xw"] = xws_key
        if eff_params.heatmap_scope != "follow":
            key_obj["hs"] = eff_params.heatmap_scope
        if is_overview_today_dep:
            key_obj["now"] = q_now
    elif route_kind == "convs":
        key_obj = {
            "s": key_bounds.start_ts, "e": key_bounds.end_ts, "m": models_key, "w": ws_key,
            "q": eff_params.search, "sort": eff_params.sort, "dir": eff_params.direction,
            "pg": eff_params.page, "ps": eff_params.page_size,
        }
        if xws_key is not None:
            key_obj["xw"] = xws_key
    elif route_kind == "detail":
        key_obj = {
            "s": key_bounds.start_ts, "e": key_bounds.end_ts, "tz": tz_key,
            "m": models_key, "w": ws_key, "r": eff_params.rollup,
        }
        if xws_key is not None:
            key_obj["xw"] = xws_key
    else:
        key_obj = {
            "s": key_bounds.start_ts, "e": key_bounds.end_ts, "tz": tz_key, "m": models_key,
            "w": ws_key, "q": eff_params.search, "sort": eff_params.sort, "dir": eff_params.direction,
        }
        if xws_key is not None:
            key_obj["xw"] = xws_key

    canon_key = json.dumps(key_obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return eff_params, canon_key
