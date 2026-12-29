"""Compatibility facade for read-only SQLite helpers, fsync, and cross-process file locks."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from pathlib import Path

from collector.core.constants import SQLITE_RETRY_ATTEMPTS, SQLITE_RETRY_DELAY_SEC
from collector.core.locks import interprocess_file_lock
from collector.core.sqlite_io import (
    _has_active_wal,
    close_sqlite_quietly,
    connect_sqlite_ro_with_retry as _impl_connect_sqlite_ro,
    fsync_file,
    is_missing_table_error,
    is_transient_sqlite_error,
    replace_file_with_retry,
    run_sqlite_ro_with_retry,
    sqlite_ro_snapshot,
)


def connect_sqlite_ro_with_retry(
    db_path: Path,
    *,
    max_attempts: int = SQLITE_RETRY_ATTEMPTS,
    base_delay: float = SQLITE_RETRY_DELAY_SEC,
    max_delay: float = 0.5,
    backoff: float = 1.5,
    linear_backoff: bool = False,
    probe_sql: str | None = "SELECT 1 FROM sqlite_master LIMIT 1",
    pragmas: tuple[str, ...] = (),
    allow_immutable: bool = True,
    check_exists: bool = False,
    timeout: float = 2.0,
    connect_fn: Callable[..., sqlite3.Connection] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> sqlite3.Connection:
    """Open a SQLite database strictly read-only (`?mode=ro`) honoring module-level patches."""
    return _impl_connect_sqlite_ro(
        db_path,
        max_attempts=max_attempts,
        base_delay=base_delay,
        max_delay=max_delay,
        backoff=backoff,
        linear_backoff=linear_backoff,
        probe_sql=probe_sql,
        pragmas=pragmas,
        allow_immutable=allow_immutable,
        check_exists=check_exists,
        timeout=timeout,
        connect_fn=connect_fn or sqlite3.connect,
        sleep_fn=sleep_fn or time.sleep,
    )


__all__ = [
    "_has_active_wal",
    "close_sqlite_quietly",
    "connect_sqlite_ro_with_retry",
    "fsync_file",
    "interprocess_file_lock",
    "is_missing_table_error",
    "is_transient_sqlite_error",
    "replace_file_with_retry",
    "run_sqlite_ro_with_retry",
    "sqlite_ro_snapshot",
]
