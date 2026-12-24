#!/usr/bin/env python3
"""Entrypoint test suite for collector/db.py, collector/query.py, and SQLite HTTP APIs."""

from __future__ import annotations

import unittest

from tests.suites.db_engine_core import DbEngineCoreTests
from tests.suites.db_engine_time_tools import DbEngineTimeAndToolsTests
from tests.suites.db_engine_tools import DbEngineToolsTests
from tests.suites.db_http_caching import SqliteHttpCachingTests
from tests.suites.db_http_routes import SqliteHttpRoutesTests

__all__ = [
    "DbEngineCoreTests",
    "DbEngineTimeAndToolsTests",
    "DbEngineToolsTests",
    "SqliteHttpCachingTests",
    "SqliteHttpRoutesTests",
]

if __name__ == "__main__":
    unittest.main()
