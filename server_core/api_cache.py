"""Thread-safe byte-bounded API response LRU cache and per-key singleflight coalescer."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, NamedTuple

MAX_API_CACHE_ENTRIES = 64
MAX_SINGLE_API_CACHE_BYTES = 4 * 1024 * 1024
MAX_TOTAL_API_CACHE_BYTES = 24 * 1024 * 1024


class CachedApiResponse(NamedTuple):
    etag: str
    content_type: str
    extra_headers: tuple[tuple[str, str], ...]
    raw: bytes
    gz: bytes | None


def _entry_bytes(entry: CachedApiResponse) -> int:
    return len(entry.raw) + (len(entry.gz) if entry.gz is not None else 0)


class _InflightCall:
    __slots__ = ("event", "result", "error")

    def __init__(self) -> None:
        self.event = threading.Event()
        self.result: Any = None
        self.error: BaseException | None = None


class SingleFlight:
    """Coalesce concurrent identical cache-miss computations into one leader execution."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._inflight: dict[tuple[Any, ...], _InflightCall] = {}

    def do(self, key: tuple[Any, ...], fn: Callable[[], Any]) -> Any:
        with self._lock:
            existing = self._inflight.get(key)
            if existing is None:
                call = _InflightCall()
                self._inflight[key] = call
                is_leader = True
            else:
                call = existing
                is_leader = False

        if not is_leader:
            call.event.wait()
            if call.error is not None:
                raise call.error
            return call.result

        try:
            call.result = fn()
            return call.result
        except BaseException as exc:
            call.error = exc
            raise
        finally:
            with self._lock:
                if self._inflight.get(key) is call:
                    self._inflight.pop(key, None)
            call.event.set()


class ApiResponseCache:
    """Thread-safe byte- and entry-bounded LRU cache with per-DB generation TOCTOU guard."""

    def __init__(
        self,
        max_entries: int = MAX_API_CACHE_ENTRIES,
        *,
        max_single_bytes: int = MAX_SINGLE_API_CACHE_BYTES,
        max_total_bytes: int = MAX_TOTAL_API_CACHE_BYTES,
    ) -> None:
        self._max_entries = max(1, int(max_entries))
        self._max_single_bytes = max(1, int(max_single_bytes))
        self._max_total_bytes = max(1, int(max_total_bytes))
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[Any, ...], CachedApiResponse] = OrderedDict()
        self._total_bytes = 0
        self._db_generations: dict[Path, int] = {}
        self._global_generation = 0
        self._hits = 0
        self._misses = 0

    def get(self, key: tuple[Any, ...]) -> CachedApiResponse | None:
        return self.get_first((key,))

    def get_first(self, keys: Sequence[tuple[Any, ...]]) -> CachedApiResponse | None:
        """Look up candidate keys in order as a single logical cache access (1 hit or 1 miss)."""
        with self._lock:
            for key in keys:
                val = self._entries.get(key)
                if val is not None:
                    self._entries.move_to_end(key)
                    self._hits += 1
                    return val
            self._misses += 1
            return None

    def _insert_bounded_locked(self, key: tuple[Any, ...], value: CachedApiResponse) -> bool:
        old = self._entries.pop(key, None)
        if old is not None:
            self._total_bytes = max(0, self._total_bytes - _entry_bytes(old))
        cost = _entry_bytes(value)
        if len(value.raw) > self._max_single_bytes or cost > self._max_total_bytes:
            return False
        self._entries[key] = value
        self._total_bytes += cost
        while len(self._entries) > self._max_entries or self._total_bytes > self._max_total_bytes:
            _, evicted = self._entries.popitem(last=False)
            self._total_bytes = max(0, self._total_bytes - _entry_bytes(evicted))
        return True

    def put(self, key: tuple[Any, ...], value: CachedApiResponse) -> None:
        with self._lock:
            self._insert_bounded_locked(key, value)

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
            return self._insert_bounded_locked(key, value)

    def clear_for_db(self, db_path: Path) -> None:
        resolved = db_path.resolve()
        with self._lock:
            self._db_generations[resolved] = self._db_generations.get(resolved, 0) + 1
            stale = [k for k in self._entries if k and k[0] == resolved]
            for k in stale:
                removed = self._entries.pop(k, None)
                if removed is not None:
                    self._total_bytes = max(0, self._total_bytes - _entry_bytes(removed))

    def clear(self) -> None:
        with self._lock:
            self._global_generation += 1
            self._entries.clear()
            self._total_bytes = 0
            self._hits = 0
            self._misses = 0

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "size": len(self._entries),
                "max_entries": self._max_entries,
                "bytes": self._total_bytes,
                "max_total_bytes": self._max_total_bytes,
                "hits": self._hits,
                "misses": self._misses,
            }


API_RESPONSE_CACHE = ApiResponseCache(MAX_API_CACHE_ENTRIES)
API_SINGLEFLIGHT = SingleFlight()
