"""Read-only SQLite connection helpers, single-layer retry runner, and dashboard meta probes."""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
import urllib.parse
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath
from typing import TypeVar

from collector.core.constants import (
    DB_SCHEMA_VERSION,
    SQLITE_RETRY_ATTEMPTS,
    SQLITE_RETRY_DELAY_SEC,
    SQLITE_RO_RETRY_ATTEMPTS,
    SQLITE_RO_RETRY_BASE_DELAY,
    SQLITE_SOURCE_TIMEOUT_SEC,
)
from collector.core.sqlite_file_ops import (
    _IMMUTABLE_FALLBACK_TOKENS,
    _REPLACE_BACKOFF_FACTOR,
    _REPLACE_BASE_DELAY_SEC,
    _REPLACE_MAX_ATTEMPTS,
    _REPLACE_MAX_DELAY_SEC,
    _TRANSIENT_SQLITE_TOKENS,
    _TRANSIENT_WINERRORS,
    _is_immutable_fallback_error,
    _is_transient_win_lock_error,
    fsync_file,
    is_missing_table_error,
    is_transient_sqlite_error,
    replace_file_with_retry,
)
from collector.core.sqlite_wal_stage import (
    _MAX_TEMP_WAL_STAGE_BYTES,
    _TempWalRoConnection,
    _copy_consistent_wal_pair,
    _has_active_wal,
    _try_stage_wal_ro_copy as _impl_stage_wal_ro_copy,
    close_sqlite_quietly,
)

T = TypeVar("T")
_DEFAULT_PROBE_SQL = "SELECT 1 FROM sqlite_master LIMIT 1"
_RO_MAX_DELAY_SEC = 0.5
_RO_BACKOFF_FACTOR = 1.5
_DASHBOARD_RO_MAX_DELAY_SEC = 0.4
_DASHBOARD_RO_BACKOFF_FACTOR = 1.6


def rollback_sqlite_quietly(conn: sqlite3.Connection | None) -> None:
    """Attempt ROLLBACK on an open connection without masking caller errors."""
    if conn is None:
        return
    try:
        conn.execute("ROLLBACK")
    except sqlite3.Error:
        pass


@contextmanager
def sqlite_ro_snapshot(conn: sqlite3.Connection) -> Iterator[sqlite3.Cursor]:
    """Pin multiple read-only SELECT statements to one consistent MVCC WAL snapshot."""
    began = False
    try:
        conn.execute("BEGIN")
        began = True
    except sqlite3.OperationalError as exc:
        if "within a transaction" not in str(exc).lower():
            raise
    try:
        yield conn.cursor()
    finally:
        if began:
            rollback_sqlite_quietly(conn)


def _open_and_probe(
    uri: str, *, timeout: float, pragmas: tuple[str, ...], probe_sql: str | None,
    connect_fn: Callable[..., sqlite3.Connection],
) -> sqlite3.Connection:
    conn = connect_fn(uri, uri=True, timeout=timeout)
    try:
        for pragma in pragmas:
            conn.execute(pragma)
        if probe_sql:
            conn.execute(probe_sql).fetchone()
        return conn
    except BaseException:
        close_sqlite_quietly(conn)
        raise


def _sqlite_file_uri(resolved: Path | PureWindowsPath) -> str:
    """Build a SQLite-compatible `file:` URI supporting POSIX, Windows drives, `\\\\?\\`, and UNC shares."""
    raw = str(resolved)
    if os.name == "nt":
        if raw[:8].upper() == "\\\\?\\UNC\\":
            raw = "\\\\" + raw[8:]
        elif raw.startswith("\\\\?\\"):
            raw = raw[4:]
        if raw.startswith("\\\\"):
            unc_posix = raw.lstrip("\\").replace("\\", "/")
            return "file:////" + urllib.parse.quote(unc_posix, safe="/:")
        return PureWindowsPath(raw).as_uri()
    return resolved.as_uri()


def _try_stage_wal_ro_copy(
    resolved: Path, *, timeout: float, pragmas: tuple[str, ...], probe_sql: str | None,
    connect_fn: Callable[..., sqlite3.Connection] | None = None,
) -> sqlite3.Connection | None:
    """Stage `.db` + `.db-wal` via sqlite_wal_stage while honoring module-level patches on sqlite_io."""
    return _impl_stage_wal_ro_copy(
        resolved, timeout=timeout, pragmas=pragmas, probe_sql=probe_sql,
        connect_fn=connect_fn if connect_fn is not None else sqlite3.connect,
        uri_fn=_sqlite_file_uri, copyfile_fn=shutil.copyfile,
    )


def _try_immutable_fallback(
    resolved: Path, exc: Exception, *, allow_immutable: bool, timeout: float,
    pragmas: tuple[str, ...], probe_sql: str | None, connect_fn: Callable[..., sqlite3.Connection],
) -> sqlite3.Connection | None:
    if not allow_immutable or not _is_immutable_fallback_error(exc):
        return None
    if _has_active_wal(resolved):
        return _try_stage_wal_ro_copy(
            resolved, timeout=timeout, pragmas=pragmas, probe_sql=probe_sql, connect_fn=connect_fn
        )
    try:
        return _open_and_probe(
            f"{_sqlite_file_uri(resolved)}?mode=ro&immutable=1",
            timeout=timeout, pragmas=pragmas, probe_sql=probe_sql, connect_fn=connect_fn,
        )
    except (sqlite3.Error, OSError):
        return None


def connect_sqlite_ro_with_retry(
    db_path: Path, *, max_attempts: int = SQLITE_RETRY_ATTEMPTS,
    base_delay: float = SQLITE_RETRY_DELAY_SEC, max_delay: float = _RO_MAX_DELAY_SEC,
    backoff: float = _RO_BACKOFF_FACTOR, linear_backoff: bool = False,
    probe_sql: str | None = _DEFAULT_PROBE_SQL, pragmas: tuple[str, ...] = (),
    allow_immutable: bool = True, check_exists: bool = False, timeout: float = 2.0,
    connect_fn: Callable[..., sqlite3.Connection] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> sqlite3.Connection:
    """Open a SQLite database strictly read-only (`?mode=ro`) with retry and immutable fallback."""
    resolved = db_path.resolve()
    if check_exists and not resolved.exists():
        raise FileNotFoundError(str(resolved))

    ro_uri = f"{_sqlite_file_uri(resolved)}?mode=ro"
    _connect = connect_fn if connect_fn is not None else sqlite3.connect
    _sleep = sleep_fn if sleep_fn is not None else time.sleep
    delay, last_exc, attempts = base_delay, None, max(1, int(max_attempts))

    for attempt in range(attempts):
        if check_exists and not resolved.exists():
            raise FileNotFoundError(str(resolved))
        try:
            return _open_and_probe(
                ro_uri, timeout=timeout, pragmas=pragmas, probe_sql=probe_sql, connect_fn=_connect
            )
        except (sqlite3.OperationalError, PermissionError, OSError) as exc:
            last_exc = exc
            if is_transient_sqlite_error(exc) and attempt < attempts - 1:
                _sleep(base_delay * (attempt + 1) if linear_backoff else delay)
                delay = delay if linear_backoff else min(delay * backoff, max_delay)
                continue
            imm = _try_immutable_fallback(
                resolved, exc, allow_immutable=allow_immutable, timeout=timeout,
                pragmas=pragmas, probe_sql=probe_sql, connect_fn=_connect,
            )
            if imm is not None:
                return imm
            break

    if last_exc is not None:
        raise last_exc
    raise FileNotFoundError(str(resolved))


def _run_ro_attempt(
    db_path: Path, work_fn: Callable[[sqlite3.Connection], T], *,
    open_fn: Callable[..., sqlite3.Connection], base_delay: float, timeout: float, allow_immutable: bool,
) -> T:
    conn: sqlite3.Connection | None = None
    try:
        conn = open_fn(
            db_path, max_attempts=1, base_delay=base_delay, linear_backoff=True,
            probe_sql=_DEFAULT_PROBE_SQL, allow_immutable=allow_immutable, timeout=timeout,
        )
        return work_fn(conn)
    finally:
        close_sqlite_quietly(conn)


def _run_immutable_retry_once(
    db_path: Path, work_fn: Callable[[sqlite3.Connection], T], *,
    open_fn: Callable[..., sqlite3.Connection], base_delay: float, timeout: float,
) -> tuple[bool, T | None, Exception | None]:
    try:
        res = _run_ro_attempt(
            db_path, work_fn, open_fn=open_fn, base_delay=base_delay, timeout=timeout, allow_immutable=True
        )
        return True, res, None
    except Exception as exc:
        return False, None, exc


def run_sqlite_ro_with_retry(
    db_path: Path, work_fn: Callable[[sqlite3.Connection], T], *,
    open_fn: Callable[..., sqlite3.Connection] = connect_sqlite_ro_with_retry,
    max_attempts: int = SQLITE_RETRY_ATTEMPTS, base_delay: float = SQLITE_RETRY_DELAY_SEC,
    timeout: float = SQLITE_SOURCE_TIMEOUT_SEC, sleep_fn: Callable[[float], None] | None = None,
) -> tuple[bool, T | None, Exception | None]:
    """Execute `work_fn(conn)` with a SINGLE-layer retry budget (never multiplying 3x3 retries)."""
    last_exc: Exception | None = None
    attempts = max(1, int(max_attempts))
    _sleep = sleep_fn if sleep_fn is not None else time.sleep

    for attempt in range(attempts):
        # Keep allow_immutable=False until the final retry so transient locks back off cleanly first.
        allow_imm = attempt == attempts - 1
        try:
            res = _run_ro_attempt(
                db_path, work_fn, open_fn=open_fn, base_delay=base_delay, timeout=timeout, allow_immutable=allow_imm
            )
            return True, res, None
        except (sqlite3.OperationalError, PermissionError, OSError) as exc:
            last_exc = exc
            if is_transient_sqlite_error(exc) and attempt < attempts - 1:
                _sleep(base_delay * (attempt + 1))
                continue
            if not allow_imm and _is_immutable_fallback_error(exc):
                # Non-transient read-only mount errors (e.g. "readonly database") fall back immediately without sleeping.
                return _run_immutable_retry_once(
                    db_path, work_fn, open_fn=open_fn, base_delay=base_delay, timeout=timeout
                )
            break
        except Exception as exc:
            last_exc = exc
            break

    return False, None, last_exc


def connect_dashboard_ro_with_retry(
    db_path: Path, *, max_attempts: int = SQLITE_RO_RETRY_ATTEMPTS
) -> sqlite3.Connection:
    """Open `dashboard.sqlite` strictly read-only (`?mode=ro`) via shared retry helper."""
    return connect_sqlite_ro_with_retry(
        db_path, max_attempts=max_attempts, base_delay=SQLITE_RO_RETRY_BASE_DELAY,
        max_delay=_DASHBOARD_RO_MAX_DELAY_SEC, backoff=_DASHBOARD_RO_BACKOFF_FACTOR,
        linear_backoff=False, probe_sql=None,
        pragmas=("PRAGMA query_only = ON", "PRAGMA temp_store = MEMORY"),
        allow_immutable=True, check_exists=True,
    )


def read_dashboard_meta_quick(db_path: Path) -> dict[str, str] | None:
    """Read key-value rows from `meta` in read-only mode, returning None if missing/invalid."""
    conn: sqlite3.Connection | None = None
    try:
        conn = connect_dashboard_ro_with_retry(db_path)
        rows = conn.execute("SELECT key, value FROM meta").fetchall()
        return {str(k): str(v) for k, v in rows}
    except (sqlite3.Error, OSError, ValueError):
        # Missing, corrupt, or non-schema DBs intentionally return None so callers fall back to rebuild.
        return None
    finally:
        close_sqlite_quietly(conn)


def is_dashboard_sqlite_fresh(
    db_path: Path, expected_data_version: str | None = None
) -> bool:
    """Return True iff `dashboard.sqlite` exists with current schema_version (and optional data_version)."""
    meta = read_dashboard_meta_quick(db_path)
    if not meta or meta.get("schema_version") != str(DB_SCHEMA_VERSION):
        return False
    ver = meta.get("data_version") or ""
    if not ver:
        return False
    return expected_data_version is None or ver == expected_data_version


__all__ = [
    "_IMMUTABLE_FALLBACK_TOKENS",
    "_MAX_TEMP_WAL_STAGE_BYTES",
    "_REPLACE_BACKOFF_FACTOR",
    "_REPLACE_BASE_DELAY_SEC",
    "_REPLACE_MAX_ATTEMPTS",
    "_REPLACE_MAX_DELAY_SEC",
    "_TRANSIENT_SQLITE_TOKENS",
    "_TRANSIENT_WINERRORS",
    "_TempWalRoConnection",
    "_copy_consistent_wal_pair",
    "_has_active_wal",
    "_is_immutable_fallback_error",
    "_is_transient_win_lock_error",
    "_open_and_probe",
    "_sqlite_file_uri",
    "_try_immutable_fallback",
    "_try_stage_wal_ro_copy",
    "close_sqlite_quietly",
    "connect_dashboard_ro_with_retry",
    "connect_sqlite_ro_with_retry",
    "fsync_file",
    "is_dashboard_sqlite_fresh",
    "is_missing_table_error",
    "is_transient_sqlite_error",
    "read_dashboard_meta_quick",
    "replace_file_with_retry",
    "rollback_sqlite_quietly",
    "run_sqlite_ro_with_retry",
    "sqlite_ro_snapshot",
]
