"""Overview SQLite3 query engine (packed-key SQL GROUP BY pushdown + DST-safe ZoneInfo)."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from itertools import chain
from pathlib import Path
from typing import Any

from collector.db import connect_dashboard_ro_with_retry
from collector.models import NO_WORKSPACE_LABEL
from collector.query_common import (
    HOUR_AXIS_LABELS,
    QueryParams,
    _build_local_offset_sql,
    _build_record_where,
    _day_num_to_iso,
    _get_zoneinfo,
    _local_day_num,
    _meta_int_opt,
    _read_meta_dict,
    _resolve_prev_bounds,
    _resolve_time_bounds,
)
from collector.query_meta import (  # noqa: F401
    _fetch_grouped_overview_cells,
    _query_prev_kpi,
    query_meta,
)
from collector.query_summaries import (
    _build_heatmap_summary,
    _build_models_summary,
    _build_speed_summary,
)
from collector.query_tools import query_overview_tools
from collector.query_timelines import (
    _build_daily_timeline_keys,
    _build_rolling_24h_timeline,
    _build_sparklines,
    _build_today_timeline,
    _build_token_trend,
    _new_slot,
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
    sp_rows = conn.execute(
        f"SELECT CASE WHEN ls >= 0 THEN ls / 86400 ELSE (ls - 86399) / 86400 END, "
        f"model_idx, CAST(output_tokens AS REAL) / dur_s "
        f"FROM (SELECT (ts + {off_sql}) AS ls, model_idx, output_tokens, dur_s "
        f"      FROM records WHERE {where_sql} AND dur_s > 0)",
        [*off_bind, *bind],
    ).fetchall()
    if not sp_rows:
        return [], {}

    m_app = [lst.append for lst in m_speeds]
    extra_speeds: list[float] = []
    use_flat_days = (
        min_day_num is not None
        and max_day_num is not None
        and 0 <= (max_day_num - min_day_num) <= 2048
    )

    if use_flat_days:
        assert min_day_num is not None and max_day_num is not None
        base_dn = min_day_num
        span = max_day_num - base_dn + 1
        day_buckets: list[list[float]] = [[] for _ in range(span)]
        d_app = [lst.append for lst in day_buckets]
        for dn_raw, m_idx, spd in sp_rows:
            if 0 <= m_idx < n_models:
                m_app[m_idx](spd)
            else:
                extra_speeds.append(spd)
            d_app[dn_raw - base_dn](spd)
        daily_speed_map = {
            _day_num_to_iso(base_dn + idx): spds
            for idx, spds in enumerate(day_buckets)
            if spds
        }
    else:
        daily_speeds_by_num: dict[int, list[float]] = {}
        for dn_raw, m_idx, spd in sp_rows:
            if 0 <= m_idx < n_models:
                m_app[m_idx](spd)
            else:
                extra_speeds.append(spd)
            ds_list = daily_speeds_by_num.get(dn_raw)
            if ds_list is None:
                daily_speeds_by_num[dn_raw] = [spd]
            else:
                ds_list.append(spd)
        daily_speed_map = {_day_num_to_iso(dn): spds for dn, spds in daily_speeds_by_num.items()}

    valid_speeds = list(chain.from_iterable(m_speeds))
    if extra_speeds:
        valid_speeds.extend(extra_speeds)
    return valid_speeds, daily_speed_map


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

    eff_lo, eff_hi = min_ts, max_ts
    if hm_bounds.start_ts is not None:
        eff_lo = max(eff_lo, hm_bounds.start_ts) if eff_lo is not None else hm_bounds.start_ts
    if hm_bounds.end_ts is not None:
        end_incl = hm_bounds.end_ts - 1
        eff_hi = min(eff_hi, end_incl) if eff_hi is not None else end_incl
    if eff_lo is not None and eff_hi is not None and eff_hi < eff_lo:
        eff_lo, eff_hi = min_ts, max_ts
    off_sql, off_bind = _build_local_offset_sql(tz, tz_info, eff_lo, eff_hi, col="ts")

    dn_expr = "CASE WHEN ls >= 0 THEN ls / 86400 ELSE (ls - 86399) / 86400 END"
    hr_expr = "(((ls % 86400) + 86400) % 86400) / 3600"
    rows = conn.execute(
        f"SELECT {dn_expr} AS dn, {hr_expr} AS hr, COUNT(*), "
        f"       SUM(input_tokens + cache_read_tokens + output_tokens) "
        f"FROM (SELECT (ts + {off_sql}) AS ls, input_tokens, cache_read_tokens, output_tokens "
        f"      FROM records WHERE {hm_where}) "
        f"GROUP BY 1, 2",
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
        if hm_min_dn is None or dn < hm_min_dn:
            hm_min_dn = dn
        if hm_max_dn is None or dn > hm_max_dn:
            hm_max_dn = dn

    min_day = _day_num_to_iso(hm_min_dn) if hm_min_dn is not None else ""
    max_day = _day_num_to_iso(hm_max_dn) if hm_max_dn is not None else ""
    return hm_heat, hm_reqs, len(seen_days), min_day, max_day


def query_overview(db_path: Path, params: QueryParams) -> dict[str, Any]:
    """Compute complete overview payload using packed-key SQL GROUP BY pushdown & ZoneInfo."""
    conn = connect_dashboard_ro_with_retry(db_path)
    try:
        meta = _read_meta_dict(conn)
        min_ts = _meta_int_opt(meta, "min_ts")
        max_ts = _meta_int_opt(meta, "max_ts")

        model_rows = conn.execute("SELECT idx, name FROM models").fetchall()
        n_models = (max(r[0] for r in model_rows) + 1) if model_rows else 0
        model_names = ["unknown"] * n_models
        for m_idx, m_name in model_rows:
            model_names[m_idx] = m_name

        root_ws: dict[int, str] = {}
        ws_paths: dict[str, str] = {}
        max_root_idx = 0
        for r_idx, ws_raw, wp_raw in conn.execute(
            "SELECT idx, workspace, workspace_path FROM conversations WHERE root_idx = idx"
        ).fetchall():
            if r_idx > max_root_idx:
                max_root_idx = r_idx
            ws = ws_raw or NO_WORKSPACE_LABEL
            root_ws[r_idx] = ws
            if wp_raw and not ws_paths.get(ws):
                ws_paths[ws] = wp_raw

        bounds = _resolve_time_bounds(params)
        prev_bounds = _resolve_prev_bounds(params, bounds, min_ts)
        prev_kpi = _query_prev_kpi(conn, prev_bounds, params)
        where_sql, bind, is_empty = _build_record_where(
            start_ts=bounds.start_ts,
            end_ts=bounds.end_ts,
            models=params.models,
            workspaces=params.workspaces,
            exclude_workspaces=params.exclude_workspaces,
        )

        tz = params.tz_offset
        tz_info = _get_zoneinfo(params.tz)
        today_day_num = _local_day_num(params.now_ts, tz, tz_info)
        today_str = _day_num_to_iso(today_day_num)
        is_rolling_24h = bounds.is_rolling_24h

        total_input = total_cache = total_output = total_tokens = req_count = 0
        valid_out_sum = 0
        valid_dur_sum = 0.0
        active_roots: set[int] = set()
        merged_subs_cnt = 0

        m_reqs = [0] * n_models
        m_inp = [0] * n_models
        m_cch = [0] * n_models
        m_out = [0] * n_models
        m_tot = [0] * n_models
        m_valid_out = [0] * n_models
        m_valid_dur = [0.0] * n_models
        m_speeds: list[list[float]] = [[] for _ in range(n_models)]

        ws_agg: dict[str, list[Any]] = {}
        heat = [[0] * 24 for _ in range(7)]
        heat_reqs = [[0] * 24 for _ in range(7)]
        hour_seen = [False] * 24
        daily_by_num: dict[int, list[Any]] = {}
        min_day_num: int | None = None
        max_day_num: int | None = None

        eff_lo, eff_hi = min_ts, max_ts
        if bounds.start_ts is not None:
            eff_lo = max(eff_lo, bounds.start_ts) if eff_lo is not None else bounds.start_ts
        if bounds.end_ts is not None:
            end_incl = bounds.end_ts - 1
            eff_hi = min(eff_hi, end_incl) if eff_hi is not None else end_incl
        if eff_lo is not None and eff_hi is not None and eff_hi < eff_lo:
            eff_lo, eff_hi = min_ts, max_ts
        off_sql, off_bind = _build_local_offset_sql(tz, tz_info, eff_lo, eff_hi, col="ts")

        grouped_cells = (
            []
            if is_empty
            else _fetch_grouped_overview_cells(
                conn,
                where_sql,
                bind,
                off_sql,
                off_bind,
                use_packed_key=(n_models <= 4096 and max_root_idx < 16_777_216),
            )
        )

        get_ws = root_ws.get
        for dn, hr, m_idx, r_idx, cnt, inp, cch, out, vo, vd in grouped_cells:
            tot = inp + cch + out
            total_input += inp
            total_cache += cch
            total_output += out
            total_tokens += tot
            req_count += cnt
            valid_out_sum += vo
            valid_dur_sum += vd
            active_roots.add(r_idx)

            if 0 <= m_idx < n_models:
                m_reqs[m_idx] += cnt
                m_inp[m_idx] += inp
                m_cch[m_idx] += cch
                m_out[m_idx] += out
                m_tot[m_idx] += tot
                m_valid_out[m_idx] += vo
                m_valid_dur[m_idx] += vd

            ws = get_ws(r_idx, NO_WORKSPACE_LABEL)
            w_slot = ws_agg.get(ws)
            if w_slot is None:
                ws_agg[ws] = [inp, cch, out, tot, cnt, {r_idx}]
            else:
                w_slot[0] += inp
                w_slot[1] += cch
                w_slot[2] += out
                w_slot[3] += tot
                w_slot[4] += cnt
                w_slot[5].add(r_idx)

            heat[(dn + 3) % 7][hr] += tot
            heat_reqs[(dn + 3) % 7][hr] += cnt
            hour_seen[hr] = True
            if min_day_num is None or dn < min_day_num:
                min_day_num = dn
            if max_day_num is None or dn > max_day_num:
                max_day_num = dn

            d_sl = daily_by_num.get(dn)
            if d_sl is None:
                daily_by_num[dn] = [inp, cch, out, tot, cnt, {r_idx}]
            else:
                d_sl[0] += inp
                d_sl[1] += cch
                d_sl[2] += out
                d_sl[3] += tot
                d_sl[4] += cnt
                d_sl[5].add(r_idx)

        active_hours = sum(1 for s in hour_seen if s)
        if req_count > 0:
            sub_row = conn.execute(
                f"SELECT COUNT(DISTINCT conv_idx) FROM records WHERE conv_idx != root_idx AND ({where_sql})",
                bind,
            ).fetchone()
            merged_subs_cnt = int(sub_row[0]) if sub_row else 0

        daily_map = {_day_num_to_iso(dn): sl for dn, sl in daily_by_num.items()}
        min_hit_day = _day_num_to_iso(min_day_num) if min_day_num is not None else ""
        max_hit_day = _day_num_to_iso(max_day_num) if max_day_num is not None else ""

        axis_start_day = "" if params.preset == "all" else bounds.start_day
        axis_end_day = "" if params.preset == "all" else bounds.end_day
        daily_keys = _build_daily_timeline_keys(
            daily_map, min_hit_day, max_hit_day, axis_start_day, axis_end_day
        )
        explicit_single_day = (
            (not is_rolling_24h)
            and (params.preset != "all")
            and bool(bounds.start_day)
            and (bounds.start_day == bounds.end_day)
        )
        is_single_day = (not is_rolling_24h) and bool(
            explicit_single_day or (len(daily_keys) == 1 and min_hit_day == max_hit_day)
        )
        single_day_date = (
            bounds.start_day if explicit_single_day else (daily_keys[0] if len(daily_keys) == 1 else "")
        )

        valid_speeds: list[float] = []
        daily_speed_map: dict[str, list[float]] = {}
        intraday: dict[str, Any] | None = None

        if is_rolling_24h or (is_single_day and single_day_date == today_str):
            hits: list[tuple[int, int, int, int, int, int, float | None]] = []
            if req_count > 0:
                for ts, r_idx, m_idx, inp, cch, out, dur in conn.execute(
                    f"SELECT ts, root_idx, model_idx, input_tokens, cache_read_tokens, output_tokens, dur_s "
                    f"FROM records WHERE {where_sql}",
                    bind,
                ).fetchall():
                    spd: float | None = None
                    if dur > 0.0:
                        spd = out / dur
                        valid_speeds.append(spd)
                        if 0 <= m_idx < n_models:
                            m_speeds[m_idx].append(spd)
                    hits.append((ts, r_idx, inp, cch, out, inp + cch + out, spd))
            if is_rolling_24h:
                intraday = _build_rolling_24h_timeline(
                    hits, bounds.rolling_end_sec, tz, tz_info, start_sec_override=bounds.start_ts
                )
            else:
                intraday = _build_today_timeline(hits, today_str, req_count, params.now_ts, tz, tz_info)
        elif is_single_day:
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
            if req_count > 0:
                for hr_raw, m_idx, spd in conn.execute(
                    f"SELECT (((ls % 86400) + 86400) % 86400) / 3600, model_idx, "
                    f"CAST(output_tokens AS REAL) / dur_s "
                    f"FROM (SELECT (ts + {off_sql}) AS ls, model_idx, output_tokens, dur_s "
                    f"      FROM records WHERE {where_sql} AND dur_s > 0)",
                    [*off_bind, *bind],
                ).fetchall():
                    valid_speeds.append(spd)
                    if 0 <= m_idx < n_models:
                        m_speeds[m_idx].append(spd)
                    hourly_speeds[int(hr_raw)].append(spd)
            intraday = {
                "mode": "pastDay",
                "bucket_min": 60,
                "labels": list(HOUR_AXIS_LABELS),
                "tooltip_labels": list(HOUR_AXIS_LABELS),
                "slots": hourly,
                "speeds": hourly_speeds,
                "active_slots": sum(1 for sl in hourly if sl[4] > 0),
                "range_str": single_day_date,
            }
        elif req_count > 0:
            valid_speeds, daily_speed_map = _collect_multiday_speeds(
                conn, where_sql, bind, off_sql, off_bind, n_models, m_speeds, min_day_num, max_day_num
            )

        non_output = total_input + total_cache
        kpi = {
            "total": total_tokens,
            "input": total_input,
            "cache_read": total_cache,
            "output": total_output,
            "requests": req_count,
            "main_convs": len(active_roots),
            "merged_subagents": merged_subs_cnt,
            "active_buckets": intraday["active_slots"] if intraday is not None else len(daily_map),
            "active_hours": active_hours,
            "avg_per_req": (total_tokens / req_count) if req_count > 0 else 0.0,
            "avg_output_per_req": (total_output / req_count) if req_count > 0 else 0.0,
            "cache_rate": (total_cache / non_output) if non_output > 0 else 0.0,
            "non_output": non_output,
        }

        trend = _build_token_trend(intraday, req_count, single_day_date, daily_keys, daily_map)
        workspaces = [
            {
                "name": ws_name,
                "path": ws_paths.get(ws_name, ""),
                "total": wv[3],
                "input": wv[0],
                "cache_read": wv[1],
                "output": wv[2],
                "requests": wv[4],
                "main_convs": len(wv[5]),
                "share": (wv[3] / total_tokens) if total_tokens > 0 else 0.0,
            }
            for ws_name, wv in ws_agg.items()
            if wv[3] > 0
        ]
        workspaces.sort(key=lambda w: (-w["total"], w["name"].lower()))

        hm_scope = params.heatmap_scope
        can_reuse_main_heat = hm_scope == "follow"
        if not can_reuse_main_heat and hm_scope == params.preset:
            scoped_bounds = _resolve_time_bounds(replace(params, preset=hm_scope, start=None, end=None))
            can_reuse_main_heat = (
                scoped_bounds.start_ts == bounds.start_ts and scoped_bounds.end_ts == bounds.end_ts
            )

        if not can_reuse_main_heat:
            hm_heat, hm_reqs, hm_active_days, hm_min_day, hm_max_day = _query_scoped_heatmap(
                conn, params, min_ts, max_ts, tz, tz_info
            )
            hm_is_single = False
            hm_single_date = ""
        else:
            hm_heat = heat
            hm_reqs = heat_reqs
            hm_active_days = len(daily_by_num)
            hm_min_day = min_hit_day
            hm_max_day = max_hit_day
            hm_is_single = (hm_scope == "follow") and is_single_day
            hm_single_date = single_day_date if hm_is_single else ""

        return {
            "ok": True,
            "data_version": meta.get("data_version", ""),
            "generated_at": meta.get("generated_at", ""),
            "active_hours": active_hours,
            "kpi": kpi,
            "prev_kpi": prev_kpi,
            "sparklines": _build_sparklines(intraday, req_count, daily_keys, daily_map),
            "trend": trend,
            "models_summary": _build_models_summary(
                model_names, m_reqs, m_inp, m_cch, m_out, m_tot, m_speeds, m_valid_out, m_valid_dur
            ),
            "workspaces": workspaces,
            "tools": query_overview_tools(conn, where_sql, bind, is_empty=is_empty),
            "heatmap": _build_heatmap_summary(
                hm_heat,
                hm_reqs,
                scope=hm_scope,
                active_days=hm_active_days,
                min_day=hm_min_day,
                max_day=hm_max_day,
                is_single_day=hm_is_single,
                single_day_date=hm_single_date,
            ),
            "speed": _build_speed_summary(
                req_count,
                valid_speeds,
                valid_out_sum,
                valid_dur_sum,
                None,
                intraday,
                single_day_date,
                daily_keys,
                daily_speed_map,
                trend["mode"],
            ),
        }
    finally:
        conn.close()
