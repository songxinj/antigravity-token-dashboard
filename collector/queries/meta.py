"""Global dataset metadata (`/api/meta`), previous-period PoP KPI, and packed-key overview SQL."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from collector.core.constants import NO_WORKSPACE_LABEL
from collector.core.sqlite_io import connect_dashboard_ro_with_retry, is_missing_table_error
from collector.queries.filters import (
    API_VERSION,
    QueryParams,
    _build_record_where,
    _meta_int_opt,
    _read_meta_dict,
)
from collector.queries.tools import query_tools_meta
from collector.queries.time_math import _PrevBounds


def _query_workspaces_meta(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Read pre-aggregated `workspaces` table with missing-table fallback for v1 fixtures."""
    try:
        rows = conn.execute(
            "SELECT name, workspace_path, total_tokens, conv_count, rec_count "
            "FROM workspaces ORDER BY total_tokens DESC, name_lower ASC"
        ).fetchall()
        return [
            {
                "name": r[0] or NO_WORKSPACE_LABEL,
                "path": r[1] or "",
                "total": int(r[2]),
                "main_convs": int(r[3]),
                "requests": int(r[4]),
            }
            for r in rows
        ]
    except sqlite3.OperationalError as exc:
        if not is_missing_table_error(exc):
            raise

    ws_map: dict[str, dict[str, Any]] = {}
    for name_raw, path_raw, cnt in conn.execute(
        "SELECT workspace, MAX(CASE WHEN workspace_path != '' THEN workspace_path ELSE '' END), COUNT(*) "
        "FROM conversations WHERE root_idx = idx GROUP BY workspace"
    ).fetchall():
        name = name_raw or NO_WORKSPACE_LABEL
        ws_map[name] = {"name": name, "path": path_raw or "", "total": 0, "main_convs": cnt, "requests": 0}

    for name_raw, tot, reqs in conn.execute(
        "SELECT workspace, COALESCE(SUM(input_tokens + cache_read_tokens + output_tokens), 0), COUNT(*) "
        "FROM records GROUP BY workspace"
    ).fetchall():
        name = name_raw or NO_WORKSPACE_LABEL
        entry = ws_map.get(name)
        if entry is None:
            entry = {"name": name, "path": "", "total": 0, "main_convs": 0, "requests": 0}
            ws_map[name] = entry
        entry["total"] = tot
        entry["requests"] = reqs

    return sorted(ws_map.values(), key=lambda w: (-w["total"], w["name"].lower()))


def query_meta(db_path: Path) -> dict[str, Any]:
    """Return global dataset metadata, models list, and workspaces list from `dashboard.sqlite`."""
    conn = connect_dashboard_ro_with_retry(db_path)
    try:
        meta = _read_meta_dict(conn)
        model_rows = conn.execute(
            "SELECT idx, name, total_tokens, total_requests "
            "FROM models ORDER BY total_tokens DESC, name ASC"
        ).fetchall()
        models = [{"idx": r[0], "name": r[1], "total": r[2], "requests": r[3]} for r in model_rows]
        tools_meta, tools_total_calls = query_tools_meta(conn)
        return {
            "ok": True,
            "api_version": API_VERSION,
            "data_version": meta.get("data_version", ""),
            "generated_at": meta.get("generated_at", ""),
            "root": meta.get("root", ""),
            "min_ts": _meta_int_opt(meta, "min_ts"),
            "max_ts": _meta_int_opt(meta, "max_ts"),
            "last_sync_ms": _meta_int_opt(meta, "last_sync_ms"),
            "total_convs": int(meta.get("total_convs") or 0),
            "main_convs": int(meta.get("main_convs") or 0),
            "subagent_convs": int(meta.get("subagent_convs") or 0),
            "total_records": int(meta.get("total_records") or 0),
            "total_tool_calls": int(meta.get("total_tool_calls") or tools_total_calls),
            "models": models,
            "tools": tools_meta,
            "workspaces": _query_workspaces_meta(conn),
        }
    finally:
        conn.close()


def _query_prev_kpi(
    conn: sqlite3.Connection,
    prev: _PrevBounds | None,
    params: QueryParams,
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
            "by_model": [],
        }

    rows = conn.execute(
        f"SELECT root_idx, model_idx, COUNT(*), "
        f"SUM(input_tokens), SUM(cache_read_tokens), SUM(output_tokens), "
        f"SUM(CASE WHEN dur_s > 0 THEN output_tokens ELSE 0 END), "
        f"SUM(CASE WHEN dur_s > 0 THEN dur_s ELSE 0.0 END) "
        f"FROM records WHERE {where_sql} GROUP BY root_idx, model_idx",
        bind,
    ).fetchall()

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
        "by_model": [[m_k, v[0], v[1], v[2]] for m_k, v in sorted(by_model.items())],
    }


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
    dn_expr = "CASE WHEN ls >= 0 THEN ls / 86400 ELSE (ls - 86399) / 86400 END"
    hr_expr = "(((ls % 86400) + 86400) % 86400) / 3600"

    if use_packed_key:
        rows = conn.execute(
            f"SELECT (({dn_expr} + 65536) << 41) "
            f"     | (({hr_expr} & 31) << 36) "
            f"     | ((model_idx & 4095) << 24) "
            f"     | (root_idx & 16777215) AS pk, "
            f"       COUNT(*), SUM(input_tokens), SUM(cache_read_tokens), SUM(output_tokens), "
            f"       SUM(CASE WHEN dur_s > 0 THEN output_tokens ELSE 0 END), "
            f"       SUM(CASE WHEN dur_s > 0 THEN dur_s ELSE 0.0 END) "
            f"FROM ({inner}) GROUP BY 1",
            [*off_bind, *bind],
        ).fetchall()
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

    return conn.execute(
        f"SELECT {dn_expr} AS dn, {hr_expr} AS hr, model_idx, root_idx, "
        f"       COUNT(*), SUM(input_tokens), SUM(cache_read_tokens), SUM(output_tokens), "
        f"       SUM(CASE WHEN dur_s > 0 THEN output_tokens ELSE 0 END), "
        f"       SUM(CASE WHEN dur_s > 0 THEN dur_s ELSE 0.0 END) "
        f"FROM ({inner}) GROUP BY 1, 2, 3, 4",
        [*off_bind, *bind],
    ).fetchall()
