"""Compatibility facade for `/api/conversations` pagination and UTF-8 BOM CSV export."""

from __future__ import annotations

from collector.queries.conversations import (
    _build_conversations_cte,
    _escape_like_pattern,
    _fetch_main_models_for_roots,
    _has_pre_lowercased_cols,
    _order_by_clause,
    _row_to_conv_item,
    query_conversations,
)
from collector.queries.csv_export import (
    _fmt_speed_num,
    csv_escape_cell,
    export_conversations_csv,
)
from collector.query_detail import query_conversation_detail

__all__ = [
    "_build_conversations_cte",
    "_escape_like_pattern",
    "_fetch_main_models_for_roots",
    "_fmt_speed_num",
    "_has_pre_lowercased_cols",
    "_order_by_clause",
    "_row_to_conv_item",
    "csv_escape_cell",
    "export_conversations_csv",
    "query_conversation_detail",
    "query_conversations",
]
