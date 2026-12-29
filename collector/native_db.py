"""Compatibility facade for native SQLite step reading and `collect_native_db_raw`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from collector.core.records import NativeDbExtraction, RawRecord
from collector.ingest.native_collect import (
    coerce_native_extraction,
    collect_native_db as _impl_collect_native_db,
    collect_native_db_raw as _impl_collect_native_db_raw,
)
from collector.ingest.native_steps import _read_native_db_tables
from collector.native_db_decode import (
    NativeDbTables,
    _build_native_tool_calls,
    _decode_gen_metadata_rows,
    _is_real_db_compaction,
    _merge_db_and_transcript_compactions,
    _pick_nearest_step_ts,
    _pick_nearest_step_ts_by_idx,
)
from collector.sqlite_utils import connect_sqlite_ro_with_retry
from collector.transcript_scan import _scan_transcript_checkpoints_and_user_status


def collect_native_db_raw(
    db_path: Path,
    conv_id: str,
    transcript_path: Path | None,
    *,
    need_first_user: bool = False,
    fallback_meta_ts: int = 0,
    max_valid_ts: int | None = None,
    prev_extracted: Any = None,
    prev_inc_state: dict[str, Any] | None = None,
) -> NativeDbExtraction:
    return _impl_collect_native_db_raw(
        db_path,
        conv_id,
        transcript_path,
        need_first_user=need_first_user,
        fallback_meta_ts=fallback_meta_ts,
        max_valid_ts=max_valid_ts,
        open_fn=connect_sqlite_ro_with_retry,
        scan_ckpt_fn=_scan_transcript_checkpoints_and_user_status,
        prev_extracted=prev_extracted,
        prev_inc_state=prev_inc_state,
    )


def collect_native_db(
    db_path: Path,
    conv_id: str,
    meta: dict[str, Any] | None,
    transcript_path: Path | None,
) -> tuple[bool, dict[str, Any] | None, list[RawRecord], dict[int, int], int]:
    return _impl_collect_native_db(
        db_path,
        conv_id,
        meta,
        transcript_path,
        open_fn=connect_sqlite_ro_with_retry,
        scan_ckpt_fn=_scan_transcript_checkpoints_and_user_status,
    )


__all__ = [
    "NativeDbTables",
    "_build_native_tool_calls",
    "_decode_gen_metadata_rows",
    "_is_real_db_compaction",
    "_merge_db_and_transcript_compactions",
    "_pick_nearest_step_ts",
    "_pick_nearest_step_ts_by_idx",
    "_read_native_db_tables",
    "coerce_native_extraction",
    "collect_native_db",
    "collect_native_db_raw",
]
