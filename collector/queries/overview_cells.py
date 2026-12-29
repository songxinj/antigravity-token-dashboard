"""Overview SQL cell accumulator, indexed root workspace loader, and scoped heatmap/speed queries."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from itertools import chain
from typing import Any, NamedTuple

from collector.core.constants import NO_WORKSPACE_LABEL
from collector.queries.db_snapshot import SQL_LOCAL_DAY_EXPR, SQL_LOCAL_HOUR_EXPR
from collector.queries.filters import QueryParams, _build_record_where
from collector.queries.pop_bounds import _resolve_time_bounds
from collector.queries.time_math import (
    _TimeBounds,
    _build_local_offset_sql,
    _day_num_to_iso,
)


class _OverviewAccum(NamedTuple):
    total_input: int
    total_cache: int
    total_output: int
    total_tokens: int
    req_count: int
    valid_out_sum: int
    valid_dur_sum: float
    active_roots: set[int]
    active_hours: int
    m_reqs: list[int]
    m_inp: list[int]
    m_cch: list[int]
    m_out: list[int]
    m_tot: list[int]
    m_valid_out: list[int]
    m_valid_dur: list[float]
    ws_agg: dict[str, list[Any]]
    heat: list[list[int]]
    heat_reqs: list[list[int]]
    daily_by_num: dict[int, list[Any]]
    min_day_num: int | None
    max_day_num: int | None


def _load_root_workspaces(conn: sqlite3.Connection) -> tuple[dict[int, str], dict[str, str], int]:
    """Load root conversation workspaces using `idx_conv_sub_orphan` B-tree seeks."""
    try:
        rows = conn.execute(
            "SELECT idx, workspace, workspace_path FROM conversations WHERE is_subagent = 0 "
            "UNION ALL "
            "SELECT idx, workspace, workspace_path FROM conversations WHERE is_subagent = 1 AND orphan = 1"
        ).fetchall()
    except sqlite3.OperationalError:
        rows = conn.execute(
            "SELECT idx, workspace, workspace_path FROM conversations WHERE root_idx = idx"
        ).fetchall()

    root_ws: dict[int, str] = {}
    ws_paths: dict[str, str] = {}
    max_root_idx = 0
    for r_idx, ws_raw, wp_raw in rows:
        if r_idx > max_root_idx:
            max_root_idx = r_idx
        ws = ws_raw or NO_WORKSPACE_LABEL
        root_ws[r_idx] = ws
        # Match MAX(workspace_path) ordering used by sqlite_rows.py / meta.py for colliding workspace names.
        if wp_raw and wp_raw > ws_paths.get(ws, ""):
            ws_paths[ws] = wp_raw
    return root_ws, ws_paths, max_root_idx


def _bucket_multiday_speeds(
    sp_rows: list[tuple[Any, ...]],
    n_models: int,
    m_speeds: list[list[float]],
    min_day_num: int | None,
    max_day_num: int | None,
) -> tuple[list[float], dict[str, list[float]]]:
    m_app = [lst.append for lst in m_speeds]
    extra_speeds: list[float] = []
    if min_day_num is not None and max_day_num is not None and 0 <= (max_day_num - min_day_num) <= 2048:
        base_dn = min_day_num
        span = max_day_num - base_dn + 1
        day_buckets: list[list[float]] = [[] for _ in range(span)]
        d_app = [lst.append for lst in day_buckets]
        overflow_days: dict[int, list[float]] = {}
        for dn_raw, m_idx, spd in sp_rows:
            (m_app[m_idx] if 0 <= m_idx < n_models else extra_speeds.append)(spd)
            idx = dn_raw - base_dn
            if 0 <= idx < span:
                d_app[idx](spd)
            else:
                overflow_days.setdefault(dn_raw, []).append(spd)
        daily_speed_map = {
            _day_num_to_iso(base_dn + idx): spds for idx, spds in enumerate(day_buckets) if spds
        }
        for dn_extra, spds in overflow_days.items():
            daily_speed_map[_day_num_to_iso(dn_extra)] = spds
    else:
        daily_speeds_by_num: dict[int, list[float]] = {}
        for dn_raw, m_idx, spd in sp_rows:
            (m_app[m_idx] if 0 <= m_idx < n_models else extra_speeds.append)(spd)
            daily_speeds_by_num.setdefault(dn_raw, []).append(spd)
        daily_speed_map = {_day_num_to_iso(dn): spds for dn, spds in daily_speeds_by_num.items()}

    valid_speeds = list(chain.from_iterable(m_speeds))
    if extra_speeds:
        valid_speeds.extend(extra_speeds)
    return valid_speeds, daily_speed_map


def _dense_buckets_to_iso_map(
    base_dn: int,
    buckets: list[list[float]],
    overflow: dict[int, list[float]],
) -> dict[str, list[float]]:
    out = {_day_num_to_iso(base_dn + idx): vals for idx, vals in enumerate(buckets) if vals}
    for dn_extra, vals in overflow.items():
        out[_day_num_to_iso(dn_extra)] = vals
    return out


def _record_ttft_sample(
    ttft_val: float | None, m_idx: int, n_models: int,
    mt_app: list[Any] | None, valid_ttfts: list[float], target_bucket: list[float],
) -> None:
    if ttft_val is None:
        return
    valid_ttfts.append(ttft_val)
    target_bucket.append(ttft_val)
    if mt_app is not None and 0 <= m_idx < n_models:
        mt_app[m_idx](ttft_val)


def _bucket_dense_speeds_and_ttfts(
    sp_rows: list[tuple[Any, ...]], n_models: int,
    m_app: list[Any], mt_app: list[Any] | None, base_dn: int, span: int,
) -> tuple[list[float], dict[str, list[float]], list[float], dict[str, list[float]]]:
    extra_speeds: list[float] = []
    valid_ttfts: list[float] = []
    day_buckets: list[list[float]] = [[] for _ in range(span)]
    ttft_buckets: list[list[float]] = [[] for _ in range(span)]
    d_app = [lst.append for lst in day_buckets]
    overflow_days: dict[int, list[float]] = {}
    overflow_ttfts: dict[int, list[float]] = {}
    for dn_raw, m_idx, spd, ttft_val in sp_rows:
        (m_app[m_idx] if 0 <= m_idx < n_models else extra_speeds.append)(spd)
        idx = dn_raw - base_dn
        if 0 <= idx < span:
            d_app[idx](spd)
            _record_ttft_sample(ttft_val, m_idx, n_models, mt_app, valid_ttfts, ttft_buckets[idx])
        else:
            overflow_days.setdefault(dn_raw, []).append(spd)
            if ttft_val is not None:
                _record_ttft_sample(ttft_val, m_idx, n_models, mt_app, valid_ttfts, overflow_ttfts.setdefault(dn_raw, []))
    return (
        extra_speeds, _dense_buckets_to_iso_map(base_dn, day_buckets, overflow_days),
        valid_ttfts, _dense_buckets_to_iso_map(base_dn, ttft_buckets, overflow_ttfts),
    )


def _bucket_multiday_speeds_and_ttfts(
    sp_rows: list[tuple[Any, ...]], n_models: int, m_speeds: list[list[float]],
    min_day_num: int | None, max_day_num: int | None,
    *, has_ttft: bool, m_ttfts: list[list[float]] | None = None,
) -> tuple[list[float], dict[str, list[float]], list[float], dict[str, list[float]]]:
    if not has_ttft:
        valid_speeds, daily_speed_map = _bucket_multiday_speeds(sp_rows, n_models, m_speeds, min_day_num, max_day_num)
        return valid_speeds, daily_speed_map, [], {}

    m_app = [lst.append for lst in m_speeds]
    mt_app = [lst.append for lst in m_ttfts] if m_ttfts is not None else None
    if min_day_num is not None and max_day_num is not None and 0 <= (max_day_num - min_day_num) <= 2048:
        extra_speeds, daily_speed_map, valid_ttfts, daily_ttft_map = _bucket_dense_speeds_and_ttfts(
            sp_rows, n_models, m_app, mt_app, min_day_num, max_day_num - min_day_num + 1
        )
    else:
        extra_speeds, valid_ttfts = [], []
        daily_speeds_by_num: dict[int, list[float]] = {}
        daily_ttfts_by_num: dict[int, list[float]] = {}
        for dn_raw, m_idx, spd, ttft_val in sp_rows:
            (m_app[m_idx] if 0 <= m_idx < n_models else extra_speeds.append)(spd)
            daily_speeds_by_num.setdefault(dn_raw, []).append(spd)
            if ttft_val is not None:
                _record_ttft_sample(ttft_val, m_idx, n_models, mt_app, valid_ttfts, daily_ttfts_by_num.setdefault(dn_raw, []))
        daily_speed_map = {_day_num_to_iso(dn): spds for dn, spds in daily_speeds_by_num.items()}
        daily_ttft_map = {_day_num_to_iso(dn): tfs for dn, tfs in daily_ttfts_by_num.items()}

    valid_speeds = list(chain.from_iterable(m_speeds))
    if extra_speeds:
        valid_speeds.extend(extra_speeds)
    return valid_speeds, daily_speed_map, valid_ttfts, daily_ttft_map


def _collect_multiday_speeds_and_ttfts(
    conn: sqlite3.Connection,
    where_sql: str,
    bind: list[Any],
    off_sql: str,
    off_bind: list[int],
    n_models: int,
    m_speeds: list[list[float]],
    min_day_num: int | None,
    max_day_num: int | None,
    *,
    has_ttft: bool = False,
    m_ttfts: list[list[float]] | None = None,
) -> tuple[list[float], dict[str, list[float]], list[float], dict[str, list[float]]]:
    """Single-scan fetch of multi-day speed & valid TTFT samples (`dur_s > 0`) into per-model/per-day buckets."""
    if has_ttft:
        sql = (
            f"SELECT {SQL_LOCAL_DAY_EXPR}, model_idx, CAST(output_tokens AS REAL) / dur_s, "
            f"CASE WHEN ttft_s > 0 AND output_tokens > 0 AND ttft_s <= dur_s + 0.005 THEN ttft_s END "
            f"FROM (SELECT (ts + {off_sql}) AS ls, model_idx, output_tokens, dur_s, ttft_s "
            f"      FROM records WHERE {where_sql} AND dur_s > 0)"
        )
    else:
        sql = (
            f"SELECT {SQL_LOCAL_DAY_EXPR}, model_idx, CAST(output_tokens AS REAL) / dur_s "
            f"FROM (SELECT (ts + {off_sql}) AS ls, model_idx, output_tokens, dur_s "
            f"      FROM records WHERE {where_sql} AND dur_s > 0)"
        )
    sp_rows = conn.execute(sql, [*off_bind, *bind]).fetchall()
    if not sp_rows:
        return [], {}, [], {}
    return _bucket_multiday_speeds_and_ttfts(
        sp_rows, n_models, m_speeds, min_day_num, max_day_num, has_ttft=has_ttft, m_ttfts=m_ttfts
    )


def _collect_multiday_speeds(
    conn: sqlite3.Connection,
    where_sql: str,
    bind: list[Any],
    off_sql: str,
    off_bind: list[int],
    n_models: int,
    m_speeds: list[list[float]],
    min_day_num: int | None,
    max_day_num: int | None,
) -> tuple[list[float], dict[str, list[float]]]:
    """Fetch lean 3-scalar speed rows (`dur_s > 0`) into flat per-model & per-day buckets."""
    valid_speeds, daily_speed_map, _, _ = _collect_multiday_speeds_and_ttfts(
        conn, where_sql, bind, off_sql, off_bind, n_models, m_speeds, min_day_num, max_day_num, has_ttft=False
    )
    return valid_speeds, daily_speed_map


def _clamp_offset_bounds(
    min_ts: int | None,
    max_ts: int | None,
    bounds: _TimeBounds,
) -> tuple[int | None, int | None]:
    eff_lo, eff_hi = min_ts, max_ts
    if bounds.start_ts is not None:
        eff_lo = max(eff_lo, bounds.start_ts) if eff_lo is not None else bounds.start_ts
    if bounds.end_ts is not None:
        end_incl = bounds.end_ts - 1
        eff_hi = min(eff_hi, end_incl) if eff_hi is not None else end_incl
    if eff_lo is not None and eff_hi is not None and eff_hi < eff_lo:
        return min_ts, max_ts
    return eff_lo, eff_hi


def _query_heatmap_for_bounds(
    conn: sqlite3.Connection,
    params: QueryParams,
    hm_bounds: _TimeBounds,
    min_ts: int | None,
    max_ts: int | None,
    tz: int,
    tz_info: Any,
) -> tuple[list[list[int]], list[list[int]], int, str, str]:
    """Query 7x24 token & request heatmap matrices for explicit `_TimeBounds`."""
    hm_where, hm_bind, hm_empty = _build_record_where(
        start_ts=hm_bounds.start_ts,
        end_ts=hm_bounds.end_ts,
        models=params.models,
        workspaces=params.workspaces,
        exclude_workspaces=params.exclude_workspaces,
    )
    hm_heat = [[0] * 24 for _ in range(7)]
    hm_reqs = [[0] * 24 for _ in range(7)]
    if hm_empty:
        return hm_heat, hm_reqs, 0, "", ""

    eff_lo, eff_hi = _clamp_offset_bounds(min_ts, max_ts, hm_bounds)
    off_sql, off_bind = _build_local_offset_sql(tz, tz_info, eff_lo, eff_hi, col="ts")
    rows = conn.execute(
        f"SELECT {SQL_LOCAL_DAY_EXPR} AS dn, {SQL_LOCAL_HOUR_EXPR} AS hr, COUNT(*), "
        f"       SUM(input_tokens + cache_read_tokens + output_tokens) "
        f"FROM (SELECT (ts + {off_sql}) AS ls, input_tokens, cache_read_tokens, output_tokens "
        f"      FROM records WHERE {hm_where}) GROUP BY 1, 2",
        [*off_bind, *hm_bind],
    ).fetchall()

    seen_days: set[int] = set()
    hm_min_dn: int | None = None
    hm_max_dn: int | None = None
    for dn, hr, cnt, tot in rows:
        wd = (dn + 3) % 7
        hm_heat[wd][hr] += tot
        hm_reqs[wd][hr] += cnt
        seen_days.add(dn)
        hm_min_dn = dn if hm_min_dn is None else min(hm_min_dn, dn)
        hm_max_dn = dn if hm_max_dn is None else max(hm_max_dn, dn)

    min_day = _day_num_to_iso(hm_min_dn) if hm_min_dn is not None else ""
    max_day = _day_num_to_iso(hm_max_dn) if hm_max_dn is not None else ""
    return hm_heat, hm_reqs, len(seen_days), min_day, max_day


def _query_scoped_heatmap(
    conn: sqlite3.Connection,
    params: QueryParams,
    min_ts: int | None,
    max_ts: int | None,
    tz: int,
    tz_info: Any,
) -> tuple[list[list[int]], list[list[int]], int, str, str]:
    """Query independent heatmap 7x24 token & request matrices for `all` / `30d` / `7d`."""
    scoped_params = replace(params, preset=params.heatmap_scope, start=None, end=None)
    hm_bounds = _resolve_time_bounds(scoped_params)
    return _query_heatmap_for_bounds(conn, params, hm_bounds, min_ts, max_ts, tz, tz_info)


def _add_slot_totals(
    slot_map: dict[Any, list[Any]],
    key: Any,
    inp: int,
    cch: int,
    out: int,
    tot: int,
    cnt: int,
    r_idx: int,
) -> None:
    sl = slot_map.get(key)
    if sl is None:
        slot_map[key] = [inp, cch, out, tot, cnt, {r_idx}]
        return
    sl[0] += inp
    sl[1] += cch
    sl[2] += out
    sl[3] += tot
    sl[4] += cnt
    sl[5].add(r_idx)


def _accumulate_overview_cells(
    grouped_cells: list[tuple[int, int, int, int, int, int, int, int, int, float]],
    n_models: int,
    root_ws: dict[int, str],
) -> _OverviewAccum:
    total_input = total_cache = total_output = total_tokens = req_count = valid_out_sum = 0
    valid_dur_sum = 0.0
    active_roots: set[int] = set()
    m_reqs, m_inp, m_cch = [0] * n_models, [0] * n_models, [0] * n_models
    m_out, m_tot, m_valid_out = [0] * n_models, [0] * n_models, [0] * n_models
    m_valid_dur = [0.0] * n_models
    ws_agg: dict[str, list[Any]] = {}
    heat, heat_reqs = [[0] * 24 for _ in range(7)], [[0] * 24 for _ in range(7)]
    hour_seen = [False] * 24
    daily_by_num: dict[int, list[Any]] = {}
    min_day_num: int | None = None
    max_day_num: int | None = None
    get_ws = root_ws.get

    for dn, hr, m_idx, r_idx, cnt, inp, cch, out, vo, vd in grouped_cells:
        tot = inp + cch + out
        total_input, total_cache, total_output, total_tokens = total_input + inp, total_cache + cch, total_output + out, total_tokens + tot
        req_count, valid_out_sum, valid_dur_sum = req_count + cnt, valid_out_sum + vo, valid_dur_sum + vd
        active_roots.add(r_idx)
        if 0 <= m_idx < n_models:
            m_reqs[m_idx] += cnt
            m_inp[m_idx], m_cch[m_idx], m_out[m_idx], m_tot[m_idx] = m_inp[m_idx] + inp, m_cch[m_idx] + cch, m_out[m_idx] + out, m_tot[m_idx] + tot
            m_valid_out[m_idx], m_valid_dur[m_idx] = m_valid_out[m_idx] + vo, m_valid_dur[m_idx] + vd
        _add_slot_totals(ws_agg, get_ws(r_idx, NO_WORKSPACE_LABEL), inp, cch, out, tot, cnt, r_idx)
        heat[(dn + 3) % 7][hr] += tot
        heat_reqs[(dn + 3) % 7][hr] += cnt
        hour_seen[hr] = True
        min_day_num = dn if min_day_num is None else min(min_day_num, dn)
        max_day_num = dn if max_day_num is None else max(max_day_num, dn)
        _add_slot_totals(daily_by_num, dn, inp, cch, out, tot, cnt, r_idx)

    return _OverviewAccum(
        total_input, total_cache, total_output, total_tokens, req_count, valid_out_sum, valid_dur_sum,
        active_roots, sum(1 for s in hour_seen if s), m_reqs, m_inp, m_cch, m_out, m_tot, m_valid_out,
        m_valid_dur, ws_agg, heat, heat_reqs, daily_by_num, min_day_num, max_day_num,
    )
