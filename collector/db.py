"""Compatibility facade for `dashboard.sqlite` schema v3 builder and RO metadata helpers."""

from __future__ import annotations

from collector.db_aggregate import (
    _build_conversation_tree,
    _sanitize_duration,
    prepare_sqlite_rows,
)
from collector.storage.sqlite_schema import (
    DB_FILENAME,
    DB_SCHEMA_VERSION,
    MIN_VALID_TS,
    _INDEX_DDL,
    _SCHEMA_DDL,
)
from collector.storage.sqlite_store import (
    SQLITE_RO_RETRY_ATTEMPTS,
    SQLITE_RO_RETRY_BASE_DELAY,
    _is_transient_sqlite_or_win_err,
    _update_sha256_compact_json,
    build_dashboard_sqlite,
    compute_data_version,
    connect_dashboard_ro_with_retry,
    is_dashboard_sqlite_fresh,
    read_dashboard_meta_quick,
)

__all__ = [
    "DB_FILENAME",
    "DB_SCHEMA_VERSION",
    "MIN_VALID_TS",
    "SQLITE_RO_RETRY_ATTEMPTS",
    "SQLITE_RO_RETRY_BASE_DELAY",
    "_INDEX_DDL",
    "_SCHEMA_DDL",
    "_build_conversation_tree",
    "_is_transient_sqlite_or_win_err",
    "_sanitize_duration",
    "_update_sha256_compact_json",
    "build_dashboard_sqlite",
    "compute_data_version",
    "connect_dashboard_ro_with_retry",
    "is_dashboard_sqlite_fresh",
    "prepare_sqlite_rows",
    "read_dashboard_meta_quick",
]
