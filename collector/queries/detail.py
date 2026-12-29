"""Lazy single-conversation detail drawer SQLite query & subagent rollup orchestrator."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from collector.core.constants import NO_WORKSPACE_LABEL
from collector.queries.db_snapshot import open_ro_snapshot
from collector.queries.detail_agg import (
    _CONV_DETAIL_COLS,
    _CONV_DETAIL_SQL,
    _DC,
    _DESC_DETAIL_SQL,
    _aggregate_detail_records,
    _build_context_block,
    _build_detail_subagents,
    _ctx_pct,
    _max_ctx_pct,
    _resolve_max_ctx_pct,
    _summarize_ttft_list,
)
from collector.queries.filters import QueryParams, _build_record_where, _meta_int_opt, _read_meta_dict
from collector.queries.pop_bounds import _resolve_time_bounds
from collector.queries.time_math import _get_zoneinfo
from collector.queries.tools import query_detail_tools


def _has_max_ctx_pct_col(
    conn: sqlite3.Connection,
    meta: dict[str, str] | None = None,
) -> bool:
    """Return True when DB uses schema >= 4 (skipping PRAGMA table_info) or has `max_ctx_pct`."""
    if meta is not None:
        try:
            if int(meta.get("schema_version") or 0) >= 4:
                return True
        except (TypeError, ValueError):
            pass
    cols = {r[1] for r in conn.execute("PRAGMA table_info(conversations)").fetchall()}
    return "max_ctx_pct" in cols


def _row_to_dict(cols: tuple[str, ...], row: tuple[Any, ...], *, has_pct: bool) -> dict[str, Any]:
    out = {col: row[i] for i, col in enumerate(cols)}
    out["max_ctx_pct"] = float(row[len(cols)]) if (has_pct and len(row) > len(cols) and row[len(cols)] is not None) else None
    return out


def _fetch_descendant_rows(
    conn: sqlite3.Connection,
    c_idx: int,
    *,
    is_root: bool,
    pct_sel: str,
) -> list[tuple[Any, ...]]:
    if is_root:
        return conn.execute(
            f"SELECT {_DESC_DETAIL_SQL}{pct_sel} FROM conversations "
            f"WHERE root_idx = ? AND idx != ? ORDER BY idx ASC",
            (c_idx, c_idx),
        ).fetchall()
    # Multi-level subagent subtree rollup: UNION deduplicates visited nodes to terminate on cycles.
    return conn.execute(
        f"WITH RECURSIVE sub(idx) AS ("
        f"  SELECT idx FROM conversations WHERE parent_idx = ? "
        f"  UNION "
        f"  SELECT c.idx FROM conversations c JOIN sub s ON c.parent_idx = s.idx"
        f") "
        f"SELECT {_DESC_DETAIL_SQL}{pct_sel} FROM conversations "
        f"WHERE idx IN (SELECT idx FROM sub) AND idx != ? ORDER BY idx ASC",
        (c_idx, c_idx),
    ).fetchall()


def _fetch_conv_and_descendants(
    conn: sqlite3.Connection,
    conv_id: str,
    rollup_opt: bool | None,
    meta: dict[str, str] | None = None,
) -> tuple[dict[str, Any] | None, bool, bool, bool, str, str, str, list[tuple[Any, ...]]]:
    has_pct_col = _has_max_ctx_pct_col(conn, meta)
    pct_sel = ", max_ctx_pct" if has_pct_col else ""
    raw_row = conn.execute(
        f"SELECT {_CONV_DETAIL_SQL}{pct_sel} FROM conversations WHERE id = ?", (conv_id,)
    ).fetchone()
    if raw_row is None:
        return None, False, False, False, "", "", "", []

    cv = _row_to_dict(_CONV_DETAIL_COLS, raw_row, has_pct=has_pct_col)
    c_idx, c_root_idx, c_desc_count = int(cv["idx"]), int(cv["root_idx"]), int(cv["descendant_count"])
    c_title = (cv["title"] or "") or "(未命名会话)"
    c_ws_path = cv["workspace_path"] or ""
    is_root = c_root_idx == c_idx
    can_rollup = is_root or c_desc_count > 0
    effective_rollup = bool((rollup_opt if rollup_opt is not None else is_root) and can_rollup)
    has_subs = effective_rollup and c_desc_count > 0

    parent_title = ""
    if int(cv["parent_idx"]) >= 0:
        prow = conn.execute("SELECT title FROM conversations WHERE idx = ?", (cv["parent_idx"],)).fetchone()
        if prow is not None:
            parent_title = (prow[0] or "") or "(未命名会话)"

    root_title = c_title
    if not is_root:
        rrow = conn.execute("SELECT title, workspace_path FROM conversations WHERE idx = ?", (c_root_idx,)).fetchone()
        if rrow is not None:
            root_title = (rrow[0] or "") or "(未命名会话)"
            if not c_ws_path and rrow[1]:
                c_ws_path = rrow[1]

    desc_rows = _fetch_descendant_rows(conn, c_idx, is_root=is_root, pct_sel=pct_sel) if has_subs else []
    return cv, is_root, effective_rollup, has_subs, parent_title, root_title, c_ws_path, desc_rows


def _fetch_detail_records(
    conn: sqlite3.Connection,
    c_idx: int,
    *,
    is_root: bool,
    effective_rollup: bool,
    desc_rows: list[tuple[Any, ...]],
    where_sql: str,
    bind: list[Any],
    is_empty: bool,
    has_ttft: bool = False,
) -> tuple[list[tuple[Any, ...]], str, list[int] | None]:
    scope_col = "root_idx" if (effective_rollup and is_root) else "conv_idx"
    subtree_idxs = [c_idx, *(int(dr[_DC["idx"]]) for dr in desc_rows)] if (effective_rollup and not is_root) else None
    if is_empty:
        return [], scope_col, subtree_idxs
    ttft_sel = ", ttft_s" if has_ttft else ""
    if subtree_idxs is not None:
        ph = ",".join("?" for _ in subtree_idxs)
        rows = conn.execute(
            f"SELECT seq, ts, conv_idx, model_idx, input_tokens, cache_read_tokens, "
            f"output_tokens, dur_s, kind{ttft_sel} FROM records WHERE conv_idx IN ({ph}) AND ({where_sql}) "
            f"ORDER BY ts ASC, seq ASC",
            [*subtree_idxs, *bind],
        ).fetchall()
        return rows, scope_col, subtree_idxs
    rows = conn.execute(
        f"SELECT seq, ts, conv_idx, model_idx, input_tokens, cache_read_tokens, "
        f"output_tokens, dur_s, kind{ttft_sel} FROM records WHERE {scope_col} = ? AND ({where_sql}) "
        f"ORDER BY ts ASC, seq ASC",
        [c_idx, *bind],
    ).fetchall()
    return rows, scope_col, None


def _format_conv_meta_block(
    cv: dict[str, Any], conv_id: str, c_ws_path: str, parent_title: str, root_title: str,
) -> dict[str, Any]:
    return {
        "conv_idx": int(cv["idx"]), "id": conv_id, "title": (cv["title"] or "") or "(未命名会话)",
        "workspace": cv["workspace"] or NO_WORKSPACE_LABEL, "workspace_path": c_ws_path,
        "parent": cv["parent"] or "", "parent_title": parent_title, "agent": cv["agent"] or "",
        "user_msgs": cv["user_msgs"], "first_ts": cv["first_ts"], "last_ts": cv["last_ts"],
        "is_subagent": bool(cv["is_subagent"]), "is_orphan": bool(cv["orphan"]),
        "root_idx": cv["root_idx"], "root_id": cv["root_id"] or conv_id, "root_title": root_title,
        "depth": cv["depth"], "descendant_count": cv["descendant_count"],
    }


def _format_detail_models(
    per_model: dict[int, list[Any]],
    model_names: dict[int, str],
) -> list[dict[str, Any]]:
    return sorted(
        [
            {
                "model_idx": m, "name": model_names.get(m, "unknown"),
                "requests": v[0], "input": v[1], "cache_read": v[2], "output": v[3], "total": v[4],
                **_summarize_ttft_list(v[5]),
            }
            for m, v in per_model.items()
        ],
        key=lambda x: (-x["total"], -x["requests"], x["model_idx"]),
    )


def query_conversation_detail(
    db_path: Path,
    conv_id: str,
    params: QueryParams,
) -> dict[str, Any] | None:
    """Lazy-load a single conversation detail drawer (returns None when conv_id not found)."""
    if not conv_id:
        return None
    with open_ro_snapshot(db_path) as conn:
        meta = _read_meta_dict(conn)
        data_version = meta.get("data_version", "")
        has_ttft = (_meta_int_opt(meta, "schema_version") or 0) >= 4
        cv, is_root, effective_rollup, has_subs, parent_title, root_title, c_ws_path, desc_rows = (
            _fetch_conv_and_descendants(conn, conv_id, params.rollup, meta=meta)
        )
        if cv is None:
            return None
        c_idx = int(cv["idx"])
        model_names = {r[0]: r[1] for r in conn.execute("SELECT idx, name FROM models").fetchall()}
        bounds = _resolve_time_bounds(params)
        where_sql, bind, is_empty = _build_record_where(
            start_ts=bounds.start_ts, end_ts=bounds.end_ts, models=params.models,
            workspaces=params.workspaces, exclude_workspaces=params.exclude_workspaces,
        )
        rec_rows, scope_col, subtree_idxs = _fetch_detail_records(
            conn, c_idx, is_root=is_root, effective_rollup=effective_rollup,
            desc_rows=desc_rows, where_sql=where_sql, bind=bind, is_empty=is_empty,
            has_ttft=has_ttft,
        )
        stats, per_model, per_sub, timeline = _aggregate_detail_records(
            rec_rows, c_idx, effective_rollup, has_subs, params.tz_offset, _get_zoneinfo(params.tz)
        )
        stats["user_msgs"] = cv["total_user_msgs"] if effective_rollup else cv["user_msgs"]
        return {
            "ok": True, "data_version": data_version, "rollup": effective_rollup,
            "conv": _format_conv_meta_block(cv, conv_id, c_ws_path, parent_title, root_title),
            "stats": stats, "context": _build_context_block(cv, desc_rows, has_subs),
            "models": _format_detail_models(per_model, model_names),
            "tools": query_detail_tools(conn, scope_col, c_idx, where_sql, bind, is_empty=is_empty, scope_idxs=subtree_idxs),
            "subagents": _build_detail_subagents(desc_rows, per_sub, model_names, stats["total"]) if has_subs else [],
            "timeline": timeline,
        }


__all__ = [
    "_aggregate_detail_records",
    "_build_detail_subagents",
    "_ctx_pct",
    "_max_ctx_pct",
    "_resolve_max_ctx_pct",
    "query_conversation_detail",
]
