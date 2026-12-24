"""Compatibility facade for rewind-safe `transcript.jsonl` regular & compaction extraction."""

from __future__ import annotations

from collector.ingest.transcript import (
    _collect_transcript_raw_with_compactions,
    collect_transcript,
    collect_transcript_raw,
)
from collector.ingest.transcript_segments import (
    _GlobalTranscriptDedup,
    _LiteTranscriptEntry,
    _build_transcript_segments,
)
from collector.transcript_scan import (
    _file_contains_token_bytes,
    _is_real_transcript_compaction,
    _scan_transcript_checkpoints_and_user_full,
    _scan_transcript_checkpoints_and_user_status,
    collect_checkpoint_records,
    extract_first_user_content_from_transcript,
    scan_transcript_checkpoints_and_user,
)

__all__ = [
    "_GlobalTranscriptDedup",
    "_LiteTranscriptEntry",
    "_build_transcript_segments",
    "_collect_transcript_raw_with_compactions",
    "_file_contains_token_bytes",
    "_is_real_transcript_compaction",
    "_scan_transcript_checkpoints_and_user_full",
    "_scan_transcript_checkpoints_and_user_status",
    "collect_checkpoint_records",
    "collect_transcript",
    "collect_transcript_raw",
    "extract_first_user_content_from_transcript",
    "scan_transcript_checkpoints_and_user",
]
