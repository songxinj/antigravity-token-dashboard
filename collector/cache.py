"""Compatibility facade for incremental `.collect_cache.json` / `.collect_cache.sqlite` codec and I/O."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from collector.core.constants import CACHE_DB_FILENAME
from collector.ingest.cache_codec import (
    LoadedCacheDoc,
    _cache_entry_to_extracted,
    _extracted_to_cache_entry,
    _truncate_first_user_for_cache,
)
from collector.ingest.cache_io import (
    _build_conv_fingerprint,
    _build_metadata_fingerprint,
    _build_outputs_fingerprint,
    _replace_with_retry,
    load_collect_cache as _impl_load_collect_cache,
    load_collect_cache_doc as _impl_load_collect_cache_doc,
    save_collect_cache,
    try_unchanged_fast_path,
)
from collector.storage.cache_store import load_sqlite_cache_as_doc


def load_collect_cache_doc(
    cache_path: Path,
    root_dir: Path,
    is_default_root: bool,
    *,
    sqlite_loader: Callable[[Path, Path, bool], LoadedCacheDoc] | None = None,
) -> LoadedCacheDoc:
    """Load versioned incremental cache document, defaulting SQLite store to `load_sqlite_cache_as_doc`."""
    return _impl_load_collect_cache_doc(
        cache_path,
        root_dir,
        is_default_root,
        sqlite_loader=sqlite_loader if sqlite_loader is not None else load_sqlite_cache_as_doc,
    )


def load_collect_cache(
    cache_path: Path,
    root_dir: Path,
    is_default_root: bool,
    *,
    sqlite_loader: Callable[[Path, Path, bool], LoadedCacheDoc] | None = None,
) -> dict[str, dict[str, Any]]:
    """Load versioned incremental cache entries if valid for current root & schema."""
    return _impl_load_collect_cache(
        cache_path,
        root_dir,
        is_default_root,
        sqlite_loader=sqlite_loader if sqlite_loader is not None else load_sqlite_cache_as_doc,
    )


__all__ = [
    "CACHE_DB_FILENAME",
    "LoadedCacheDoc",
    "_build_conv_fingerprint",
    "_build_metadata_fingerprint",
    "_build_outputs_fingerprint",
    "_cache_entry_to_extracted",
    "_extracted_to_cache_entry",
    "_replace_with_retry",
    "_truncate_first_user_for_cache",
    "load_collect_cache",
    "load_collect_cache_doc",
    "save_collect_cache",
    "try_unchanged_fast_path",
]
