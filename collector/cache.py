"""Compatibility facade for incremental `.collect_cache.json` codec and fast-path I/O."""

from __future__ import annotations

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
    load_collect_cache,
    load_collect_cache_doc,
    save_collect_cache,
    try_unchanged_fast_path,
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
