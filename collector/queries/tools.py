"""SQLite3 tool call aggregation queries for `/api/meta`, `/api/overview`, and `/api/conversations/<id>`."""

from __future__ import annotations

import sqlite3
from typing import Any

from collector.core.sqlite_io import is_missing_table_error


def _empty_tools_summary() -> dict[str, Any]:
    return {
        "total_calls": 0,
        "ok_calls": 0,
        "error_calls": 0,
        "cancelled_calls": 0,
        "other_calls": 0,
        "success_rate": None,
        "total_dur_s": 0.0,
        "avg_dur_s": None,
        "total_tokens": 0,
        "input": 0,
        "cache_read": 0,
        "output": 0,
        "active_tools": 0,
        "active_convs": 0,
        "main_calls": 0,
        "sub_calls": 0,
        "items": [],
    }


def query_tools_meta(conn: sqlite3.Connection) -> tuple[list[dict[str, Any]], int]:
    """Return `(tools_list, total_tool_calls)` for `/api/meta`, tolerating legacy v1/v2 schemas."""
    try:
        rows = conn.execute(
            "SELECT idx, name, total_calls, total_tokens, total_dur_s "
            "FROM tools ORDER BY total_calls DESC, name_lower ASC"
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if is_missing_table_error(exc):
            return [], 0
        raise
    tools_out = [
        {
            "idx": int(r[0]),
            "name": str(r[1]),
            "calls": int(r[2]),
            "total_tokens": int(r[3]),
            "total_dur_s": round(float(r[4]), 2),
        }
        for r in rows
    ]
    return tools_out, sum(item["calls"] for item in tools_out)


def _summarize_tool_rows(
    rows: list[tuple[Any, ...]],
    tool_names: dict[int, str],
) -> tuple[list[dict[str, Any]], tuple[int, int, int, int, int, float, int, int, int]]:
    total_calls = ok_calls = err_calls = cancel_calls = other_calls = 0
    total_dur = 0.0
    tot_inp = tot_cch = tot_out = 0
    raw_items: list[dict[str, Any]] = []

    for t_idx, cnt, ok_c, err_c, can_c, oth_c, dur_sum, inp_s, cch_s, out_s in rows:
        cnt_i, ok_i = int(cnt), int(ok_c or 0)
        err_i, can_i, oth_i = int(err_c or 0), int(can_c or 0), int(oth_c or 0)
        dur_f = float(dur_sum or 0.0)
        inp_i, cch_i, out_i = int(inp_s or 0), int(cch_s or 0), int(out_s or 0)
        tok_i = inp_i + cch_i + out_i

        total_calls += cnt_i
        ok_calls += ok_i
        err_calls += err_i
        cancel_calls += can_i
        other_calls += oth_i
        total_dur += dur_f
        tot_inp += inp_i
        tot_cch += cch_i
        tot_out += out_i

        raw_items.append(
            {
                "tool_idx": int(t_idx),
                "name": tool_names.get(int(t_idx), "unknown"),
                "calls": cnt_i,
                "ok_calls": ok_i,
                "error_calls": err_i,
                "cancelled_calls": can_i,
                "other_calls": oth_i,
                "success_rate": (ok_i / cnt_i) if cnt_i > 0 else None,
                "total_dur_s": round(dur_f, 2),
                "avg_dur_s": round(dur_f / cnt_i, 2) if cnt_i > 0 else None,
                "input": inp_i,
                "cache_read": cch_i,
                "output": out_i,
                "total_tokens": tok_i,
            }
        )

    total_tokens = tot_inp + tot_cch + tot_out
    for it in raw_items:
        it["call_share"] = (it["calls"] / total_calls) if total_calls > 0 else 0.0
        it["dur_share"] = (it["total_dur_s"] / total_dur) if total_dur > 0.0 else 0.0
        it["token_share"] = (it["total_tokens"] / total_tokens) if total_tokens > 0 else 0.0
    raw_items.sort(key=lambda x: (-x["calls"], -x["total_tokens"], x["name"].lower()))
    totals = (total_calls, ok_calls, err_calls, cancel_calls, other_calls, total_dur, tot_inp, tot_cch, tot_out)
    return raw_items, totals


def _query_tools_aggregate(
    conn: sqlite3.Connection,
    where_sql: str,
    bind: list[Any],
    *,
    scope_col: str | None = None,
    scope_idx: int | None = None,
    is_empty: bool = False,
) -> dict[str, Any]:
    """Aggregate filtered `tool_calls` rows by `tool_idx` in a single SQLite pass."""
    if is_empty:
        return _empty_tools_summary()
    try:
        tool_names = {int(r[0]): str(r[1]) for r in conn.execute("SELECT idx, name FROM tools").fetchall()}
    except sqlite3.OperationalError as exc:
        if is_missing_table_error(exc):
            return _empty_tools_summary()
        raise
    if not tool_names:
        return _empty_tools_summary()

    if scope_col is not None and scope_idx is not None:
        full_where = f"{scope_col} = ? AND ({where_sql})"
        full_bind: list[Any] = [scope_idx, *bind]
    else:
        full_where = where_sql
        full_bind = list(bind)

    try:
        rows = conn.execute(
            f"SELECT tool_idx, COUNT(*), "
            f"SUM(CASE WHEN status = 0 THEN 1 ELSE 0 END), "
            f"SUM(CASE WHEN status = 1 THEN 1 ELSE 0 END), "
            f"SUM(CASE WHEN status = 2 THEN 1 ELSE 0 END), "
            f"SUM(CASE WHEN status NOT IN (0, 1, 2) THEN 1 ELSE 0 END), "
            f"COALESCE(SUM(dur_s), 0.0), COALESCE(SUM(input_tokens), 0), "
            f"COALESCE(SUM(cache_read_tokens), 0), COALESCE(SUM(output_tokens), 0) "
            f"FROM tool_calls WHERE {full_where} GROUP BY tool_idx",
            full_bind,
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if is_missing_table_error(exc):
            return _empty_tools_summary()
        raise
    if not rows:
        return _empty_tools_summary()

    raw_items, totals = _summarize_tool_rows(rows, tool_names)
    total_calls, ok_calls, err_calls, cancel_calls, other_calls, total_dur, tot_inp, tot_cch, tot_out = totals
    total_tokens = tot_inp + tot_cch + tot_out

    active_convs = 0
    main_calls = total_calls
    sub_calls = 0
    if scope_col is None:
        c_row = conn.execute(f"SELECT COUNT(DISTINCT root_idx) FROM tool_calls WHERE {full_where}", full_bind).fetchone()
        active_convs = int(c_row[0]) if c_row else 0
    elif scope_col == "root_idx" and scope_idx is not None:
        m_row = conn.execute(
            f"SELECT COALESCE(SUM(CASE WHEN conv_idx = ? THEN 1 ELSE 0 END), 0) FROM tool_calls WHERE {full_where}",
            [scope_idx, *full_bind],
        ).fetchone()
        main_calls = int(m_row[0]) if m_row else 0
        sub_calls = max(0, total_calls - main_calls)

    return {
        "total_calls": total_calls,
        "ok_calls": ok_calls,
        "error_calls": err_calls,
        "cancelled_calls": cancel_calls,
        "other_calls": other_calls,
        "success_rate": (ok_calls / total_calls) if total_calls > 0 else None,
        "total_dur_s": round(total_dur, 2),
        "avg_dur_s": round(total_dur / total_calls, 2) if total_calls > 0 else None,
        "total_tokens": total_tokens,
        "input": tot_inp,
        "cache_read": tot_cch,
        "output": tot_out,
        "active_tools": len(raw_items),
        "active_convs": active_convs,
        "main_calls": main_calls,
        "sub_calls": sub_calls,
        "items": raw_items,
    }


def query_overview_tools(
    conn: sqlite3.Connection,
    where_sql: str,
    bind: list[Any],
    *,
    is_empty: bool = False,
) -> dict[str, Any]:
    """Query filtered global tool usage breakdown for `/api/overview`."""
    return _query_tools_aggregate(conn, where_sql, bind, is_empty=is_empty)


def query_detail_tools(
    conn: sqlite3.Connection,
    scope_col: str,
    c_idx: int,
    where_sql: str,
    bind: list[Any],
    *,
    is_empty: bool = False,
) -> dict[str, Any]:
    """Query filtered per-conversation (or rollup) tool usage breakdown for `/api/conversations/<id>`."""
    return _query_tools_aggregate(
        conn, where_sql, bind, scope_col=scope_col, scope_idx=c_idx, is_empty=is_empty
    )
