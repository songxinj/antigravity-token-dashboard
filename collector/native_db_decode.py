"""Compatibility facade for native SQLite `gen_metadata` decoding, tools, and compactions."""

from __future__ import annotations

from collector.ingest.compactions import _merge_db_and_transcript_compactions
from collector.ingest.transcript_scan import _is_real_db_compaction
from collector.ingest.native_decode import (
    NativeDbTables,
    _decode_gen_metadata_rows,
    _decode_gen_metadata_rows_with_limits,
    _pick_nearest_step_ts,
    _pick_nearest_step_ts_by_idx,
)
from collector.ingest.native_tools import (
    _build_native_tool_calls,
    _extract_tool_steps,
    merge_fallback_tool_calls,
)

__all__ = [
    "NativeDbTables",
    "_build_native_tool_calls",
    "_decode_gen_metadata_rows",
    "_decode_gen_metadata_rows_with_limits",
    "_extract_tool_steps",
    "_is_real_db_compaction",
    "_merge_db_and_transcript_compactions",
    "_pick_nearest_step_ts",
    "_pick_nearest_step_ts_by_idx",
    "merge_fallback_tool_calls",
]
