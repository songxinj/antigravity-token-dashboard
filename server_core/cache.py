"""Thread-safe byte-bounded static file LRU cache, DB version cache, and transient lock helpers."""

from __future__ import annotations

import gzip
import hashlib
import os
import sqlite3
import stat
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from collector.core import sqlite_io as _sqlite_io
from server_core.api_cache import (  # noqa: F401
    API_RESPONSE_CACHE,
    MAX_API_CACHE_ENTRIES,
    ApiResponseCache,
    CachedApiResponse,
)

FILE_READ_RETRY_ATTEMPTS = 4
GZIP_MIN_BYTES = 1024
MAX_FILE_CACHE_ENTRIES = 128
MAX_SINGLE_FILE_CACHE_BYTES = 4 * 1024 * 1024
MAX_TOTAL_FILE_CACHE_BYTES = 32 * 1024 * 1024

COMPRESSIBLE_PREFIXES = ("text/", "application/javascript", "application/json", "image/svg+xml")


class TransientFileLockError(OSError):
    """Raised when a file or SQLite database stays transiently locked after retry attempts."""


class CachedFile(NamedTuple):
    mtime_ns: int
    size: int
    etag: str
    raw: bytes
    gz: bytes | None


_FILE_CACHE_LOCK = threading.Lock()
_FILE_CACHE: OrderedDict[Path, CachedFile] = OrderedDict()
_FILE_CACHE_TOTAL_BYTES = 0

_DB_VERSION_LOCK = threading.Lock()
_DB_VERSION_CACHE: OrderedDict[Path, tuple[int, int, str]] = OrderedDict()


def _cached_file_bytes(entry: CachedFile) -> int:
    return len(entry.raw) + (len(entry.gz) if entry.gz is not None else 0)


def is_transient_win_lock(exc: BaseException) -> bool:
    if isinstance(exc, (TransientFileLockError, PermissionError)):
        return True
    if isinstance(exc, sqlite3.OperationalError):
        msg = str(exc).lower()
        return "locked" in msg or "busy" in msg or "unable to open" in msg
    winerr = getattr(exc, "winerror", None)
    return winerr in (5, 32, 33)


def _handle_stat_oserror(exc: OSError, path: Path, is_last: bool, *, raise_on_lock: bool) -> bool:
    """Return True to retry; return False or raise `TransientFileLockError` when terminal."""
    if not is_transient_win_lock(exc):
        return False
    if not is_last:
        return True
    if raise_on_lock:
        raise TransientFileLockError(str(path)) from exc
    return False


def file_stat_sig(
    path: Path,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
    raise_on_lock: bool = False,
) -> tuple[int, int] | None:
    """Return `(mtime_ns, size)` for a regular file, retrying transient Windows replace locks."""
    delay = 0.03
    for attempt in range(FILE_READ_RETRY_ATTEMPTS):
        try:
            st = path.stat()
            return (int(st.st_mtime_ns), int(st.st_size)) if stat.S_ISREG(st.st_mode) else None
        except FileNotFoundError:
            return None
        except OSError as exc:
            is_last = attempt >= FILE_READ_RETRY_ATTEMPTS - 1
            if not _handle_stat_oserror(exc, path, is_last, raise_on_lock=raise_on_lock):
                return None
            sleep_fn(delay)
            delay *= 1.5
    return None


def read_file_bytes_and_stat_with_retry(
    path: Path,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[bytes, int, int]:
    """Atomically read file bytes and fstat `(mtime_ns, size)` from the same open file handle."""
    delay = 0.03
    for attempt in range(FILE_READ_RETRY_ATTEMPTS):
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
                st = os.fstat(fh.fileno())
            return raw, int(st.st_mtime_ns), int(st.st_size)
        except FileNotFoundError:
            raise
        except OSError as exc:
            if not is_transient_win_lock(exc):
                raise
            if attempt >= FILE_READ_RETRY_ATTEMPTS - 1:
                raise TransientFileLockError(str(path)) from exc
            sleep_fn(delay)
            delay *= 1.5
    raise TransientFileLockError(str(path))


def read_file_bytes_with_retry(
    path: Path,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bytes:
    raw, _, _ = read_file_bytes_and_stat_with_retry(path, sleep_fn=sleep_fn)
    return raw


def is_compressible(content_type: str) -> bool:
    ct = content_type.lower()
    return any(ct.startswith(prefix) for prefix in COMPRESSIBLE_PREFIXES)


def compress_if_beneficial(raw: bytes, content_type: str) -> bytes | None:
    if not is_compressible(content_type) or len(raw) < GZIP_MIN_BYTES:
        return None
    # Level 1 cuts localhost CPU time sharply while keeping JSON payload ratio near level 6.
    compressed = gzip.compress(raw, compresslevel=1)
    return compressed if len(compressed) < len(raw) else None


def clear_file_cache() -> None:
    global _FILE_CACHE_TOTAL_BYTES
    with _FILE_CACHE_LOCK:
        _FILE_CACHE.clear()
        _FILE_CACHE_TOTAL_BYTES = 0


def clear_file_cache_under(directory: Path) -> None:
    """Evict all cached files located under `directory` (e.g. `out_dir` after `/api/sync`)."""
    global _FILE_CACHE_TOTAL_BYTES
    root = directory.resolve()
    with _FILE_CACHE_LOCK:
        stale = [p for p in _FILE_CACHE if p.is_relative_to(root)]
        for p in stale:
            removed = _FILE_CACHE.pop(p, None)
            if removed is not None:
                _FILE_CACHE_TOTAL_BYTES = max(0, _FILE_CACHE_TOTAL_BYTES - _cached_file_bytes(removed))


def _store_cached_file_bounded(resolved: Path, entry: CachedFile) -> None:
    global _FILE_CACHE_TOTAL_BYTES
    cost = _cached_file_bytes(entry)
    with _FILE_CACHE_LOCK:
        old = _FILE_CACHE.pop(resolved, None)
        if old is not None:
            _FILE_CACHE_TOTAL_BYTES = max(0, _FILE_CACHE_TOTAL_BYTES - _cached_file_bytes(old))
        if len(entry.raw) > MAX_SINGLE_FILE_CACHE_BYTES or cost > MAX_TOTAL_FILE_CACHE_BYTES:
            return
        _FILE_CACHE[resolved] = entry
        _FILE_CACHE_TOTAL_BYTES += cost
        while len(_FILE_CACHE) > MAX_FILE_CACHE_ENTRIES or _FILE_CACHE_TOTAL_BYTES > MAX_TOTAL_FILE_CACHE_BYTES:
            _, evicted = _FILE_CACHE.popitem(last=False)
            _FILE_CACHE_TOTAL_BYTES = max(0, _FILE_CACHE_TOTAL_BYTES - _cached_file_bytes(evicted))


def get_cached_file(
    path: Path,
    content_type: str,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> CachedFile:
    """Return bounded-LRU-cached `(mtime_ns, size, etag, raw, gz)`, reloading only on file change."""
    resolved = path.resolve()
    sig = file_stat_sig(resolved, sleep_fn=sleep_fn, raise_on_lock=True)
    if sig is None:
        raise FileNotFoundError(str(resolved))
    mtime_ns, size = sig

    with _FILE_CACHE_LOCK:
        cached = _FILE_CACHE.get(resolved)
        if cached is not None and cached.mtime_ns == mtime_ns and cached.size == size:
            _FILE_CACHE.move_to_end(resolved)
            return cached

    raw, mtime_ns, size = read_file_bytes_and_stat_with_retry(resolved, sleep_fn=sleep_fn)
    etag = f'"{hashlib.sha256(raw).hexdigest()[:24]}"'
    gz = compress_if_beneficial(raw, content_type)
    entry = CachedFile(mtime_ns=mtime_ns, size=size, etag=etag, raw=raw, gz=gz)
    _store_cached_file_bounded(resolved, entry)
    return entry


def invalidate_db_version_cache(db_path: Path) -> None:
    resolved = db_path.resolve()
    with _DB_VERSION_LOCK:
        _DB_VERSION_CACHE.pop(resolved, None)


def _store_db_version_entry(resolved: Path, mtime_ns: int, size: int, ver: str) -> None:
    with _DB_VERSION_LOCK:
        prev = _DB_VERSION_CACHE.get(resolved)
        if prev is not None and prev[2] != ver:
            API_RESPONSE_CACHE.clear_for_db(resolved)
        if resolved in _DB_VERSION_CACHE:
            _DB_VERSION_CACHE.move_to_end(resolved)
        _DB_VERSION_CACHE[resolved] = (mtime_ns, size, ver)
        while len(_DB_VERSION_CACHE) > MAX_FILE_CACHE_ENTRIES:
            _DB_VERSION_CACHE.popitem(last=False)


def prime_db_version_cache(
    db_path: Path,
    data_version: str,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    """Seed the DB version cache after `/api/sync` so immediate `/api/meta` skips reopening SQLite."""
    if not data_version:
        return
    resolved = db_path.resolve()
    sig = file_stat_sig(resolved, sleep_fn=sleep_fn, raise_on_lock=False)
    if sig is None:
        return
    _store_db_version_entry(resolved, sig[0], sig[1], data_version)


def _probe_locked_sqlite(resolved: Path) -> None:
    """Distinguish transient SQLite lock (`TransientFileLockError`) from missing/empty file."""
    if not resolved.exists():
        return
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"{_sqlite_io._sqlite_file_uri(resolved)}?mode=ro", uri=True, timeout=0.1)
        conn.execute("SELECT 1 FROM meta LIMIT 1").fetchone()
    except Exception as exc:
        if is_transient_win_lock(exc):
            raise TransientFileLockError(str(resolved)) from exc
    finally:
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass


def get_dashboard_data_version(
    db_path: Path,
    collect_module: Any,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> str | None:
    """Return cached `data_version` for `dashboard.sqlite`, reloading on `(mtime_ns, size)` change."""
    resolved = db_path.resolve()
    sig = file_stat_sig(resolved, sleep_fn=sleep_fn, raise_on_lock=True)
    if sig is None:
        return None
    mtime_ns, size = sig
    with _DB_VERSION_LOCK:
        cached = _DB_VERSION_CACHE.get(resolved)
        if cached is not None and cached[0] == mtime_ns and cached[1] == size:
            _DB_VERSION_CACHE.move_to_end(resolved)
            return cached[2]

    reader = getattr(collect_module, "read_dashboard_meta_quick", None)
    if not callable(reader):
        return None
    meta = reader(resolved)
    if not meta:
        _probe_locked_sqlite(resolved)
        return None
    ver = str(meta.get("data_version") or "") or f"{mtime_ns}:{size}"
    _store_db_version_entry(resolved, mtime_ns, size, ver)
    return ver
