#!/usr/bin/env python3
"""Entrypoint test suite for server.py & server_core/** (re-exports modular suites)."""

from __future__ import annotations

import unittest

from tests.suites.server_bundle_html import BundleAndHtmlTests
from tests.suites.server_hot_reload import ServerHotReloadTests
from tests.suites.server_http_security import ServerHttpSecurityTests
from tests.suites.server_http_transport import ServerHttpTransportTests
from tests.suites.server_pricing_bundle import PricingAndSettingsTests
from tests.suites.server_pricing_http_safety import PricingHttpClientSafetyTests
from tests.suites.server_quota import QuotaHttpEndpointTests, QuotaServiceUnitTests
from tests.suites.server_reload_assets import ServerReloadAndAssetsTests
from tests.suites.server_win_terminal import WinTerminalBootstrapTests

__all__ = [
    "BundleAndHtmlTests",
    "PricingAndSettingsTests",
    "PricingHttpClientSafetyTests",
    "QuotaHttpEndpointTests",
    "QuotaServiceUnitTests",
    "ServerHotReloadTests",
    "ServerHttpSecurityTests",
    "ServerHttpTransportTests",
    "ServerReloadAndAssetsTests",
    "WinTerminalBootstrapTests",
]

if __name__ == "__main__":
    unittest.main()
