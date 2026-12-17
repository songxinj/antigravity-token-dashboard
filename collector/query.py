"""Public facade for the read-only SQLite3 query engine.

Delegates focused responsibilities across:
  - `collector.query_time`:          DST-safe IANA ZoneInfo math, SQL offset builder & PoP bounds
  - `collector.query_common`:        param validation, HTTP cache-key normalization & SQL WHERE
  - `collector.query_timelines`:     intraday / daily / weekly timelines, sparklines & trend
  - `collector.query_summaries`:     models summary, heatmap insights & speed percentiles
  - `collector.query_overview`:      `/api/meta` and `/api/overview` packed-key SQL pushdown
  - `collector.query_detail`:        `/api/conversations/<id>` lazy drawer & subagent parity
  - `collector.query_conversations`: `/api/conversations` single-pass pagination & CSV export
"""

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
from collector.query_overview import (
    query_meta,
    query_overview,
)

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
