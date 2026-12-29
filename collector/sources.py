"""Compatibility facade for per-conversation extraction orchestrating native DB & transcript."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

from collector.core.records import ExtractedConversation
from collector.discovery import (
    BrainArtifacts,
    _db_candidate_sort_key,
    _resolve_transcript_for_conv,
    _stat_file_pair,
    discover_brain_artifacts,
    discover_brain_transcripts,
    discover_conversation_db_candidates,
    discover_conversation_dbs,
)
from collector.ingest.sources import (
    _extract_single_conversation as _impl_extract_single,
    merge_special_and_transcript_records,
)
from collector.native_db import (
    _is_real_db_compaction,
    _pick_nearest_step_ts,
    collect_native_db,
    collect_native_db_raw,
)
from collector.sqlite_utils import connect_sqlite_ro_with_retry
from collector.transcript import (
    _collect_transcript_raw_with_compactions,
    _file_contains_token_bytes,
    _is_real_transcript_compaction,
    _scan_transcript_checkpoints_and_user_full,
    collect_checkpoint_records,
    collect_transcript,
    collect_transcript_raw,
    extract_first_user_content_from_transcript,
    scan_transcript_checkpoints_and_user,
)


def _connect_sqlite_ro_with_retry(db_path: Path) -> sqlite3.Connection:
    """Open `db_path` strictly read-only (`?mode=ro`) honoring module-level `sqlite3` / `time` patches."""
    return connect_sqlite_ro_with_retry(
        db_path,
        connect_fn=sqlite3.connect,
        sleep_fn=time.sleep,
    )


def _extract_single_conversation(
    conv_id: str,
    db_candidates: list[tuple[Path, int, int, int, int]],
    transcript_path: Path | None,
    *,
    need_first_user: bool,
    fallback_meta_ts: int,
    max_valid_ts: int | None = None,
    prev_extracted: Any = None,
    prev_inc_state: dict[str, Any] | None = None,
) -> ExtractedConversation:
    return _impl_extract_single(
        conv_id,
        db_candidates,
        transcript_path,
        need_first_user=need_first_user,
        fallback_meta_ts=fallback_meta_ts,
        max_valid_ts=max_valid_ts,
        collect_native_fn=collect_native_db_raw,
        prev_extracted=prev_extracted,
        prev_inc_state=prev_inc_state,
    )


__all__ = [
    "BrainArtifacts",
    "_collect_transcript_raw_with_compactions",
    "_connect_sqlite_ro_with_retry",
    "_db_candidate_sort_key",
    "_extract_single_conversation",
    "_file_contains_token_bytes",
    "_is_real_db_compaction",
    "_is_real_transcript_compaction",
    "_pick_nearest_step_ts",
    "_resolve_transcript_for_conv",
    "_scan_transcript_checkpoints_and_user_full",
    "_stat_file_pair",
    "collect_checkpoint_records",
    "collect_native_db",
    "collect_native_db_raw",
    "collect_transcript",
    "collect_transcript_raw",
    "discover_brain_artifacts",
    "discover_brain_transcripts",
    "discover_conversation_db_candidates",
    "discover_conversation_dbs",
    "extract_first_user_content_from_transcript",
    "merge_special_and_transcript_records",
    "scan_transcript_checkpoints_and_user",
]
