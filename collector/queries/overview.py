"""Overview (`/api/overview`) and lightweight heatmap (`/api/heatmap`) SQLite3 query orchestrators."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from collector.core.constants import PACKED_MAX_MODEL_IDX, PACKED_MAX_ROOT_IDX
from collector.queries.db_snapshot import SQL_LOCAL_HOUR_EXPR, open_ro_snapshot
from collector.queries.filters import (
    HOUR_AXIS_LABELS,
    QueryParams,
    _build_record_where,
    _meta_int_opt,
    _read_meta_dict,
)
from collector.queries.heatmap_cache import resolve_overview_heatmap, resolve_standalone_heatmap
from collector.queries.overview_cells import (
    _OverviewAccum,
    _accumulate_overview_cells,
    _clamp_offset_bounds,
    _collect_multiday_speeds,
    _collect_multiday_speeds_and_ttfts,
    _load_root_workspaces,
    _query_scoped_heatmap,
)
from collector.queries.overview_sql import _fetch_grouped_overview_cells, _query_prev_kpi
from collector.queries.pop_bounds import _resolve_prev_bounds, _resolve_time_bounds
from collector.queries.summaries import (
    _build_models_summary,
    _build_speed_summary,
    _build_ttft_summary,
    _ttft_stats,
)
from collector.queries.time_math import (
    _TimeBounds,
    _build_local_offset_sql,
    _day_num_to_iso,
    _get_zoneinfo,
    _local_day_num,
)
from collector.queries.timelines import (
    _build_daily_timeline_keys,
    _build_rolling_24h_timeline,
    _build_sparklines,
    _build_today_timeline,
    _build_token_trend,
    _new_slot,
)
from collector.queries.tools import query_overview_tools


def _extract_valid_ttft(dur: float, out: int, raw_ttft: Any) -> float | None:
    if dur > 0.0 and out > 0 and raw_ttft is not None and raw_ttft > 0.0 and raw_ttft <= dur + 0.005:
        return float(raw_ttft)
    return None


def _fetch_intraday_hits(
    conn: sqlite3.Connection, where_sql: str, bind: list[Any], req_count: int, n_models: int,
    m_speeds: list[list[float]], *, has_ttft: bool = False, m_ttfts: list[list[float]] | None = None,
) -> tuple[list[tuple[int, int, int, int, int, int, float | None, float | None]], list[float], list[float]]:
    if req_count <= 0:
        return [], [], []
    hits: list[tuple[int, int, int, int, int, int, float | None, float | None]] = []
    valid_speeds: list[float] = []
    valid_ttfts: list[float] = []
    ttft_sel = ", ttft_s" if has_ttft else ""
    rows = conn.execute(
        f"SELECT ts, root_idx, model_idx, input_tokens, cache_read_tokens, output_tokens, dur_s{ttft_sel} "
        f"FROM records WHERE {where_sql}",
        bind,
    ).fetchall()
    for row in rows:
        ts, r_idx, m_idx, inp, cch, out, dur = row[:7]
        spd = (out / dur) if dur > 0.0 else None
        ttft_val = _extract_valid_ttft(dur, out, row[7]) if has_ttft else None
        if spd is not None:
            valid_speeds.append(spd)
            if 0 <= m_idx < n_models:
                m_speeds[m_idx].append(spd)
        if ttft_val is not None:
            valid_ttfts.append(ttft_val)
            if m_ttfts is not None and 0 <= m_idx < n_models:
                m_ttfts[m_idx].append(ttft_val)
        hits.append((ts, r_idx, inp, cch, out, inp + cch + out, spd, ttft_val))
    return hits, valid_speeds, valid_ttfts


def _make_past_day_intraday(
    hourly: list[list[Any]], hourly_speeds: list[list[float]], hourly_ttfts: list[list[float]], single_day_date: str,
) -> dict[str, Any]:
    return {
        "mode": "pastDay", "bucket_min": 60, "labels": list(HOUR_AXIS_LABELS),
        "tooltip_labels": list(HOUR_AXIS_LABELS), "slots": hourly, "speeds": hourly_speeds,
        "ttfts": hourly_ttfts, "active_slots": sum(1 for sl in hourly if sl[4] > 0),
        "range_str": single_day_date,
    }


def _fetch_past_day_hourly(
    conn: sqlite3.Connection, grouped_cells: list[Any], where_sql: str, bind: list[Any],
    off_sql: str, off_bind: list[int], req_count: int, n_models: int, m_speeds: list[list[float]],
    single_day_date: str, *, has_ttft: bool = False, m_ttfts: list[list[float]] | None = None,
) -> tuple[dict[str, Any], list[float], list[float]]:
    hourly = [_new_slot() for _ in range(24)]
    for _, hr, _, r_idx, cnt, inp, cch, out, _, _ in grouped_cells:
        h_sl = hourly[hr]
        h_sl[0] += inp
        h_sl[1] += cch
        h_sl[2] += out
        h_sl[3] += inp + cch + out
        h_sl[4] += cnt
        h_sl[5].add(r_idx)
    hourly_speeds: list[list[float]] = [[] for _ in range(24)]
    hourly_ttfts: list[list[float]] = [[] for _ in range(24)]
    if req_count <= 0:
        return _make_past_day_intraday(hourly, hourly_speeds, hourly_ttfts, single_day_date), [], []

    valid_speeds: list[float] = []
    valid_ttfts: list[float] = []
    ttft_out = ", CASE WHEN ttft_s > 0 AND output_tokens > 0 AND ttft_s <= dur_s + 0.005 THEN ttft_s END" if has_ttft else ""
    ttft_in = ", ttft_s" if has_ttft else ""
    sql = (
        f"SELECT {SQL_LOCAL_HOUR_EXPR}, model_idx, CAST(output_tokens AS REAL) / dur_s{ttft_out} "
        f"FROM (SELECT (ts + {off_sql}) AS ls, model_idx, output_tokens, dur_s{ttft_in} "
        f"      FROM records WHERE {where_sql} AND dur_s > 0)"
    )
    for row in conn.execute(sql, [*off_bind, *bind]).fetchall():
        hr_i, m_idx, spd = int(row[0]), row[1], row[2]
        valid_speeds.append(spd)
        hourly_speeds[hr_i].append(spd)
        if 0 <= m_idx < n_models:
            m_speeds[m_idx].append(spd)
        if has_ttft and row[3] is not None:
            tf = float(row[3])
            valid_ttfts.append(tf)
            hourly_ttfts[hr_i].append(tf)
            if m_ttfts is not None and 0 <= m_idx < n_models:
                m_ttfts[m_idx].append(tf)
    return _make_past_day_intraday(hourly, hourly_speeds, hourly_ttfts, single_day_date), valid_speeds, valid_ttfts


def _resolve_intraday_and_speeds(
    conn: sqlite3.Connection,
    params: QueryParams,
    bounds: _TimeBounds,
    accum: _OverviewAccum,
    grouped_cells: list[Any],
    *,
    where_sql: str,
    bind: list[Any],
    off_sql: str,
    off_bind: list[int],
    n_models: int,
    m_speeds: list[list[float]],
    is_single_day: bool,
    single_day_date: str,
    today_str: str,
    tz: int,
    tz_info: Any,
    has_ttft: bool = False,
    m_ttfts: list[list[float]] | None = None,
) -> tuple[dict[str, Any] | None, list[float], dict[str, list[float]], list[float], dict[str, list[float]]]:
    if bounds.is_rolling_24h or (is_single_day and single_day_date == today_str):
        hits, valid_speeds, valid_ttfts = _fetch_intraday_hits(
            conn, where_sql, bind, accum.req_count, n_models, m_speeds, has_ttft=has_ttft, m_ttfts=m_ttfts
        )
        intraday = (
            _build_rolling_24h_timeline(hits, bounds.rolling_end_sec, tz, tz_info, start_sec_override=bounds.start_ts)
            if bounds.is_rolling_24h
            else _build_today_timeline(hits, today_str, accum.req_count, params.now_ts, tz, tz_info)
        )
        return intraday, valid_speeds, {}, valid_ttfts, {}

    if is_single_day:
        intraday, valid_speeds, valid_ttfts = _fetch_past_day_hourly(
            conn, grouped_cells, where_sql, bind, off_sql, off_bind,
            accum.req_count, n_models, m_speeds, single_day_date, has_ttft=has_ttft, m_ttfts=m_ttfts,
        )
        return intraday, valid_speeds, {}, valid_ttfts, {}

    if accum.req_count > 0:
        valid_speeds, daily_speed_map, valid_ttfts, daily_ttft_map = _collect_multiday_speeds_and_ttfts(
            conn, where_sql, bind, off_sql, off_bind, n_models, m_speeds,
            accum.min_day_num, accum.max_day_num, has_ttft=has_ttft, m_ttfts=m_ttfts,
        )
        return None, valid_speeds, daily_speed_map, valid_ttfts, daily_ttft_map
    return None, [], {}, [], {}


def _load_model_names(conn: sqlite3.Connection) -> tuple[list[str], int]:
    model_rows = conn.execute("SELECT idx, name FROM models").fetchall()
    n_models = (max(r[0] for r in model_rows) + 1) if model_rows else 0
    model_names = ["unknown"] * n_models
    for m_idx, m_name in model_rows:
        model_names[m_idx] = m_name
    return model_names, n_models


def _resolve_daily_window(
    params: QueryParams,
    bounds: _TimeBounds,
    accum: _OverviewAccum,
) -> tuple[dict[str, list[Any]], str, str, list[str], bool, str]:
    daily_map = {_day_num_to_iso(dn): sl for dn, sl in accum.daily_by_num.items()}
    min_hit_day = _day_num_to_iso(accum.min_day_num) if accum.min_day_num is not None else ""
    max_hit_day = _day_num_to_iso(accum.max_day_num) if accum.max_day_num is not None else ""
    daily_keys = _build_daily_timeline_keys(
        daily_map, min_hit_day, max_hit_day,
        "" if params.preset == "all" else bounds.start_day,
        "" if params.preset == "all" else bounds.end_day,
    )
    explicit_single = (
        (not bounds.is_rolling_24h) and params.preset != "all"
        and bool(bounds.start_day) and bounds.start_day == bounds.end_day
    )
    is_single_day = (not bounds.is_rolling_24h) and bool(
        explicit_single or (len(daily_keys) == 1 and min_hit_day == max_hit_day)
    )
    single_day_date = bounds.start_day if explicit_single else (daily_keys[0] if len(daily_keys) == 1 else "")
    return daily_map, min_hit_day, max_hit_day, daily_keys, is_single_day, single_day_date


def _build_overview_kpi_and_workspaces(
    accum: _OverviewAccum,
    ws_paths: dict[str, str],
    intraday: dict[str, Any] | None,
    daily_map: dict[str, list[Any]],
    merged_subs_cnt: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    non_output = accum.total_input + accum.total_cache
    kpi = {
        "total": accum.total_tokens, "input": accum.total_input, "cache_read": accum.total_cache,
        "output": accum.total_output, "requests": accum.req_count, "main_convs": len(accum.active_roots),
        "merged_subagents": merged_subs_cnt,
        "active_buckets": intraday["active_slots"] if intraday is not None else len(daily_map),
        "active_hours": accum.active_hours,
        "avg_per_req": (accum.total_tokens / accum.req_count) if accum.req_count > 0 else 0.0,
        "avg_output_per_req": (accum.total_output / accum.req_count) if accum.req_count > 0 else 0.0,
        "cache_rate": (accum.total_cache / non_output) if non_output > 0 else 0.0,
        "non_output": non_output,
    }
    workspaces = sorted(
        [
            {
                "name": ws_name, "path": ws_paths.get(ws_name, ""), "total": wv[3], "input": wv[0],
                "cache_read": wv[1], "output": wv[2], "requests": wv[4], "main_convs": len(wv[5]),
                "share": (wv[3] / accum.total_tokens) if accum.total_tokens > 0 else 0.0,
            }
            for ws_name, wv in accum.ws_agg.items() if (wv[3] > 0 or wv[4] > 0)
        ],
        key=lambda w: (-w["total"], -w["requests"], w["name"].lower()),
    )
    return kpi, workspaces


def _count_merged_subagents(
    conn: sqlite3.Connection,
    req_count: int,
    where_sql: str,
    bind: list[Any],
) -> int:
    if req_count <= 0:
        return 0
    sub_row = conn.execute(
        f"SELECT COUNT(DISTINCT conv_idx) FROM records WHERE conv_idx != root_idx AND ({where_sql})",
        bind,
    ).fetchone()
    return int(sub_row[0]) if sub_row else 0


def query_heatmap(db_path: Path, params: QueryParams) -> dict[str, Any]:
    """Lightweight `/api/heatmap` query returning only metadata header and heatmap summary."""
    with open_ro_snapshot(db_path) as conn:
        meta = _read_meta_dict(conn)
        data_version = meta.get("data_version", "")
        min_ts, max_ts = _meta_int_opt(meta, "min_ts"), _meta_int_opt(meta, "max_ts")
        tz, tz_info = params.tz_offset, _get_zoneinfo(params.tz)
        heatmap = resolve_standalone_heatmap(
            conn, db_path, data_version, params,
            min_ts=min_ts, max_ts=max_ts, tz=tz, tz_info=tz_info,
            query_fn=_query_scoped_heatmap,
        )
        return {
            "ok": True,
            "data_version": data_version,
            "generated_at": meta.get("generated_at", ""),
            "heatmap": heatmap,
        }


def _assemble_overview_payload(
    conn: sqlite3.Connection, db_path: Path, meta: dict[str, str], params: QueryParams,
    bounds: _TimeBounds, accum: _OverviewAccum, *, model_names: list[str], ws_paths: dict[str, str],
    prev_kpi: dict[str, Any] | None, where_sql: str, bind: list[Any], is_empty: bool,
    min_ts: int | None, max_ts: int | None, daily_win: tuple[dict[str, list[Any]], str, str, list[str], bool, str],
    intraday_res: tuple[dict[str, Any] | None, list[float], dict[str, list[float]], list[float], dict[str, list[float]]],
    m_speeds: list[list[float]], m_ttfts: list[list[float]], merged_subs_cnt: int, tz: int, tz_info: Any,
) -> dict[str, Any]:
    daily_map, min_hit_day, max_hit_day, daily_keys, is_single_day, single_day_date = daily_win
    intraday, valid_speeds, daily_speed_map, valid_ttfts, daily_ttft_map = intraday_res
    kpi, workspaces = _build_overview_kpi_and_workspaces(accum, ws_paths, intraday, daily_map, merged_subs_cnt)
    trend = _build_token_trend(intraday, accum.req_count, single_day_date, daily_keys, daily_map)
    speed_block = _build_speed_summary(
        accum.req_count, valid_speeds, accum.valid_out_sum, accum.valid_dur_sum,
        None, intraday, single_day_date, daily_keys, daily_speed_map, trend["mode"],
    )
    speed_block.update(
        _build_ttft_summary(
            valid_ttfts, intraday, daily_keys, daily_ttft_map,
            single_day_date=single_day_date, default_mode=trend["mode"],
        )
    )
    return {
        "ok": True, "data_version": meta.get("data_version", ""), "generated_at": meta.get("generated_at", ""),
        "active_hours": accum.active_hours, "kpi": kpi, "prev_kpi": prev_kpi,
        "sparklines": _build_sparklines(
            intraday, accum.req_count, daily_keys, daily_map,
            daily_speed_map=daily_speed_map, daily_ttft_map=daily_ttft_map,
        ),
        "trend": trend,
        "models_summary": _build_models_summary(
            model_names, accum.m_reqs, accum.m_inp, accum.m_cch, accum.m_out,
            accum.m_tot, m_speeds, accum.m_valid_out, accum.m_valid_dur, m_ttfts=m_ttfts,
        ),
        "workspaces": workspaces,
        "tools": query_overview_tools(conn, where_sql, bind, is_empty=is_empty),
        "heatmap": resolve_overview_heatmap(
            conn, db_path, meta.get("data_version", ""), params, bounds, accum,
            min_ts=min_ts, max_ts=max_ts, min_hit_day=min_hit_day, max_hit_day=max_hit_day,
            is_single_day=is_single_day, single_day_date=single_day_date, tz=tz, tz_info=tz_info,
            query_fn=_query_scoped_heatmap,
        ),
        "speed": speed_block,
    }


def query_overview(db_path: Path, params: QueryParams) -> dict[str, Any]:
    """Compute complete overview payload using packed-key SQL GROUP BY pushdown & ZoneInfo."""
    with open_ro_snapshot(db_path) as conn:
        meta = _read_meta_dict(conn)
        min_ts, max_ts = _meta_int_opt(meta, "min_ts"), _meta_int_opt(meta, "max_ts")
        # Older snapshots (< v4) have only combined duration; never infer TTFT from it.
        has_ttft = (_meta_int_opt(meta, "schema_version") or 0) >= 4
        model_names, n_models = _load_model_names(conn)
        root_ws, ws_paths, max_root_idx = _load_root_workspaces(conn)
        bounds = _resolve_time_bounds(params)
        prev_kpi = _query_prev_kpi(conn, _resolve_prev_bounds(params, bounds, min_ts), params, has_ttft=has_ttft)
        where_sql, bind, is_empty = _build_record_where(
            start_ts=bounds.start_ts, end_ts=bounds.end_ts, models=params.models,
            workspaces=params.workspaces, exclude_workspaces=params.exclude_workspaces,
        )
        tz, tz_info = params.tz_offset, _get_zoneinfo(params.tz)
        today_str = _day_num_to_iso(_local_day_num(params.now_ts, tz, tz_info))
        eff_lo, eff_hi = _clamp_offset_bounds(min_ts, max_ts, bounds)
        off_sql, off_bind = _build_local_offset_sql(tz, tz_info, eff_lo, eff_hi, col="ts")
        grouped_cells = (
            []
            if is_empty
            else _fetch_grouped_overview_cells(
                conn, where_sql, bind, off_sql, off_bind,
                use_packed_key=(n_models <= PACKED_MAX_MODEL_IDX and max_root_idx < PACKED_MAX_ROOT_IDX),
            )
        )
        accum = _accumulate_overview_cells(grouped_cells, n_models, root_ws)
        merged_subs_cnt = _count_merged_subagents(conn, accum.req_count, where_sql, bind)
        daily_win = _resolve_daily_window(params, bounds, accum)
        m_speeds: list[list[float]] = [[] for _ in range(n_models)]
        m_ttfts: list[list[float]] = [[] for _ in range(n_models)]
        intraday_res = _resolve_intraday_and_speeds(
            conn, params, bounds, accum, grouped_cells, where_sql=where_sql, bind=bind,
            off_sql=off_sql, off_bind=off_bind, n_models=n_models, m_speeds=m_speeds,
            is_single_day=daily_win[4], single_day_date=daily_win[5], today_str=today_str,
            tz=tz, tz_info=tz_info, has_ttft=has_ttft, m_ttfts=m_ttfts,
        )
        return _assemble_overview_payload(
            conn, db_path, meta, params, bounds, accum, model_names=model_names, ws_paths=ws_paths,
            prev_kpi=prev_kpi, where_sql=where_sql, bind=bind, is_empty=is_empty, min_ts=min_ts, max_ts=max_ts,
            daily_win=daily_win, intraday_res=intraday_res, m_speeds=m_speeds, m_ttfts=m_ttfts,
            merged_subs_cnt=merged_subs_cnt, tz=tz, tz_info=tz_info,
        )


__all__ = [
    "_collect_multiday_speeds",
    "_load_root_workspaces",
    "_query_scoped_heatmap",
    "_ttft_stats",
    "query_heatmap",
    "query_overview",
]
