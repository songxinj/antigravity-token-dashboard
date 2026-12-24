"""Compatibility facade delegating to the modular `server_core.pricing` subpackage.

Retained on disk to preserve file-level compatibility; runtime imports resolve through
`server_core/pricing/__init__.py` with identical public symbols.
"""

from __future__ import annotations

from server_core.pricing import (  # noqa: F401
    FX_TIMEOUT_SEC,
    FX_TOTAL_BUDGET_SEC,
    MAX_FX_BODY_BYTES,
    MAX_PRICING_BODY_BYTES,
    MAX_REDIRECTS,
    PRICING_TIMEOUT_SEC,
    PRICING_TOTAL_BUDGET_SEC,
    REQUEST_HEADERS,
    SYNC_TOTAL_BUDGET_SEC,
    _CATALOG_PATH,
    _FALLBACK_FX_SOURCES,
    _FALLBACK_OPENROUTER_URL,
    _FALLBACK_SYNC_FAMILIES,
    _SAFE_HTTPS_OPENER,
    _SafeHttpsRedirectHandler,
    _read_json_url,
    _validate_public_https_url,
    fetch_live_fx_rate,
    fetch_live_model_prices,
    get_catalog_snapshot,
    resolve_openrouter_candidates,
    sync_live_pricing,
)
