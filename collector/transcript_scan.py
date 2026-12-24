"""Compatibility facade for single-pass `transcript.jsonl` checkpoint & `USER_INPUT` scanning."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from collector.core.records import RawRecord, log_stderr, max_valid_epoch_sec
from collector.ingest.transcript_scan import (
    _file_contains_token_bytes,
    _is_real_transcript_compaction,
    _scan_transcript_checkpoints_and_user_full as _impl_scan_full,
    _scan_transcript_checkpoints_and_user_status as _impl_scan_status,
    collect_checkpoint_records,
    extract_first_user_content_from_transcript,
    scan_transcript_checkpoints_and_user,
)

_ORIG_CONTAINS_FN = _file_contains_token_bytes


def _active_contains_fn() -> Any:
    """Invoke precheck only when monkeypatched in unit tests; production uses single-pass scan."""
    return _file_contains_token_bytes if _file_contains_token_bytes is not _ORIG_CONTAINS_FN else None


def _scan_transcript_checkpoints_and_user_status(
    transcript_path: Path | None,
    *,
    need_first_user: bool = False,
    max_valid_ts: int | None = None,
    clean_len_out: list[int] | None = None,
    prev_tr_inc: dict[str, Any] | None = None,
    prev_first_user: str | None = None,
    prev_clean_len: int = 0,
    tr_inc_out: list[dict[str, Any] | None] | None = None,
) -> tuple[list[tuple[int | None, RawRecord]], str | None, dict[int, int], int, bool]:
    return _impl_scan_status(
        transcript_path,
        need_first_user=need_first_user,
        max_valid_ts=max_valid_ts if max_valid_ts is not None else max_valid_epoch_sec(),
        contains_fn=_active_contains_fn(),
        log_fn=log_stderr,
        clean_len_out=clean_len_out,
        prev_tr_inc=prev_tr_inc,
        prev_first_user=prev_first_user,
        prev_clean_len=prev_clean_len,
        tr_inc_out=tr_inc_out,
    )


def _scan_transcript_checkpoints_and_user_full(
    transcript_path: Path | None,
    *,
    need_first_user: bool = False,
    max_valid_ts: int | None = None,
) -> tuple[list[tuple[int | None, RawRecord]], str | None, dict[int, int], int]:
    return _impl_scan_full(
        transcript_path,
        need_first_user=need_first_user,
        max_valid_ts=max_valid_ts,
        contains_fn=_active_contains_fn(),
        log_fn=log_stderr,
    )


__all__ = [
    "_file_contains_token_bytes",
    "_is_real_transcript_compaction",
    "_scan_transcript_checkpoints_and_user_full",
    "_scan_transcript_checkpoints_and_user_status",
    "collect_checkpoint_records",
    "extract_first_user_content_from_transcript",
    "log_stderr",
    "scan_transcript_checkpoints_and_user",
]
