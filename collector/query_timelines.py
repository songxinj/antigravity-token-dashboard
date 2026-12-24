"""Compatibility facade for intraday, daily/weekly token trends, and sparkline builders."""

from __future__ import annotations

from collector.queries.timelines import (
    _build_daily_timeline_keys,
    _build_rolling_24h_timeline,
    _build_sparklines,
    _build_today_timeline,
    _build_token_trend,
    _new_slot,
)
from collector.query_summaries import (
    _build_heatmap_summary,
    _build_models_summary,
    _build_speed_summary,
)

__all__ = [
    "_build_daily_timeline_keys",
    "_build_heatmap_summary",
    "_build_models_summary",
    "_build_rolling_24h_timeline",
    "_build_sparklines",
    "_build_speed_summary",
    "_build_today_timeline",
    "_build_token_trend",
    "_new_slot",
]
