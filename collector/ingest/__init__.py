"""Data ingestion subpackage: discovery, metadata, native SQLite, transcript, and cache."""

from __future__ import annotations

from collector.ingest.cache_codec import (
    LoadedCacheDoc,
    _cache_entry_to_extracted,
    _extracted_to_cache_entry,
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
from collector.ingest.discovery import (
    BrainArtifacts,
    discover_brain_artifacts,
    discover_brain_transcripts,
    discover_conversation_db_candidates,
    discover_conversation_dbs,
)
from collector.ingest.native_collect import (
    coerce_native_extraction,
    collect_native_db,
    collect_native_db_raw,
)
from collector.ingest.sources import _extract_single_conversation
from collector.ingest.summaries_db import load_conversation_metadata, load_swarm_titles
from collector.ingest.titles import (
    clean_prompt_text,
    extract_fallback_title,
    find_root_ancestor,
    is_true_subagent,
    resolve_main_title,
    resolve_subagent_workspace,
)
from collector.ingest.transcript import collect_transcript, collect_transcript_raw
from collector.ingest.transcript_scan import (
    collect_checkpoint_records,
    extract_first_user_content_from_transcript,
    scan_transcript_checkpoints_and_user,
)
from collector.ingest.uris import (
    disambiguate_workspace_labels,
    iter_source_roots,
    parse_datetime_utc,
    parse_workspace,
)

__all__ = [
    "BrainArtifacts",
    "LoadedCacheDoc",
    "_build_conv_fingerprint",
    "_build_metadata_fingerprint",
    "_build_outputs_fingerprint",
    "_cache_entry_to_extracted",
    "_extract_single_conversation",
    "_extracted_to_cache_entry",
    "_replace_with_retry",
    "clean_prompt_text",
    "coerce_native_extraction",
    "collect_checkpoint_records",
    "collect_native_db",
    "collect_native_db_raw",
    "collect_transcript",
    "collect_transcript_raw",
    "disambiguate_workspace_labels",
    "discover_brain_artifacts",
    "discover_brain_transcripts",
    "discover_conversation_db_candidates",
    "discover_conversation_dbs",
    "extract_fallback_title",
    "extract_first_user_content_from_transcript",
    "find_root_ancestor",
    "is_true_subagent",
    "iter_source_roots",
    "load_collect_cache",
    "load_collect_cache_doc",
    "load_conversation_metadata",
    "load_swarm_titles",
    "parse_datetime_utc",
    "parse_workspace",
    "resolve_main_title",
    "resolve_subagent_workspace",
    "save_collect_cache",
    "scan_transcript_checkpoints_and_user",
    "try_unchanged_fast_path",
]
