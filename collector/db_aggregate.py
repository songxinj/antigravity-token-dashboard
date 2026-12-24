"""Compatibility facade for conversation tree, context stats, and SQLite row preparation."""

from __future__ import annotations

from collector.storage.context_stats import (
    _MAX_SQLITE_INT64,
    _ConvContextState,
    _RecordAggState,
    _aggregate_records,
    _compute_conv_context_stats,
    _safe_sqlite_int,
    _sanitize_duration,
)
from collector.storage.sqlite_rows import (
    DbPreparedData,
    _aggregate_tool_calls,
    _build_conversation_rows,
    _resolve_last_sync_ms_str,
    prepare_sqlite_rows,
)
from collector.storage.tree import _build_conversation_tree, _resolve_root_workspaces

__all__ = [
    "DbPreparedData",
    "_ConvContextState",
    "_MAX_SQLITE_INT64",
    "_RecordAggState",
    "_aggregate_records",
    "_aggregate_tool_calls",
    "_build_conversation_rows",
    "_build_conversation_tree",
    "_compute_conv_context_stats",
    "_resolve_last_sync_ms_str",
    "_resolve_root_workspaces",
    "_safe_sqlite_int",
    "_sanitize_duration",
    "prepare_sqlite_rows",
]
