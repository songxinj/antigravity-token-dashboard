"""SQLite3 tool call aggregation queries for `/api/meta`, `/api/overview`, and `/api/conversations/<id>`."""

from __future__ import annotations

import sqlite3
from typing import Any

from collector.core.sqlite_io import is_missing_table_error


def _empty_tools_summary() -> dict[str, Any]:
    return {
        "total_calls": 0, "ok_calls": 0, "error_calls": 0, "cancelled_calls": 0, "other_calls": 0,
        "success_rate": None, "total_dur_s": 0.0, "avg_dur_s": None, "total_tokens": 0,
        "input": 0, "cache_read": 0, "output": 0, "active_tools": 0, "active_convs": 0,
        "main_calls": 0, "sub_calls": 0, "items": [],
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
            "idx": int(r[0]), "name": str(r[1]), "calls": int(r[2]),
            "total_tokens": int(r[3]), "total_dur_s": round(float(r[4]), 2),
        }
        for r in rows
    ]
    return tools_out, sum(item["calls"] for item in tools_out)


def _accumulate_tool_rows(rows: list[tuple[Any, ...]]) -> tuple[dict[int, list[Any]], int]:
    """Roll up `(tool_idx, status)` rows into per-tool accumulators without SQL CASE expressions."""
    by_tool: dict[int, list[Any]] = {}
    main_calls_sum = 0
    for row in rows:
        t_idx, st, cnt_i = int(row[0]), int(row[1]), int(row[2])
        if len(row) >= 8:
            main_calls_sum += int(row[7] or 0)
        acc = by_tool.get(t_idx)
        if acc is None:
            acc = [0, 0, 0, 0, 0, 0.0, 0, 0, 0]
            by_tool[t_idx] = acc
        acc[0] += cnt_i
        acc[st + 1 if 0 <= st <= 2 else 4] += cnt_i
        acc[5] += float(row[3] or 0.0)
        acc[6] += int(row[4] or 0)
        acc[7] += int(row[5] or 0)
        acc[8] += int(row[6] or 0)
    return by_tool, main_calls_sum


def _summarize_tool_rows(
    rows: list[tuple[Any, ...]],
    tool_names: dict[int, str],
) -> tuple[list[dict[str, Any]], tuple[int, int, int, int, int, float, int, int, int, int]]:
    by_tool, main_calls_sum = _accumulate_tool_rows(rows)
    total_calls = ok_calls = err_calls = cancel_calls = other_calls = 0
    total_dur = 0.0
    tot_inp = tot_cch = tot_out = 0
    raw_items: list[dict[str, Any]] = []
    raw_durs: list[float] = []

    for t_idx, acc in by_tool.items():
        cnt_i, ok_i, err_i, can_i, oth_i, dur_f, inp_i, cch_i, out_i = acc
        tok_i = inp_i + cch_i + out_i
        total_calls, ok_calls, err_calls = total_calls + cnt_i, ok_calls + ok_i, err_calls + err_i
        cancel_calls, other_calls, total_dur = cancel_calls + can_i, other_calls + oth_i, total_dur + dur_f
        tot_inp, tot_cch, tot_out = tot_inp + inp_i, tot_cch + cch_i, tot_out + out_i
        raw_durs.append(dur_f)
        raw_items.append(
            {
                "tool_idx": t_idx, "name": tool_names.get(t_idx, "unknown"),
                "calls": cnt_i, "ok_calls": ok_i, "error_calls": err_i, "cancelled_calls": can_i,
                "other_calls": oth_i, "success_rate": (ok_i / cnt_i) if cnt_i > 0 else None,
                "total_dur_s": round(dur_f, 2), "avg_dur_s": round(dur_f / cnt_i, 2) if cnt_i > 0 else None,
                "input": inp_i, "cache_read": cch_i, "output": out_i, "total_tokens": tok_i,
            }
        )

    total_tokens = tot_inp + tot_cch + tot_out
    for it, dur_f in zip(raw_items, raw_durs):
        it["call_share"] = (it["calls"] / total_calls) if total_calls > 0 else 0.0
        # Use unrounded raw duration so tiny sub-10ms calls never yield dur_share > 1.0 or 0.0.
        it["dur_share"] = (dur_f / total_dur) if total_dur > 0.0 else 0.0
        it["token_share"] = (it["total_tokens"] / total_tokens) if total_tokens > 0 else 0.0
    raw_items.sort(key=lambda x: (-x["calls"], -x["total_tokens"], x["name"].lower()))
    totals = (total_calls, ok_calls, err_calls, cancel_calls, other_calls, total_dur, tot_inp, tot_cch, tot_out, main_calls_sum)
    return raw_items, totals


def _build_tools_scope_where(
    where_sql: str,
    bind: list[Any],
    *,
    scope_col: str | None,
    scope_idx: int | None,
    scope_idxs: list[int] | None,
) -> tuple[str, list[Any], bool]:
    if scope_idxs is not None:
        if not scope_idxs:
            return "1 = 0", [], False
        ph = ",".join("?" for _ in scope_idxs)
        return f"conv_idx IN ({ph}) AND ({where_sql})", [*scope_idxs, *bind], scope_idx is not None
    if scope_col is not None and scope_idx is not None:
        return f"{scope_col} = ? AND ({where_sql})", [scope_idx, *bind], scope_col == "root_idx"
    return where_sql, list(bind), False


def _format_tools_result(
    raw_items: list[dict[str, Any]],
    totals: tuple[int, int, int, int, int, float, int, int, int, int],
    *,
    active_convs: int,
    main_calls: int,
    sub_calls: int,
) -> dict[str, Any]:
    total_calls, ok_calls, err_calls, cancel_calls, other_calls, total_dur, tot_inp, tot_cch, tot_out, _ = totals
    return {
        "total_calls": total_calls, "ok_calls": ok_calls, "error_calls": err_calls,
        "cancelled_calls": cancel_calls, "other_calls": other_calls,
        "success_rate": (ok_calls / total_calls) if total_calls > 0 else None,
        "total_dur_s": round(total_dur, 2),
        "avg_dur_s": round(total_dur / total_calls, 2) if total_calls > 0 else None,
        "total_tokens": tot_inp + tot_cch + tot_out, "input": tot_inp, "cache_read": tot_cch,
        "output": tot_out, "active_tools": len(raw_items), "active_convs": active_convs,
        "main_calls": main_calls, "sub_calls": sub_calls, "items": raw_items,
    }


def _fetch_tools_group_rows(
    conn: sqlite3.Connection,
    full_where: str,
    full_bind: list[Any],
    *,
    count_main: bool,
    scope_idx: int | None,
) -> list[tuple[Any, ...]] | None:
    main_col = ", COALESCE(SUM(CASE WHEN conv_idx = ? THEN 1 ELSE 0 END), 0)" if count_main else ""
    sql_bind = [scope_idx, *full_bind] if count_main else full_bind
    try:
        return conn.execute(
            f"SELECT tool_idx, status, COUNT(*), "
            f"COALESCE(SUM(dur_s), 0.0), COALESCE(SUM(input_tokens), 0), "
            f"COALESCE(SUM(cache_read_tokens), 0), COALESCE(SUM(output_tokens), 0){main_col} "
            f"FROM tool_calls WHERE {full_where} GROUP BY tool_idx, status",
            sql_bind,
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if is_missing_table_error(exc):
            return None
        raise


def _query_tools_aggregate(
    conn: sqlite3.Connection,
    where_sql: str,
    bind: list[Any],
    *,
    scope_col: str | None = None,
    scope_idx: int | None = None,
    scope_idxs: list[int] | None = None,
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

    full_where, full_bind, count_main = _build_tools_scope_where(
        where_sql, bind, scope_col=scope_col, scope_idx=scope_idx, scope_idxs=scope_idxs
    )
    if full_where == "1 = 0":
        return _empty_tools_summary()
    rows = _fetch_tools_group_rows(conn, full_where, full_bind, count_main=count_main, scope_idx=scope_idx)
    if not rows:
        return _empty_tools_summary()

    raw_items, totals = _summarize_tool_rows(rows, tool_names)
    total_calls, main_calls_sum = totals[0], totals[9]
    active_convs = 0
    if scope_col is None and scope_idxs is None:
        c_row = conn.execute(f"SELECT COUNT(DISTINCT root_idx) FROM tool_calls WHERE {full_where}", full_bind).fetchone()
        active_convs = int(c_row[0]) if c_row else 0
    main_calls = main_calls_sum if count_main else total_calls
    sub_calls = max(0, total_calls - main_calls) if count_main else 0
    return _format_tools_result(raw_items, totals, active_convs=active_convs, main_calls=main_calls, sub_calls=sub_calls)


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
    scope_idxs: list[int] | None = None,
) -> dict[str, Any]:
    """Query filtered per-conversation (or rollup) tool usage breakdown for `/api/conversations/<id>`."""
    return _query_tools_aggregate(
        conn, where_sql, bind, scope_col=scope_col, scope_idx=c_idx, scope_idxs=scope_idxs, is_empty=is_empty
    )
