"""SQLite error predicates and durable atomic file replacement/fsync helpers."""

from __future__ import annotations

import os
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path

# Windows transient lock codes: 5=ACCESS_DENIED, 32=SHARING_VIOLATION, 33=LOCK_VIOLATION.
_TRANSIENT_WINERRORS = frozenset((5, 32, 33))
_TRANSIENT_SQLITE_TOKENS = ("locked", "busy", "unable to open database file", "disk i/o error")
_IMMUTABLE_FALLBACK_TOKENS = ("readonly", "unable to open", "disk i/o")

_REPLACE_MAX_ATTEMPTS = 8
_REPLACE_BASE_DELAY_SEC = 0.04
_REPLACE_BACKOFF_FACTOR = 1.5
_REPLACE_MAX_DELAY_SEC = 0.5


def _is_transient_win_lock_error(exc: BaseException) -> bool:
    """Return True for transient Windows file sharing/lock conflicts."""
    return isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in _TRANSIENT_WINERRORS


def _is_immutable_fallback_error(exc: BaseException) -> bool:
    """Return True iff an OperationalError warrants read-only immutable / WAL-staging fallback."""
    if not isinstance(exc, sqlite3.OperationalError):
        return False
    msg = str(exc).lower()
    return any(tok in msg for tok in _IMMUTABLE_FALLBACK_TOKENS)


def is_transient_sqlite_error(exc: Exception) -> bool:
    """Return True for transient Windows/SQLite lock, busy, or replace conflicts."""
    if _is_transient_win_lock_error(exc):
        return True
    if isinstance(exc, sqlite3.OperationalError):
        msg = str(exc).lower()
        return any(tok in msg for tok in _TRANSIENT_SQLITE_TOKENS)
    return False


def is_missing_table_error(exc: sqlite3.OperationalError) -> bool:
    """Return True iff SQLite OperationalError indicates an absent legacy table or column."""
    msg = str(exc).lower()
    return "no such table" in msg or "no such column" in msg


def fsync_file(path: Path) -> None:
    """Flush a closed file's data to storage (works on both Windows and POSIX)."""
    # Windows CRT `_commit`/FlushFileBuffers requires write access (O_RDWR); POSIX allows fsync on O_RDONLY.
    flags = os.O_RDWR if os.name == "nt" else os.O_RDONLY
    fd: int | None = None
    try:
        fd = os.open(str(path), flags)
        os.fsync(fd)
    except OSError:
        # Virtual, read-only, or network filesystems may reject O_RDWR/fsync; degrade gracefully.
        pass
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def replace_file_with_retry(
    src: Path,
    dst: Path,
    max_attempts: int = _REPLACE_MAX_ATTEMPTS,
    *,
    sleep_fn: Callable[[float], None] | None = None,
) -> None:
    """Atomically replace dst with src, retrying short Windows file-lock conflicts."""
    attempts = max(1, int(max_attempts))
    _sleep = sleep_fn if sleep_fn is not None else time.sleep
    delay = _REPLACE_BASE_DELAY_SEC
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            if not _is_transient_win_lock_error(exc) or attempt >= attempts - 1:
                raise
            _sleep(delay)
            delay = min(delay * _REPLACE_BACKOFF_FACTOR, _REPLACE_MAX_DELAY_SEC)
