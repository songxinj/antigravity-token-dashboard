"""Thread-safe static file LRU cache, DB version cache, and bounded API response LRU cache."""

from __future__ import annotations

import gzip
import hashlib
import os
import stat
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

FILE_READ_RETRY_ATTEMPTS = 4
GZIP_MIN_BYTES = 1024
MAX_FILE_CACHE_ENTRIES = 128
MAX_API_CACHE_ENTRIES = 64

COMPRESSIBLE_PREFIXES = ("text/", "application/javascript", "application/json", "image/svg+xml")


class CachedFile(NamedTuple):
    mtime_ns: int
    size: int
    etag: str
    raw: bytes
    gz: bytes | None


class CachedApiResponse(NamedTuple):
    etag: str
    content_type: str
    extra_headers: tuple[tuple[str, str], ...]
    raw: bytes
    gz: bytes | None


class ApiResponseCache:
    """Thread-safe bounded LRU cache with per-DB generation guard against sync TOCTOU."""

    def __init__(self, max_entries: int = MAX_API_CACHE_ENTRIES) -> None:
        self._max_entries = max(1, int(max_entries))
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[Any, ...], CachedApiResponse] = OrderedDict()
        self._db_generations: dict[Path, int] = {}
        self._global_generation = 0
        self._hits = 0
        self._misses = 0

    def get(self, key: tuple[Any, ...]) -> CachedApiResponse | None:
        with self._lock:
            val = self._entries.get(key)
            if val is None:
                self._misses += 1
                return None
            self._entries.move_to_end(key)
            self._hits += 1
            return val

    def put(self, key: tuple[Any, ...], value: CachedApiResponse) -> None:
        with self._lock:
            if key in self._entries:
                self._entries.move_to_end(key)
            self._entries[key] = value
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def db_generation(self, db_path: Path) -> tuple[int, int]:
        resolved = db_path.resolve()
        with self._lock:
            return self._global_generation, self._db_generations.get(resolved, 0)

    def put_if_generation(
        self,
        key: tuple[Any, ...],
        value: CachedApiResponse,
        db_path: Path,
        expected_gen: tuple[int, int],
    ) -> bool:
        """Store entry ONLY if neither global nor per-DB invalidation occurred since `expected_gen`."""
        resolved = db_path.resolve()
        with self._lock:
            cur_gen = (self._global_generation, self._db_generations.get(resolved, 0))
            if cur_gen != expected_gen:
                return False
            if key in self._entries:
                self._entries.move_to_end(key)
            self._entries[key] = value
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)
            return True

    def clear_for_db(self, db_path: Path) -> None:
        resolved = db_path.resolve()
        with self._lock:
            self._db_generations[resolved] = self._db_generations.get(resolved, 0) + 1
            stale = [k for k in self._entries if k and k[0] == resolved]
            for k in stale:
                self._entries.pop(k, None)

    def clear(self) -> None:
        with self._lock:
            self._global_generation += 1
            self._entries.clear()
            self._hits = 0
            self._misses = 0

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "size": len(self._entries),
                "max_entries": self._max_entries,
                "hits": self._hits,
                "misses": self._misses,
            }


_FILE_CACHE_LOCK = threading.Lock()
_FILE_CACHE: OrderedDict[Path, CachedFile] = OrderedDict()

_DB_VERSION_LOCK = threading.Lock()
_DB_VERSION_CACHE: OrderedDict[Path, tuple[int, int, str]] = OrderedDict()

API_RESPONSE_CACHE = ApiResponseCache(MAX_API_CACHE_ENTRIES)


def is_transient_win_lock(exc: OSError) -> bool:
    winerr = getattr(exc, "winerror", None)
    return isinstance(exc, PermissionError) or winerr in (5, 32, 33)


def file_stat_sig(
    path: Path,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[int, int] | None:
    """Return (mtime_ns, size) for a regular file, retrying transient Windows replace locks."""
    delay = 0.03
    for attempt in range(FILE_READ_RETRY_ATTEMPTS):
        try:
            st = path.stat()
            if not stat.S_ISREG(st.st_mode):
                return None
            return int(st.st_mtime_ns), int(st.st_size)
        except FileNotFoundError:
            return None
        except OSError as exc:
            if not is_transient_win_lock(exc) or attempt >= FILE_READ_RETRY_ATTEMPTS - 1:
                return None
            sleep_fn(delay)
            delay *= 1.5
    return None


def read_file_bytes_and_stat_with_retry(
    path: Path,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[bytes, int, int]:
    """Atomically read file bytes and fstat (mtime_ns, size) from the same open file handle."""
    delay = 0.03
    for attempt in range(FILE_READ_RETRY_ATTEMPTS):
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
                st = os.fstat(fh.fileno())
            return raw, int(st.st_mtime_ns), int(st.st_size)
        except (PermissionError, OSError) as exc:
            if not is_transient_win_lock(exc) or attempt >= FILE_READ_RETRY_ATTEMPTS - 1:
                raise
            sleep_fn(delay)
            delay *= 1.5
    raise OSError("failed to read file")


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
    compressed = gzip.compress(raw, compresslevel=6)
    return compressed if len(compressed) < len(raw) else None


def clear_file_cache() -> None:
    with _FILE_CACHE_LOCK:
        _FILE_CACHE.clear()


def get_cached_file(
    path: Path,
    content_type: str,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> CachedFile:
    """Return LRU-cached (mtime_ns, size, etag, raw, gz), reloading only on file change."""
    resolved = path.resolve()
    sig = file_stat_sig(resolved, sleep_fn=sleep_fn)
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
    with _FILE_CACHE_LOCK:
        if resolved in _FILE_CACHE:
            _FILE_CACHE.move_to_end(resolved)
        _FILE_CACHE[resolved] = entry
        while len(_FILE_CACHE) > MAX_FILE_CACHE_ENTRIES:
            _FILE_CACHE.popitem(last=False)
    return entry


def invalidate_db_version_cache(db_path: Path) -> None:
    resolved = db_path.resolve()
    with _DB_VERSION_LOCK:
        _DB_VERSION_CACHE.pop(resolved, None)


def get_dashboard_data_version(
    db_path: Path,
    collect_module: Any,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> str | None:
    """Return cached `data_version` for `dashboard.sqlite`, reloading on (mtime_ns, size) change."""
    resolved = db_path.resolve()
    sig = file_stat_sig(resolved, sleep_fn=sleep_fn)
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
        return None
    ver = str(meta.get("data_version") or "") or f"{mtime_ns}:{size}"
    with _DB_VERSION_LOCK:
        prev = _DB_VERSION_CACHE.get(resolved)
        if prev is not None and prev[2] != ver:
            API_RESPONSE_CACHE.clear_for_db(resolved)
        if resolved in _DB_VERSION_CACHE:
            _DB_VERSION_CACHE.move_to_end(resolved)
        _DB_VERSION_CACHE[resolved] = (mtime_ns, size, ver)
        while len(_DB_VERSION_CACHE) > MAX_FILE_CACHE_ENTRIES:
            _DB_VERSION_CACHE.popitem(last=False)
    return ver
