"""Global dataset metadata (`/api/meta`) with snapshot isolation and overview SQL re-exports."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from collector.core.constants import NO_WORKSPACE_LABEL
from collector.core.sqlite_io import is_missing_table_error
from collector.queries.db_snapshot import open_ro_snapshot
from collector.queries.filters import (
    API_VERSION,
    _meta_int_opt,
    _read_meta_dict,
)
from collector.queries.overview_sql import (  # noqa: F401
    _fetch_grouped_overview_cells,
    _query_prev_kpi,
)
from collector.queries.tools import query_tools_meta


def _query_workspaces_meta_fallback(conn: sqlite3.Connection) -> list[dict[str, Any]]:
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


def _query_workspaces_meta(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Read pre-aggregated `workspaces` table with missing-table fallback for v1 fixtures."""
    try:
        rows = conn.execute(
            "SELECT name, workspace_path, total_tokens, conv_count, rec_count "
            "FROM workspaces ORDER BY total_tokens DESC, name_lower ASC"
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if is_missing_table_error(exc):
            return _query_workspaces_meta_fallback(conn)
        raise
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


def query_meta(db_path: Path) -> dict[str, Any]:
    """Return global dataset metadata, models list, and workspaces list from `dashboard.sqlite`."""
    with open_ro_snapshot(db_path) as conn:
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


__all__ = [
    "_fetch_grouped_overview_cells",
    "_query_prev_kpi",
    "_query_workspaces_meta",
    "query_meta",
]
