"""Compatibility facade for `/api/conversations/<id>` lazy detail drawer queries."""

from __future__ import annotations

from collector.queries.detail import (
    _aggregate_detail_records,
    _build_detail_subagents,
    _ctx_pct,
    _max_ctx_pct,
    _resolve_max_ctx_pct,
    query_conversation_detail,
)

__all__ = [
    "_aggregate_detail_records",
    "_build_detail_subagents",
    "_ctx_pct",
    "_max_ctx_pct",
    "_resolve_max_ctx_pct",
    "query_conversation_detail",
]
