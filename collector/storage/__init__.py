"""Storage, atomic snapshot publication, SQLite v3 builder, and pipeline orchestration subpackage."""

from __future__ import annotations

from collector.storage.assembler import (
    _assemble_conversations,
    assemble_lightweight_conversations,
    extract_all_conversations,
    extract_delta_conversations,
)
from collector.storage.cache_store import (
    CacheIndexSnapshot,
    ConvIndexRow,
    apply_cache_delta,
    load_cache_index,
    load_cache_payloads,
    update_cache_meta_only,
)
from collector.storage.conv_summary import (
    ConvSummary,
    compute_incremental_data_version,
    decode_conv_summary,
    encode_conv_summary,
    summarize_extracted_conv,
)
from collector.storage.sqlite_incremental import apply_sqlite_incremental, can_incremental_update
from collector.storage.context_stats import (
    _ConvContextState,
    _RecordAggState,
    _aggregate_records,
    _compute_conv_context_stats,
    _safe_sqlite_int,
    _sanitize_duration,
)
from collector.storage.orchestrator import _run_collect_locked, build_payload, run_collect
from collector.storage.serializer import (
    align_subagent_workspaces_with_roots,
    compute_summary_stats,
    finalize_payload_dict,
    percentile_linear,
    print_summary,
)
from collector.storage.snapshot import (
    _PENDING_SNAPSHOT,
    _SCRATCH_PREFIX,
    _SNAPSHOT_FILES,
    _cleanup_stale_scratch_dirs,
    _link_or_copy,
    _remove_tree_best_effort,
    _rollback_snapshot,
    managed_scratch_dir,
    publish_snapshot,
    recover_interrupted_snapshot,
)
from collector.storage.sqlite_rows import DbPreparedData, prepare_sqlite_rows
from collector.storage.sqlite_schema import DB_FILENAME, DB_SCHEMA_VERSION, MIN_VALID_TS
from collector.storage.sqlite_store import (
    build_dashboard_sqlite,
    compute_data_version,
    connect_dashboard_ro_with_retry,
    is_dashboard_sqlite_fresh,
    read_dashboard_meta_quick,
)
from collector.storage.tree import _build_conversation_tree, _resolve_root_workspaces

__all__ = [
    "DB_FILENAME",
    "DB_SCHEMA_VERSION",
    "DbPreparedData",
    "MIN_VALID_TS",
    "_ConvContextState",
    "_PENDING_SNAPSHOT",
    "_RecordAggState",
    "_SCRATCH_PREFIX",
    "_SNAPSHOT_FILES",
    "_aggregate_records",
    "_assemble_conversations",
    "_build_conversation_tree",
    "_cleanup_stale_scratch_dirs",
    "_compute_conv_context_stats",
    "_link_or_copy",
    "_remove_tree_best_effort",
    "_resolve_root_workspaces",
    "_rollback_snapshot",
    "_run_collect_locked",
    "_safe_sqlite_int",
    "_sanitize_duration",
    "align_subagent_workspaces_with_roots",
    "build_dashboard_sqlite",
    "build_payload",
    "compute_data_version",
    "compute_summary_stats",
    "connect_dashboard_ro_with_retry",
    "extract_all_conversations",
    "finalize_payload_dict",
    "is_dashboard_sqlite_fresh",
    "managed_scratch_dir",
    "percentile_linear",
    "prepare_sqlite_rows",
    "print_summary",
    "publish_snapshot",
    "read_dashboard_meta_quick",
    "recover_interrupted_snapshot",
    "run_collect",
]
