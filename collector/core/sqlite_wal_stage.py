"""Ephemeral read-only WAL staging helpers for SQLite databases on read-only mounts."""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

_MAX_TEMP_WAL_STAGE_BYTES = 256 * 1024 * 1024


class _TempWalRoConnection(sqlite3.Connection):
    """Read-only SQLite connection cleaning up its ephemeral staged WAL directory on close."""

    # Bind rmtree on the class so __del__/close still cleans up during interpreter shutdown when globals clear.
    _rmtree = staticmethod(shutil.rmtree)
    _temp_wal_dir: str | None = None

    def close(self) -> None:
        tdir = self._temp_wal_dir
        self._temp_wal_dir = None
        try:
            super().close()
        finally:
            if tdir:
                self._rmtree(tdir, ignore_errors=True)

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass


def close_sqlite_quietly(conn: sqlite3.Connection | None) -> None:
    """Close a SQLite connection without propagating secondary close errors."""
    if conn is None:
        return
    try:
        conn.close()
    except sqlite3.Error:
        pass


def _has_active_wal(db_path: Path) -> bool:
    """Check via live os.stat() whether a non-empty -wal sidecar exists."""
    try:
        st = os.stat(f"{db_path}-wal")
        return int(st.st_size) > 0
    except OSError:
        return False


def _file_stat_sig(path: Path) -> tuple[int, int] | None:
    try:
        st = os.stat(path)
        return (int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None


def _copy_consistent_wal_pair(
    db_path: Path,
    wal_path: Path,
    stage_dir: Path,
    *,
    copyfile_fn: Callable[[Any, Any], Any] | None = None,
) -> Path | None:
    """Copy `.db` and `.db-wal` only if neither changes mid-copy (guards against torn WAL checkpoints)."""
    db_before = _file_stat_sig(db_path)
    wal_before = _file_stat_sig(wal_path)
    if db_before is None or wal_before is None:
        return None
    if wal_before[1] <= 0 or (db_before[1] + wal_before[1]) > _MAX_TEMP_WAL_STAGE_BYTES:
        return None

    do_copy = copyfile_fn if copyfile_fn is not None else shutil.copyfile
    staged_db = stage_dir / db_path.name
    do_copy(db_path, staged_db)
    do_copy(wal_path, stage_dir / wal_path.name)

    # Reject if either source file mutated during copy (e.g. live checkpoint tearing .db/.db-wal parity).
    if _file_stat_sig(db_path) != db_before or _file_stat_sig(wal_path) != wal_before:
        return None
    return staged_db


def _cleanup_staged_wal(conn: sqlite3.Connection | None, tdir: str) -> None:
    if conn is not None:
        close_sqlite_quietly(conn)
    if tdir and os.path.exists(tdir):
        _TempWalRoConnection._rmtree(tdir, ignore_errors=True)


def _open_staged_connection(
    staged_db: Path,
    tdir: str,
    *,
    timeout: float,
    pragmas: tuple[str, ...],
    probe_sql: str | None,
    connect_fn: Callable[..., sqlite3.Connection],
    uri_fn: Callable[[Path], str],
) -> _TempWalRoConnection | None:
    uri = f"{uri_fn(staged_db.resolve())}?mode=ro"
    try:
        conn = connect_fn(uri, uri=True, timeout=timeout, factory=_TempWalRoConnection)
    except TypeError:
        # Custom connect_fn does not accept `factory`; abort staging instead of bypassing connect_fn.
        return None
    if not isinstance(conn, _TempWalRoConnection):
        # Non-managed connections cannot auto-delete tdir on close; close and reject to avoid leaks.
        close_sqlite_quietly(conn)
        return None
    conn._temp_wal_dir = tdir
    try:
        for pragma in pragmas:
            conn.execute(pragma)
        if probe_sql:
            conn.execute(probe_sql).fetchone()
        return conn
    except BaseException:
        close_sqlite_quietly(conn)
        raise


def _try_stage_wal_ro_copy(
    resolved: Path,
    *,
    timeout: float,
    pragmas: tuple[str, ...],
    probe_sql: str | None,
    connect_fn: Callable[..., sqlite3.Connection] | None = None,
    uri_fn: Callable[[Path], str] | None = None,
    copyfile_fn: Callable[[Any, Any], Any] | None = None,
) -> sqlite3.Connection | None:
    """Stage `.db` + `.db-wal` into an ephemeral temp dir when source mount is read-only."""
    wal_path = Path(f"{resolved}-wal")
    db_sig, wal_sig = _file_stat_sig(resolved), _file_stat_sig(wal_path)
    if db_sig is None or wal_sig is None or wal_sig[1] <= 0:
        return None
    if (db_sig[1] + wal_sig[1]) > _MAX_TEMP_WAL_STAGE_BYTES:
        return None

    _connect = connect_fn if connect_fn is not None else sqlite3.connect
    _uri = uri_fn if uri_fn is not None else (lambda p: p.as_uri())
    tdir = tempfile.mkdtemp(prefix="agy_wal_ro_")
    conn: _TempWalRoConnection | None = None
    try:
        staged_db = _copy_consistent_wal_pair(resolved, wal_path, Path(tdir), copyfile_fn=copyfile_fn)
        if staged_db is None:
            _cleanup_staged_wal(None, tdir)
            return None
        conn = _open_staged_connection(
            staged_db, tdir, timeout=timeout, pragmas=pragmas, probe_sql=probe_sql,
            connect_fn=_connect, uri_fn=_uri,
        )
        if conn is None:
            _cleanup_staged_wal(None, tdir)
            return None
        return conn
    except (sqlite3.Error, OSError):
        _cleanup_staged_wal(conn, tdir)
        return None
    except BaseException:
        _cleanup_staged_wal(conn, tdir)
        raise
