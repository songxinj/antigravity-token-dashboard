"""Overview SQLite3 query orchestrator (`/api/overview`)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from collector.core.sqlite_io import connect_dashboard_ro_with_retry
from collector.queries.filters import (
    HOUR_AXIS_LABELS,
    QueryParams,
    _build_record_where,
    _meta_int_opt,
    _read_meta_dict,
)
from collector.queries.heatmap_cache import resolve_overview_heatmap
from collector.queries.meta import _fetch_grouped_overview_cells, _query_prev_kpi
from collector.queries.overview_cells import (
    _OverviewAccum,
    _accumulate_overview_cells,
    _clamp_offset_bounds,
    _collect_multiday_speeds,
    _load_root_workspaces,
    _query_scoped_heatmap,
)
from collector.queries.pop_bounds import _resolve_prev_bounds, _resolve_time_bounds
from collector.queries.summaries import _build_models_summary, _build_speed_summary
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


def _fetch_intraday_hits(
    conn: sqlite3.Connection,
    where_sql: str,
    bind: list[Any],
    req_count: int,
    n_models: int,
    m_speeds: list[list[float]],
) -> tuple[list[tuple[int, int, int, int, int, int, float | None]], list[float]]:
    if req_count <= 0:
        return [], []
    hits: list[tuple[int, int, int, int, int, int, float | None]] = []
    valid_speeds: list[float] = []
    rows = conn.execute(
        f"SELECT ts, root_idx, model_idx, input_tokens, cache_read_tokens, output_tokens, dur_s "
        f"FROM records WHERE {where_sql}",
        bind,
    ).fetchall()
    for ts, r_idx, m_idx, inp, cch, out, dur in rows:
        spd: float | None = None
        if dur > 0.0:
            spd = out / dur
            valid_speeds.append(spd)
            if 0 <= m_idx < n_models:
                m_speeds[m_idx].append(spd)
        hits.append((ts, r_idx, inp, cch, out, inp + cch + out, spd))
    return hits, valid_speeds


def _fetch_past_day_hourly(
    conn: sqlite3.Connection,
    grouped_cells: list[Any],
    where_sql: str,
    bind: list[Any],
    off_sql: str,
    off_bind: list[int],
    req_count: int,
    n_models: int,
    m_speeds: list[list[float]],
    single_day_date: str,
) -> tuple[dict[str, Any], list[float]]:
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
    valid_speeds: list[float] = []
    if req_count > 0:
        rows = conn.execute(
            f"SELECT (((ls % 86400) + 86400) % 86400) / 3600, model_idx, CAST(output_tokens AS REAL) / dur_s "
            f"FROM (SELECT (ts + {off_sql}) AS ls, model_idx, output_tokens, dur_s "
            f"      FROM records WHERE {where_sql} AND dur_s > 0)",
            [*off_bind, *bind],
        ).fetchall()
        for hr_raw, m_idx, spd in rows:
            valid_speeds.append(spd)
            if 0 <= m_idx < n_models:
                m_speeds[m_idx].append(spd)
            hourly_speeds[int(hr_raw)].append(spd)
    intraday = {
        "mode": "pastDay", "bucket_min": 60, "labels": list(HOUR_AXIS_LABELS),
        "tooltip_labels": list(HOUR_AXIS_LABELS), "slots": hourly, "speeds": hourly_speeds,
        "active_slots": sum(1 for sl in hourly if sl[4] > 0), "range_str": single_day_date,
    }
    return intraday, valid_speeds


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
) -> tuple[dict[str, Any] | None, list[float], dict[str, list[float]]]:
    if bounds.is_rolling_24h or (is_single_day and single_day_date == today_str):
        hits, valid_speeds = _fetch_intraday_hits(
            conn, where_sql, bind, accum.req_count, n_models, m_speeds
        )
        intraday = (
            _build_rolling_24h_timeline(hits, bounds.rolling_end_sec, tz, tz_info, start_sec_override=bounds.start_ts)
            if bounds.is_rolling_24h
            else _build_today_timeline(hits, today_str, accum.req_count, params.now_ts, tz, tz_info)
        )
        return intraday, valid_speeds, {}

    if is_single_day:
        intraday, valid_speeds = _fetch_past_day_hourly(
            conn, grouped_cells, where_sql, bind, off_sql, off_bind,
            accum.req_count, n_models, m_speeds, single_day_date,
        )
        return intraday, valid_speeds, {}

    if accum.req_count > 0:
        valid_speeds, daily_speed_map = _collect_multiday_speeds(
            conn, where_sql, bind, off_sql, off_bind, n_models, m_speeds, accum.min_day_num, accum.max_day_num
        )
        return None, valid_speeds, daily_speed_map
    return None, [], {}


def query_overview(db_path: Path, params: QueryParams) -> dict[str, Any]:
    """Compute complete overview payload using packed-key SQL GROUP BY pushdown & ZoneInfo."""
    conn = connect_dashboard_ro_with_retry(db_path)
    try:
        meta = _read_meta_dict(conn)
        min_ts, max_ts = _meta_int_opt(meta, "min_ts"), _meta_int_opt(meta, "max_ts")
        model_rows = conn.execute("SELECT idx, name FROM models").fetchall()
        n_models = (max(r[0] for r in model_rows) + 1) if model_rows else 0
        model_names = ["unknown"] * n_models
        for m_idx, m_name in model_rows:
            model_names[m_idx] = m_name

        root_ws, ws_paths, max_root_idx = _load_root_workspaces(conn)
        bounds = _resolve_time_bounds(params)
        prev_kpi = _query_prev_kpi(conn, _resolve_prev_bounds(params, bounds, min_ts), params)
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
                use_packed_key=(n_models <= 4096 and max_root_idx < 16_777_216),
            )
        )
        accum = _accumulate_overview_cells(grouped_cells, n_models, root_ws)

        merged_subs_cnt = 0
        if accum.req_count > 0:
            sub_row = conn.execute(
                f"SELECT COUNT(DISTINCT conv_idx) FROM records WHERE conv_idx != root_idx AND ({where_sql})", bind
            ).fetchone()
            merged_subs_cnt = int(sub_row[0]) if sub_row else 0

        daily_map = {_day_num_to_iso(dn): sl for dn, sl in accum.daily_by_num.items()}
        min_hit_day = _day_num_to_iso(accum.min_day_num) if accum.min_day_num is not None else ""
        max_hit_day = _day_num_to_iso(accum.max_day_num) if accum.max_day_num is not None else ""
        daily_keys = _build_daily_timeline_keys(
            daily_map, min_hit_day, max_hit_day,
            "" if params.preset == "all" else bounds.start_day,
            "" if params.preset == "all" else bounds.end_day,
        )
        explicit_single = (not bounds.is_rolling_24h) and params.preset != "all" and bool(bounds.start_day) and bounds.start_day == bounds.end_day
        is_single_day = (not bounds.is_rolling_24h) and bool(explicit_single or (len(daily_keys) == 1 and min_hit_day == max_hit_day))
        single_day_date = bounds.start_day if explicit_single else (daily_keys[0] if len(daily_keys) == 1 else "")

        m_speeds: list[list[float]] = [[] for _ in range(n_models)]
        intraday, valid_speeds, daily_speed_map = _resolve_intraday_and_speeds(
            conn, params, bounds, accum, grouped_cells, where_sql=where_sql, bind=bind,
            off_sql=off_sql, off_bind=off_bind, n_models=n_models, m_speeds=m_speeds,
            is_single_day=is_single_day, single_day_date=single_day_date, today_str=today_str, tz=tz, tz_info=tz_info,
        )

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
        trend = _build_token_trend(intraday, accum.req_count, single_day_date, daily_keys, daily_map)
        workspaces = sorted(
            [
                {
                    "name": ws_name, "path": ws_paths.get(ws_name, ""), "total": wv[3], "input": wv[0],
                    "cache_read": wv[1], "output": wv[2], "requests": wv[4], "main_convs": len(wv[5]),
                    "share": (wv[3] / accum.total_tokens) if accum.total_tokens > 0 else 0.0,
                }
                for ws_name, wv in accum.ws_agg.items() if wv[3] > 0
            ],
            key=lambda w: (-w["total"], w["name"].lower()),
        )

        return {
            "ok": True,
            "data_version": meta.get("data_version", ""),
            "generated_at": meta.get("generated_at", ""),
            "active_hours": accum.active_hours,
            "kpi": kpi,
            "prev_kpi": prev_kpi,
            "sparklines": _build_sparklines(intraday, accum.req_count, daily_keys, daily_map),
            "trend": trend,
            "models_summary": _build_models_summary(
                model_names, accum.m_reqs, accum.m_inp, accum.m_cch, accum.m_out,
                accum.m_tot, m_speeds, accum.m_valid_out, accum.m_valid_dur,
            ),
            "workspaces": workspaces,
            "tools": query_overview_tools(conn, where_sql, bind, is_empty=is_empty),
            "heatmap": resolve_overview_heatmap(
                conn, db_path, meta.get("data_version", ""), params, bounds, accum,
                min_ts=min_ts, max_ts=max_ts, min_hit_day=min_hit_day, max_hit_day=max_hit_day,
                is_single_day=is_single_day, single_day_date=single_day_date, tz=tz, tz_info=tz_info,
                query_fn=_query_scoped_heatmap,
            ),
            "speed": _build_speed_summary(
                accum.req_count, valid_speeds, accum.valid_out_sum, accum.valid_dur_sum,
                None, intraday, single_day_date, daily_keys, daily_speed_map, trend["mode"],
            ),
        }
    finally:
        conn.close()


__all__ = [
    "_collect_multiday_speeds",
    "_load_root_workspaces",
    "_query_scoped_heatmap",
    "query_overview",
]
