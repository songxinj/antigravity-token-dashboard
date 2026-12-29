"""Thread-safe bounded LRU cache for scoped overview heatmaps (`all` / `30d` / `7d`)."""

from __future__ import annotations

import sqlite3
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from collector.queries.filters import QueryParams
from collector.queries.overview_cells import (
    _OverviewAccum,
    _query_heatmap_for_bounds,
    _query_scoped_heatmap,
)
from collector.queries.pop_bounds import _resolve_time_bounds
from collector.queries.summaries import _build_heatmap_summary
from collector.queries.time_math import _TimeBounds
from collector.queries.timelines import _build_daily_timeline_keys

MAX_HEATMAP_CACHE_ENTRIES = 32

if TYPE_CHECKING:
    HeatmapMatrixResult = tuple[list[list[int]], list[list[int]], int, str, str]
    HeatmapCacheKey = tuple[
        str,
        str,
        str,
        int | None,
        int | None,
        str,
        tuple[int, ...] | None,
        tuple[str, ...] | None,
        tuple[str, ...] | None,
    ]

_LOCK = threading.Lock()
_CACHE: OrderedDict[HeatmapCacheKey, HeatmapMatrixResult] = OrderedDict()
_HITS = 0
_MISSES = 0


def _clone_heatmap_result(entry: HeatmapMatrixResult) -> HeatmapMatrixResult:
    """Return defensive copies of 7x24 matrices so downstream callers never mutate cached rows."""
    heat, reqs, days, min_day, max_day = entry
    return [list(row) for row in heat], [list(row) for row in reqs], days, min_day, max_day


def _build_heatmap_cache_key(
    db_path: Path,
    data_version: str,
    params: QueryParams,
    hm_bounds: _TimeBounds,
    tz: int,
    tz_info: Any,
) -> HeatmapCacheKey:
    tz_key = f"iana:{params.tz}" if tz_info is not None else f"off:{tz}"
    models = None if params.models is None else tuple(sorted(set(params.models)))
    workspaces = None if params.workspaces is None else tuple(sorted(set(params.workspaces)))
    excl_ws = None if params.exclude_workspaces is None else tuple(sorted(set(params.exclude_workspaces)))
    return (
        str(db_path.resolve()),
        data_version,
        params.heatmap_scope,
        hm_bounds.start_ts,
        hm_bounds.end_ts,
        tz_key,
        models,
        workspaces,
        excl_ws,
    )


def _get_cached_heatmap(key: HeatmapCacheKey) -> HeatmapMatrixResult | None:
    global _HITS, _MISSES
    with _LOCK:
        cached = _CACHE.get(key)
        if cached is not None:
            _CACHE.move_to_end(key)
            _HITS += 1
            return _clone_heatmap_result(cached)
        _MISSES += 1
        return None


def _store_cached_heatmap(key: HeatmapCacheKey, value: HeatmapMatrixResult) -> None:
    cloned = _clone_heatmap_result(value)
    with _LOCK:
        _CACHE[key] = cloned
        _CACHE.move_to_end(key)
        while len(_CACHE) > MAX_HEATMAP_CACHE_ENTRIES:
            _CACHE.popitem(last=False)


def clear_heatmap_cache() -> None:
    """Clear all cached scoped heatmap entries and reset hit/miss counters."""
    global _HITS, _MISSES
    with _LOCK:
        _CACHE.clear()
        _HITS = 0
        _MISSES = 0


def get_heatmap_cache_stats() -> dict[str, int]:
    """Return current scoped heatmap LRU cache metrics."""
    with _LOCK:
        return {"size": len(_CACHE), "hits": _HITS, "misses": _MISSES}


def _resolve_scoped_matrices(
    conn: sqlite3.Connection,
    params: QueryParams,
    bounds: _TimeBounds,
    accum: _OverviewAccum,
    *,
    hm_bounds: _TimeBounds,
    cache_key: HeatmapCacheKey | None,
    min_ts: int | None,
    max_ts: int | None,
    min_hit_day: str,
    max_hit_day: str,
    tz: int,
    tz_info: Any,
    query_fn: Callable[..., HeatmapMatrixResult],
) -> HeatmapMatrixResult:
    if (
        params.heatmap_scope == params.preset
        and hm_bounds.start_ts == bounds.start_ts
        and hm_bounds.end_ts == bounds.end_ts
    ):
        res: HeatmapMatrixResult = (accum.heat, accum.heat_reqs, len(accum.daily_by_num), min_hit_day, max_hit_day)
        if cache_key is not None:
            _store_cached_heatmap(cache_key, res)
        return res
    cached = _get_cached_heatmap(cache_key) if cache_key is not None else None
    if cached is not None:
        return cached
    res = query_fn(conn, params, min_ts, max_ts, tz, tz_info)
    if cache_key is not None:
        _store_cached_heatmap(cache_key, res)
    return res


def resolve_overview_heatmap(
    conn: sqlite3.Connection,
    db_path: Path,
    data_version: str,
    params: QueryParams,
    bounds: _TimeBounds,
    accum: _OverviewAccum,
    *,
    min_ts: int | None,
    max_ts: int | None,
    min_hit_day: str,
    max_hit_day: str,
    is_single_day: bool,
    single_day_date: str,
    tz: int,
    tz_info: Any,
    query_fn: Callable[..., HeatmapMatrixResult] = _query_scoped_heatmap,
) -> dict[str, Any]:
    """Resolve overview heatmap via accum reuse or `data_version`-keyed scoped LRU cache."""
    hm_scope = params.heatmap_scope
    if hm_scope == "follow":
        return _build_heatmap_summary(
            accum.heat, accum.heat_reqs, scope=hm_scope, active_days=len(accum.daily_by_num),
            min_day=min_hit_day, max_day=max_hit_day, is_single_day=is_single_day,
            single_day_date=single_day_date if is_single_day else "",
        )
    hm_bounds = _resolve_time_bounds(replace(params, preset=hm_scope, start=None, end=None))
    cache_key = _build_heatmap_cache_key(db_path, data_version, params, hm_bounds, tz, tz_info) if data_version else None
    hm_heat, hm_reqs, hm_days, hm_min, hm_max = _resolve_scoped_matrices(
        conn, params, bounds, accum, hm_bounds=hm_bounds, cache_key=cache_key,
        min_ts=min_ts, max_ts=max_ts, min_hit_day=min_hit_day, max_hit_day=max_hit_day,
        tz=tz, tz_info=tz_info, query_fn=query_fn,
    )
    return _build_heatmap_summary(
        hm_heat, hm_reqs, scope=hm_scope, active_days=hm_days, min_day=hm_min, max_day=hm_max,
        is_single_day=False, single_day_date="",
    )


def _resolve_follow_standalone_heatmap(
    conn: sqlite3.Connection,
    params: QueryParams,
    *,
    min_ts: int | None,
    max_ts: int | None,
    tz: int,
    tz_info: Any,
) -> dict[str, Any]:
    bounds = _resolve_time_bounds(params)
    hm_heat, hm_reqs, hm_days, hm_min, hm_max = _query_heatmap_for_bounds(
        conn, params, bounds, min_ts, max_ts, tz, tz_info
    )
    daily_stub = {hm_min: []} if hm_min and hm_min == hm_max else {}
    daily_keys = _build_daily_timeline_keys(
        daily_stub, hm_min, hm_max,
        "" if params.preset == "all" else bounds.start_day,
        "" if params.preset == "all" else bounds.end_day,
    )
    explicit_single = (
        (not bounds.is_rolling_24h) and params.preset != "all"
        and bool(bounds.start_day) and bounds.start_day == bounds.end_day
    )
    is_single = (not bounds.is_rolling_24h) and bool(
        explicit_single or (len(daily_keys) == 1 and hm_min == hm_max)
    )
    single_date = bounds.start_day if explicit_single else (daily_keys[0] if len(daily_keys) == 1 else "")
    return _build_heatmap_summary(
        hm_heat, hm_reqs, scope="follow", active_days=hm_days, min_day=hm_min, max_day=hm_max,
        is_single_day=is_single, single_day_date=single_date if is_single else "",
    )


def resolve_standalone_heatmap(
    conn: sqlite3.Connection,
    db_path: Path,
    data_version: str,
    params: QueryParams,
    *,
    min_ts: int | None,
    max_ts: int | None,
    tz: int,
    tz_info: Any,
    query_fn: Callable[..., HeatmapMatrixResult] = _query_scoped_heatmap,
) -> dict[str, Any]:
    """Resolve standalone `/api/heatmap` summary sharing the same LRU cache as `/api/overview`."""
    hm_scope = params.heatmap_scope
    if hm_scope == "follow":
        return _resolve_follow_standalone_heatmap(
            conn, params, min_ts=min_ts, max_ts=max_ts, tz=tz, tz_info=tz_info
        )
    hm_bounds = _resolve_time_bounds(replace(params, preset=hm_scope, start=None, end=None))
    cache_key = _build_heatmap_cache_key(db_path, data_version, params, hm_bounds, tz, tz_info) if data_version else None
    cached = _get_cached_heatmap(cache_key) if cache_key is not None else None
    if cached is not None:
        hm_heat, hm_reqs, hm_days, hm_min, hm_max = cached
    else:
        res = query_fn(conn, params, min_ts, max_ts, tz, tz_info)
        if cache_key is not None:
            _store_cached_heatmap(cache_key, res)
        hm_heat, hm_reqs, hm_days, hm_min, hm_max = res
    return _build_heatmap_summary(
        hm_heat, hm_reqs, scope=hm_scope, active_days=hm_days, min_day=hm_min, max_day=hm_max,
        is_single_day=False, single_day_date="",
    )


__all__ = [
    "MAX_HEATMAP_CACHE_ENTRIES",
    "clear_heatmap_cache",
    "get_heatmap_cache_stats",
    "resolve_overview_heatmap",
    "resolve_standalone_heatmap",
]
