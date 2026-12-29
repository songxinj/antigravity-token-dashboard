"""Overview SQLite pushdown helpers: previous-period PoP KPI and bit-packed grouped cells."""

from __future__ import annotations

import sqlite3
from typing import Any

from collector.queries.db_snapshot import SQL_LOCAL_DAY_EXPR, SQL_LOCAL_HOUR_EXPR
from collector.queries.filters import QueryParams, _build_record_where, _calc_percentile
from collector.queries.time_math import _PrevBounds


def _empty_prev_kpi(prev: _PrevBounds) -> dict[str, Any]:
    return {
        "label": prev.label,
        "period_desc": prev.period_desc,
        "total": 0,
        "input": 0,
        "cache_read": 0,
        "output": 0,
        "requests": 0,
        "main_convs": 0,
        "cache_rate": 0.0,
        "avg_per_req": 0.0,
        "weighted_speed": None,
        "ttft_samples": 0,
        "ttft_p50_s": None,
        "by_model": [],
    }


def _aggregate_prev_kpi_rows(
    prev: _PrevBounds,
    rows: list[tuple[Any, ...]],
    *,
    ttft_samples: int = 0,
    ttft_p50_s: float | None = None,
) -> dict[str, Any]:
    roots: set[int] = set()
    by_model: dict[int, list[int]] = {}
    reqs = inp = cch = out = spd_out = 0
    spd_dur = 0.0
    for r_idx, m_idx, cnt, r_inp, r_cch, r_out, r_spd_out, r_spd_dur in rows:
        roots.add(r_idx)
        reqs += cnt
        inp += r_inp
        cch += r_cch
        out += r_out
        spd_out += r_spd_out or 0
        spd_dur += float(r_spd_dur or 0.0)
        bm = by_model.get(m_idx)
        if bm is None:
            by_model[m_idx] = [r_inp, r_cch, r_out]
        else:
            bm[0] += r_inp
            bm[1] += r_cch
            bm[2] += r_out

    tot = inp + cch + out
    non_out = inp + cch
    return {
        "label": prev.label,
        "period_desc": prev.period_desc,
        "total": tot,
        "input": inp,
        "cache_read": cch,
        "output": out,
        "requests": reqs,
        "main_convs": len(roots),
        "cache_rate": (cch / non_out) if non_out > 0 else 0.0,
        "avg_per_req": (tot / reqs) if reqs > 0 else 0.0,
        "weighted_speed": (spd_out / spd_dur) if spd_dur > 0.0 else None,
        "ttft_samples": ttft_samples,
        "ttft_p50_s": ttft_p50_s,
        "by_model": [[m_k, v[0], v[1], v[2]] for m_k, v in sorted(by_model.items())],
    }


def _query_prev_kpi(
    conn: sqlite3.Connection,
    prev: _PrevBounds | None,
    params: QueryParams,
    *,
    has_ttft: bool = False,
) -> dict[str, Any] | None:
    """Single-scan previous-period KPI + per-model breakdown via GROUP BY (root_idx, model_idx)."""
    if prev is None:
        return None
    where_sql, bind, is_empty = _build_record_where(
        start_ts=prev.start_ts,
        end_ts=prev.end_ts,
        models=params.models,
        workspaces=params.workspaces,
        exclude_workspaces=params.exclude_workspaces,
    )
    if is_empty:
        return _empty_prev_kpi(prev)
    rows = conn.execute(
        f"SELECT root_idx, model_idx, COUNT(*), "
        f"SUM(input_tokens), SUM(cache_read_tokens), SUM(output_tokens), "
        f"SUM(CASE WHEN dur_s > 0 THEN output_tokens ELSE 0 END), "
        f"SUM(CASE WHEN dur_s > 0 THEN dur_s ELSE 0.0 END) "
        f"FROM records WHERE {where_sql} GROUP BY root_idx, model_idx",
        bind,
    ).fetchall()
    ttft_samples = 0
    ttft_p50_s: float | None = None
    if has_ttft and rows:
        ttft_vals = [
            float(r[0])
            for r in conn.execute(
                f"SELECT ttft_s FROM records WHERE {where_sql} "
                "AND ttft_s > 0 AND dur_s > 0 AND output_tokens > 0 AND ttft_s <= dur_s + 0.005",
                bind,
            ).fetchall()
        ]
        if ttft_vals:
            ttft_vals.sort()
            ttft_samples = len(ttft_vals)
            ttft_p50_s = _calc_percentile(ttft_vals, 0.5)
    return _aggregate_prev_kpi_rows(prev, rows, ttft_samples=ttft_samples, ttft_p50_s=ttft_p50_s)


def _unpack_overview_cell_rows(
    rows: list[tuple[Any, ...]],
) -> list[tuple[int, int, int, int, int, int, int, int, int, float]]:
    return [
        (
            (pk >> 41) - 65536,
            (pk >> 36) & 0x1F,
            (pk >> 24) & 0xFFF,
            pk & 0xFFFFFF,
            cnt,
            inp,
            cch,
            out,
            vo,
            vd,
        )
        for pk, cnt, inp, cch, out, vo, vd in rows
    ]


def _fetch_grouped_overview_cells(
    conn: sqlite3.Connection,
    where_sql: str,
    bind: list[Any],
    off_sql: str,
    off_bind: list[int],
    *,
    use_packed_key: bool,
) -> list[tuple[int, int, int, int, int, int, int, int, int, float]]:
    """Aggregate filtered records in a single SQLite pass by (day_num, hour, model_idx, root_idx)."""
    inner = (
        f"SELECT (ts + {off_sql}) AS ls, model_idx, root_idx, "
        f"input_tokens, cache_read_tokens, output_tokens, dur_s "
        f"FROM records WHERE {where_sql}"
    )
    agg_cols = (
        "COUNT(*), SUM(input_tokens), SUM(cache_read_tokens), SUM(output_tokens), "
        "SUM(CASE WHEN dur_s > 0 THEN output_tokens ELSE 0 END), "
        "SUM(CASE WHEN dur_s > 0 THEN dur_s ELSE 0.0 END)"
    )
    if use_packed_key:
        rows = conn.execute(
            f"SELECT (({SQL_LOCAL_DAY_EXPR} + 65536) << 41) "
            f"     | (({SQL_LOCAL_HOUR_EXPR} & 31) << 36) "
            f"     | ((model_idx & 4095) << 24) "
            f"     | (root_idx & 16777215) AS pk, {agg_cols} "
            f"FROM ({inner}) GROUP BY 1",
            [*off_bind, *bind],
        ).fetchall()
        return _unpack_overview_cell_rows(rows)

    return conn.execute(
        f"SELECT {SQL_LOCAL_DAY_EXPR} AS dn, {SQL_LOCAL_HOUR_EXPR} AS hr, model_idx, root_idx, "
        f"{agg_cols} FROM ({inner}) GROUP BY 1, 2, 3, 4",
        [*off_bind, *bind],
    ).fetchall()


__all__ = [
    "_fetch_grouped_overview_cells",
    "_query_prev_kpi",
]
