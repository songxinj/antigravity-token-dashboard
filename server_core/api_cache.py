"""Thread-safe bounded API response LRU cache with per-DB generation TOCTOU guard."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NamedTuple

MAX_API_CACHE_ENTRIES = 64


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


API_RESPONSE_CACHE = ApiResponseCache(MAX_API_CACHE_ENTRIES)
