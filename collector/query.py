"""Public facade for the read-only SQLite3 query engine (`collector.queries` + compatibility wrappers)."""

from __future__ import annotations

from collector.query_common import (
    API_VERSION,
    DEFAULT_PAGE_SIZE,
    HEAT_PERIODS,
    HOUR_AXIS_LABELS,
    SORT_KEY_MAP,
    VALID_HEATMAP_SCOPES,
    VALID_PRESETS,
    WEEKDAY_LABELS,
    QueryParamError,
    QueryParams,
    normalize_http_query_params,
    parse_query_params,
)
from collector.query_conversations import (
    csv_escape_cell,
    export_conversations_csv,
    query_conversations,
)
from collector.query_detail import query_conversation_detail
from collector.query_overview import query_meta, query_overview

__all__ = [
    "API_VERSION",
    "DEFAULT_PAGE_SIZE",
    "HEAT_PERIODS",
    "HOUR_AXIS_LABELS",
    "QueryParamError",
    "QueryParams",
    "SORT_KEY_MAP",
    "VALID_HEATMAP_SCOPES",
    "VALID_PRESETS",
    "WEEKDAY_LABELS",
    "csv_escape_cell",
    "export_conversations_csv",
    "normalize_http_query_params",
    "parse_query_params",
    "query_conversation_detail",
    "query_conversations",
    "query_meta",
    "query_overview",
]
