"""Shared query parameter validation, HTTP cache-key normalization, and SQL WHERE helpers."""

from __future__ import annotations

import json
import math
import re
import sqlite3
import time
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfoNotFoundError

from collector.pipeline import percentile_linear
from collector.query_time import (  # noqa: F401
    MAX_QUERY_TS,
    MIN_QUERY_TS,
    _build_local_offset_sql,
    _build_week_keys,
    _day_num_to_iso,
    _default_tz_offset,
    _diff_natural_days,
    _enumerate_natural_days,
    _format_epoch_local,
    _format_short_md_hm,
    _get_monday_key,
    _get_zoneinfo,
    _load_zoneinfo_cached,
    _local_day_num,
    _local_day_start_epoch,
    _local_day_str,
    _local_hms,
    _local_next_day_start_epoch,
    _local_wall_epoch,
    _PrevBounds,
    _resolve_prev_bounds,
    _resolve_time_bounds,
    _shift_day_str,
    _TimeBounds,
    _zoneinfo_tz_offset,
)

API_VERSION = 1

MAX_PAGE = 100_000
MAX_PAGE_SIZE = 100
MAX_MODEL_IDX = 100_000
MAX_FILTER_LIST_SIZE = 256
MAX_WORKSPACE_NAME_LEN = 512
MAX_SEARCH_LEN = 256
MAX_TZ_NAME_LEN = 64
NOW_TS_CACHE_QUANTUM_SEC = 60

VALID_PRESETS = frozenset(
    {"today", "24h", "yesterday", "3d", "7d", "30d", "90d", "all", "custom"}
)

VALID_HEATMAP_SCOPES = frozenset({"follow", "7d", "30d", "all"})
DEFAULT_PAGE_SIZE = 10

SORT_KEY_MAP: dict[str, str] = {
    "title": "title",
    "workspace": "workspace",
    "main_model": "main_model",
    "mainModel": "main_model",
    "requests": "requests",
    "input": "input",
    "cache_read": "cache_read",
    "output": "output",
    "total": "total",
    "speed": "speed",
    "avgSpeed": "speed",
    "last_ts": "last_ts",
}

WEEKDAY_LABELS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
HOUR_AXIS_LABELS = tuple(f"{h:02d}:00" for h in range(24))
HEAT_PERIODS: tuple[tuple[str, str, int, int], ...] = (
    ("凌晨", "0–6时", 0, 5),
    ("上午", "6–12时", 6, 11),
    ("下午", "12–18时", 12, 17),
    ("晚间", "18–24时", 18, 23),
)


class QueryParamError(ValueError):
    """Raised when an HTTP query parameter is malformed or out of bounds."""


@dataclass(frozen=True)
class QueryParams:
    start: int | None = None
    end: int | None = None
    preset: str = "all"
    tz_offset: int = 0
    now_ts: int = 0
    models: frozenset[int] | None = None  # None = all models; empty set = none
    workspaces: frozenset[str] | None = None  # None = all workspaces; empty set = none
    exclude_workspaces: frozenset[str] | None = None  # None = no exclusions; complements workspaces to keep URLs compact
    search: str = ""
    sort: str = "total"
    direction: str = "desc"
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE
    rollup: bool | None = None
    tz: str = ""
    now_ts_explicit: bool = False
    heatmap_scope: str = "follow"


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


_TZ_NAME_RE = re.compile(r"^[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*$")


@lru_cache(maxsize=1)
def _has_iana_timezone_data() -> bool:
    try:
        _load_zoneinfo_cached("UTC")
    except ZoneInfoNotFoundError:
        return False
    return True


def _parse_tz_param(qs: dict[str, list[str]]) -> str:
    raw_tz = _first_param(qs, "tz")
    if raw_tz is None:
        return ""
    if (
        len(raw_tz) > MAX_TZ_NAME_LEN
        or ".." in raw_tz
        or not _TZ_NAME_RE.match(raw_tz)
    ):
        raise QueryParamError(f"无效的 tz 参数: {raw_tz}")
    try:
        _load_zoneinfo_cached(raw_tz)
    except ZoneInfoNotFoundError as exc:
        # The browser also sends its offset. Use it if Python has no IANA database.
        if _first_param(qs, "tz_offset") is not None and not _has_iana_timezone_data():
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


def _parse_workspaces_param(qs: dict[str, list[str]]) -> frozenset[str] | None:
    raw_ws_none = _first_param(qs, "workspaces_none")
    if raw_ws_none is not None:
        low_wn = raw_ws_none.lower()
        if low_wn in ("1", "true", "yes"):
            return frozenset()
        if low_wn not in ("0", "false", "no"):
            raise QueryParamError(f"无效的 workspaces_none 参数: {raw_ws_none}")
    if "workspace" in qs:
        ws_vals = [str(v) for v in qs.get("workspace", []) if str(v) != ""]
        if len(ws_vals) > MAX_FILTER_LIST_SIZE:
            raise QueryParamError(f"workspace 参数项数不能超过 {MAX_FILTER_LIST_SIZE}")
        for wv in ws_vals:
            if len(wv) > MAX_WORKSPACE_NAME_LEN:
                raise QueryParamError("workspace 名称过长")
        if ws_vals:
            return frozenset(ws_vals)
    return None


def _parse_exclude_workspaces_param(qs: dict[str, list[str]]) -> frozenset[str] | None:
    if "exclude_workspace" not in qs:
        return None
    ws_vals = [str(v) for v in qs.get("exclude_workspace", []) if str(v) != ""]
    if len(ws_vals) > MAX_FILTER_LIST_SIZE:
        raise QueryParamError(f"exclude_workspace 参数项数不能超过 {MAX_FILTER_LIST_SIZE}")
    for wv in ws_vals:
        if len(wv) > MAX_WORKSPACE_NAME_LEN:
            raise QueryParamError("exclude_workspace 名称过长")
    return frozenset(ws_vals) if ws_vals else None


def parse_query_params(
    qs: dict[str, list[str]] | None,
    *,
    now_ts_override: int | None = None,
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

    tz_name = _parse_tz_param(params)
    tz_info = _get_zoneinfo(tz_name)
    default_tz_off = _zoneinfo_tz_offset(tz_info, now_ts) if tz_info is not None else _default_tz_offset(now_ts)
    tz_offset = _parse_int_param(params, "tz_offset", default=default_tz_off, min_val=-840, max_val=840)
    assert tz_offset is not None

    start = _parse_int_param(params, "start", min_val=MIN_QUERY_TS, max_val=MAX_QUERY_TS)
    end = _parse_int_param(params, "end", min_val=MIN_QUERY_TS, max_val=MAX_QUERY_TS)
    if start is not None and end is not None and end <= start:
        raise QueryParamError("参数 end 必须晚于 start")

    raw_preset = _first_param(params, "preset")
    if raw_preset is None:
        preset = "all" if (start is None and end is None) else "custom"
    else:
        preset = raw_preset.lower()
        if preset not in VALID_PRESETS:
            raise QueryParamError(f"无效的 preset 参数: {raw_preset}")

    raw_sort = _first_param(params, "sort")
    if raw_sort is None:
        sort_key = "total"
    else:
        mapped = SORT_KEY_MAP.get(raw_sort)
        if mapped is None:
            raise QueryParamError(f"无效的 sort 参数: {raw_sort}")
        sort_key = mapped

    raw_dir = _first_param(params, "dir")
    direction = "desc" if raw_dir is None else raw_dir.lower()
    if direction not in ("asc", "desc"):
        raise QueryParamError(f"无效的 dir 参数: {raw_dir}")

    page = _parse_int_param(params, "page", default=1, min_val=1, max_val=MAX_PAGE)
    assert page is not None
    page_size = _parse_int_param(params, "page_size", default=DEFAULT_PAGE_SIZE, min_val=1, max_val=MAX_PAGE_SIZE)
    assert page_size is not None

    raw_hm_scope = _first_param(params, "heatmap_scope")
    if raw_hm_scope is None:
        heatmap_scope = "follow"
    else:
        heatmap_scope = raw_hm_scope.lower()
        if heatmap_scope not in VALID_HEATMAP_SCOPES:
            raise QueryParamError(f"无效的 heatmap_scope 参数: {raw_hm_scope}")

    search = (_first_param(params, "search") or "").strip()
    if len(search) > MAX_SEARCH_LEN:
        raise QueryParamError(f"search 参数长度不能超过 {MAX_SEARCH_LEN}")

    rollup: bool | None = None
    raw_rollup = _first_param(params, "rollup")
    if raw_rollup is not None:
        low_r = raw_rollup.lower()
        if low_r in ("1", "true", "yes"):
            rollup = True
        elif low_r in ("0", "false", "no"):
            rollup = False
        else:
            raise QueryParamError(f"无效的 rollup 参数: {raw_rollup}")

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

    eff_params = params
    if params.preset == "24h" and params.start is None and params.end is None:
        eff_params = replace(params, now_ts=q_now)

    bounds = _resolve_time_bounds(eff_params)
    today_str = _local_day_str(q_now, eff_params.tz_offset, tz_info)

    is_hm_today_dep = route_kind == "overview" and eff_params.heatmap_scope in ("7d", "30d")
    is_overview_today_dep = (
        route_kind == "overview"
        and (
            is_hm_today_dep
            or (
                eff_params.preset != "all"
                and not bounds.is_rolling_24h
                and bounds.end_day == today_str
            )
        )
    )
    if is_overview_today_dep:
        eff_params = replace(eff_params, now_ts=q_now)

    tz_key = f"tz:{eff_params.tz}" if eff_params.tz else f"off:{eff_params.tz_offset}"
    models_key = None if eff_params.models is None else sorted(eff_params.models)
    ws_key = None if eff_params.workspaces is None else sorted(eff_params.workspaces)
    xws_key = None if eff_params.exclude_workspaces is None else sorted(eff_params.exclude_workspaces)

    key_obj: dict[str, Any]
    if route_kind == "overview":
        key_obj = {"p": eff_params.preset, "s": bounds.start_ts, "e": bounds.end_ts, "tz": tz_key, "m": models_key, "w": ws_key}
        if xws_key is not None:
            key_obj["xw"] = xws_key
        if eff_params.heatmap_scope != "follow":
            key_obj["hs"] = eff_params.heatmap_scope
        if is_overview_today_dep:
            key_obj["now"] = q_now
    elif route_kind == "convs":
        key_obj = {
            "s": bounds.start_ts, "e": bounds.end_ts, "m": models_key, "w": ws_key,
            "q": eff_params.search, "sort": eff_params.sort, "dir": eff_params.direction,
            "pg": eff_params.page, "ps": eff_params.page_size,
        }
        if xws_key is not None:
            key_obj["xw"] = xws_key
    elif route_kind == "detail":
        key_obj = {"s": bounds.start_ts, "e": bounds.end_ts, "tz": tz_key, "m": models_key, "w": ws_key, "r": eff_params.rollup}
        if xws_key is not None:
            key_obj["xw"] = xws_key
    else:  # export_csv
        key_obj = {
            "s": bounds.start_ts, "e": bounds.end_ts, "tz": tz_key, "m": models_key, "w": ws_key,
            "q": eff_params.search, "sort": eff_params.sort, "dir": eff_params.direction,
        }
        if xws_key is not None:
            key_obj["xw"] = xws_key

    canon_key = json.dumps(key_obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return eff_params, canon_key


def _speed_bin_index(spd: float) -> int:
    if spd < 10.0:
        return 0
    if spd < 25.0:
        return 1
    if spd < 50.0:
        return 2
    if spd < 75.0:
        return 3
    if spd < 100.0:
        return 4
    if spd < 150.0:
        return 5
    if spd < 200.0:
        return 6
    if spd < 300.0:
        return 7
    return 8


def _calc_percentile(sorted_vals: list[float], p: float) -> float | None:
    if not sorted_vals:
        return None
    return percentile_linear(sorted_vals, p)


def _js_round(val: float) -> int:
    """Match JS Math.round() half-away-from-zero for non-negative values."""
    return int(math.floor(val + 0.5))


def _read_meta_dict(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT key, value FROM meta").fetchall()
    return {str(k): str(v) for k, v in rows}


def _meta_int_opt(meta: dict[str, str], key: str) -> int | None:
    raw = (meta.get(key) or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _build_record_where(
    *,
    start_ts: int | None,
    end_ts: int | None,
    models: frozenset[int] | None,
    workspaces: frozenset[str] | None,
    exclude_workspaces: frozenset[str] | None = None,
    alias: str = "",
) -> tuple[str, list[Any], bool]:
    """Build parameterized WHERE clause; third return value True indicates empty-filter short-circuit."""
    if (models is not None and len(models) == 0) or (workspaces is not None and len(workspaces) == 0):
        return "1 = 0", [], True

    pfx = f"{alias}." if alias else ""
    clauses: list[str] = []
    bind: list[Any] = []

    if start_ts is not None:
        clauses.append(f"{pfx}ts >= ?")
        bind.append(start_ts)
    if end_ts is not None:
        clauses.append(f"{pfx}ts < ?")
        bind.append(end_ts)
    if models is not None:
        ordered_m = sorted(models)
        clauses.append(f"{pfx}model_idx IN ({','.join('?' for _ in ordered_m)})")
        bind.extend(ordered_m)
    if workspaces is not None:
        ordered_w = sorted(workspaces)
        clauses.append(f"{pfx}workspace IN ({','.join('?' for _ in ordered_w)})")
        bind.extend(ordered_w)
    elif exclude_workspaces:
        ordered_xw = sorted(exclude_workspaces)
        clauses.append(f"{pfx}workspace NOT IN ({','.join('?' for _ in ordered_xw)})")
        bind.extend(ordered_xw)

    return (" AND ".join(clauses) if clauses else "1 = 1"), bind, False
