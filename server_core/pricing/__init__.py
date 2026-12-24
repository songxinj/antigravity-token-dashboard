"""Public facade for the modular live FX & OpenRouter pricing sync package."""

from __future__ import annotations

from typing import Any

from server_core.pricing.catalog import (
    CATALOG_PATH as _CATALOG_PATH,
    FALLBACK_FX_SOURCES as _FALLBACK_FX_SOURCES,
    FALLBACK_OPENROUTER_URL as _FALLBACK_OPENROUTER_URL,
    FALLBACK_SYNC_FAMILIES as _FALLBACK_SYNC_FAMILIES,
    get_catalog_snapshot,
    resolve_openrouter_candidates,
)
from server_core.pricing.fetchers import (
    FX_TIMEOUT_SEC,
    FX_TOTAL_BUDGET_SEC,
    MAX_FX_BODY_BYTES,
    MAX_PRICING_BODY_BYTES,
    PRICING_TIMEOUT_SEC,
    PRICING_TOTAL_BUDGET_SEC,
    SYNC_TOTAL_BUDGET_SEC,
    fetch_live_fx_rate,
    fetch_live_model_prices,
    sync_live_pricing,
)
from server_core.pricing.http_client import (
    MAX_REDIRECTS,
    REQUEST_HEADERS,
    SAFE_HTTPS_OPENER as _SAFE_HTTPS_OPENER,
    SafeHttpsRedirectHandler as _SafeHttpsRedirectHandler,
    read_json_url as _read_json_url,
    validate_public_https_url as _validate_public_https_url,
)

__all__ = [
    "DEFAULT_SYNC_FAMILIES",
    "FX_SOURCES",
    "FX_TIMEOUT_SEC",
    "FX_TOTAL_BUDGET_SEC",
    "MAX_FX_BODY_BYTES",
    "MAX_PRICING_BODY_BYTES",
    "MAX_REDIRECTS",
    "OPENROUTER_MODELS_URL",
    "PRICING_TIMEOUT_SEC",
    "PRICING_TOTAL_BUDGET_SEC",
    "REQUEST_HEADERS",
    "SYNC_TOTAL_BUDGET_SEC",
    "_CATALOG_PATH",
    "_FALLBACK_FX_SOURCES",
    "_FALLBACK_OPENROUTER_URL",
    "_FALLBACK_SYNC_FAMILIES",
    "_SAFE_HTTPS_OPENER",
    "_SHARED_CATALOG",
    "_SafeHttpsRedirectHandler",
    "_read_json_url",
    "_validate_public_https_url",
    "fetch_live_fx_rate",
    "fetch_live_model_prices",
    "get_catalog_snapshot",
    "resolve_openrouter_candidates",
    "sync_live_pricing",
]


def __getattr__(name: str) -> Any:
    """Dynamically reflect hot-reloaded `pricing-catalog.js` attributes on module lookup."""
    if name == "_SHARED_CATALOG":
        return get_catalog_snapshot().raw_catalog
    if name == "OPENROUTER_MODELS_URL":
        return get_catalog_snapshot().openrouter_url
    if name == "FX_SOURCES":
        return get_catalog_snapshot().fx_sources
    if name == "DEFAULT_SYNC_FAMILIES":
        return get_catalog_snapshot().default_families
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
