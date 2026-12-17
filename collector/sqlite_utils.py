"""Shared read-only SQLite connection retries, fsync, and cross-process file locking."""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from collector.models import SQLITE_RETRY_ATTEMPTS, SQLITE_RETRY_DELAY_SEC

if os.name == "nt":
    import msvcrt
else:
    import fcntl

_PROCESS_LOCKS_GUARD = threading.Lock()
_PROCESS_LOCKS: dict[str, threading.Lock] = {}


def close_sqlite_quietly(conn: sqlite3.Connection | None) -> None:
    """Close a SQLite connection without propagating secondary close errors."""
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass


def is_transient_sqlite_error(exc: Exception) -> bool:
    """Return True for transient Windows/SQLite lock, busy, or replace conflicts."""
    if isinstance(exc, PermissionError):
        return True
    winerr = getattr(exc, "winerror", None)
    if winerr in (5, 32, 33):
        return True
    if isinstance(exc, sqlite3.OperationalError):
        msg = str(exc).lower()
        return (
            "locked" in msg
            or "busy" in msg
            or "unable to open database file" in msg
            or "disk i/o error" in msg
        )
    return False


def _has_active_wal(db_path: Path) -> bool:
    """Check via live os.stat() whether a non-empty -wal sidecar exists."""
    try:
        st = os.stat(f"{db_path}-wal")
        return int(st.st_size) > 0
    except OSError:
        return False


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
    """Open a SQLite database strictly read-only (`?mode=ro`) with retry and immutable fallback."""
    resolved = db_path.resolve()
    if check_exists and not resolved.exists():
        raise FileNotFoundError(str(resolved))

    resolved_uri = resolved.as_uri()
    ro_uri = f"{resolved_uri}?mode=ro"
    _connect = connect_fn if connect_fn is not None else sqlite3.connect
    _sleep = sleep_fn if sleep_fn is not None else time.sleep
    delay = base_delay
    last_exc: Exception | None = None

    for attempt in range(max(1, int(max_attempts))):
        if check_exists and not resolved.exists():
            raise FileNotFoundError(str(resolved))
        conn: sqlite3.Connection | None = None
        try:
            conn = _connect(ro_uri, uri=True, timeout=timeout)
            for pragma in pragmas:
                conn.execute(pragma)
            if probe_sql:
                conn.execute(probe_sql).fetchone()
            return conn
        except (sqlite3.OperationalError, PermissionError, OSError) as exc:
            close_sqlite_quietly(conn)
            conn = None
            last_exc = exc
            msg = str(exc).lower()

            if is_transient_sqlite_error(exc) and attempt < max_attempts - 1:
                sleep_dur = base_delay * (attempt + 1) if linear_backoff else delay
                _sleep(sleep_dur)
                if not linear_backoff:
                    delay = min(delay * backoff, max_delay)
                continue

            if (
                allow_immutable
                and isinstance(exc, sqlite3.OperationalError)
                and ("readonly" in msg or "unable to open" in msg or "disk i/o" in msg)
                and not _has_active_wal(resolved)
            ):
                imm_conn: sqlite3.Connection | None = None
                try:
                    imm_conn = _connect(
                        f"{resolved_uri}?mode=ro&immutable=1", uri=True, timeout=timeout
                    )
                    for pragma in pragmas:
                        imm_conn.execute(pragma)
                    if probe_sql:
                        imm_conn.execute(probe_sql).fetchone()
                    return imm_conn
                except Exception:
                    close_sqlite_quietly(imm_conn)
            break
        except Exception:
            close_sqlite_quietly(conn)
            raise

    if last_exc is not None:
        raise last_exc
    raise FileNotFoundError(str(resolved))


def fsync_file(path: Path) -> None:
    """Flush a closed file's data to storage (works on both Windows and POSIX)."""
    flags = os.O_RDWR if os.name == "nt" else os.O_RDONLY
    fd: int | None = None
    try:
        fd = os.open(str(path), flags)
        os.fsync(fd)
    except OSError:
        # Some virtual/network filesystems do not support fsync; avoid failing write on unsupported FS.
        pass
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _get_thread_lock(lock_key: str) -> threading.Lock:
    with _PROCESS_LOCKS_GUARD:
        lock = _PROCESS_LOCKS.get(lock_key)
        if lock is None:
            lock = threading.Lock()
            _PROCESS_LOCKS[lock_key] = lock
        return lock


@contextmanager
def interprocess_file_lock(lock_path: Path, *, timeout_sec: float = 30.0) -> Iterator[None]:
    """Acquire an exclusive thread + cross-process advisory lock on `lock_path`."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        lock_key = os.path.normcase(str(lock_path.resolve()))
    except OSError:
        lock_key = os.path.normcase(str(lock_path))

    thread_lock = _get_thread_lock(lock_key)
    deadline = time.monotonic() + max(0.1, float(timeout_sec))
    acquired_thread = thread_lock.acquire(timeout=max(0.1, float(timeout_sec)))
    if not acquired_thread:
        raise TimeoutError(f"获取线程输出锁超时: {lock_path}")

    fd: int | None = None
    locked_os = False
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o666)
        if os.name == "nt":
            # Ensure byte 0 exists for msvcrt.locking on Windows.
            try:
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"\x00")
            except OSError:
                pass

        delay = 0.02
        while True:
            try:
                if os.name == "nt":
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked_os = True
                break
            except (BlockingIOError, PermissionError, OSError) as exc:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"获取跨进程输出锁超时: {lock_path}") from exc
                time.sleep(delay)
                delay = min(delay * 1.5, 0.2)

        yield
    finally:
        if locked_os and fd is not None:
            try:
                if os.name == "nt":
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        thread_lock.release()
