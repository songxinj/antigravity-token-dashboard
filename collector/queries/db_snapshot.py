"""Shared read-only SQLite transaction snapshot context and local-time SQL expressions."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from collector.core.sqlite_io import (
    close_sqlite_quietly,
    connect_dashboard_ro_with_retry,
    rollback_sqlite_quietly,
)

SQL_LOCAL_DAY_EXPR = "CASE WHEN ls >= 0 THEN ls / 86400 ELSE (ls - 86399) / 86400 END"
SQL_LOCAL_HOUR_EXPR = "(((ls % 86400) + 86400) % 86400) / 3600"


@contextmanager
def open_ro_snapshot(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Open `dashboard.sqlite` RO and hold a single SQLite SHARED snapshot across all SELECTs."""
    conn = connect_dashboard_ro_with_retry(db_path)
    try:
        conn.execute("BEGIN")
        yield conn
    finally:
        rollback_sqlite_quietly(conn)
        close_sqlite_quietly(conn)


__all__ = [
    "SQL_LOCAL_DAY_EXPR",
    "SQL_LOCAL_HOUR_EXPR",
    "open_ro_snapshot",
]
