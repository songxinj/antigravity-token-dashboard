"""Compatibility facade for `/api/meta`, previous-period PoP KPI, and grouped overview cells."""

from __future__ import annotations

from collector.queries.meta import (
    _fetch_grouped_overview_cells,
    _query_prev_kpi,
    _query_workspaces_meta,
    query_meta,
)

__all__ = [
    "_fetch_grouped_overview_cells",
    "_query_prev_kpi",
    "_query_workspaces_meta",
    "query_meta",
]
