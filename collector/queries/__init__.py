"""Read-only SQLite3 query engine subpackage (`/api/meta`, `/api/overview`, `/api/conversations`, CSV)."""

from __future__ import annotations

from collector.queries.conversations import query_conversations
from collector.queries.csv_export import csv_escape_cell, export_conversations_csv
from collector.queries.detail import query_conversation_detail
from collector.queries.filters import (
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
)
from collector.queries.meta import query_meta
from collector.queries.overview import query_overview
from collector.queries.params import normalize_http_query_params, parse_query_params

__all__ = [
    "API_VERSION",
    "DEFAULT_PAGE_SIZE",
    "HEAT_PERIODS",
    "HOUR_AXIS_LABELS",
    "SORT_KEY_MAP",
    "VALID_HEATMAP_SCOPES",
    "VALID_PRESETS",
    "WEEKDAY_LABELS",
    "QueryParamError",
    "QueryParams",
    "csv_escape_cell",
    "export_conversations_csv",
    "normalize_http_query_params",
    "parse_query_params",
    "query_conversation_detail",
    "query_conversations",
    "query_meta",
    "query_overview",
]
