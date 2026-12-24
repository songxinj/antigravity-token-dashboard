#!/usr/bin/env python3
"""Entrypoint test suite for open-source portability & cross-platform compatibility."""

from __future__ import annotations

import unittest

from tests.suites.open_source_edge_cases import (
    LauncherSecondRunEmptyStateTests,
    OpenSourceEdgeCaseTests,
)
from tests.suites.open_source_portability import (
    OpenSourcePortabilityTests,
    SyncMissingRootHttpTests,
)

__all__ = [
    "LauncherSecondRunEmptyStateTests",
    "OpenSourceEdgeCaseTests",
    "OpenSourcePortabilityTests",
    "SyncMissingRootHttpTests",
]

if __name__ == "__main__":
    unittest.main()
