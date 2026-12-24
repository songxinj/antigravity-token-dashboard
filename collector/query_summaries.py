"""Compatibility facade for overview models, heatmap insights, and speed percentile summaries."""

from __future__ import annotations

from collector.queries.summaries import (
    _SPEED_BIN_EDGES,
    _build_heatmap_summary,
    _build_models_summary,
    _build_speed_summary,
    _compute_speed_histogram,
)

__all__ = [
    "_SPEED_BIN_EDGES",
    "_build_heatmap_summary",
    "_build_models_summary",
    "_build_speed_summary",
    "_compute_speed_histogram",
]
