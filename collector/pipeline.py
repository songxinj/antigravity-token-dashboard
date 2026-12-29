"""Compatibility facade for `build_payload` and locked atomic `run_collect` orchestration."""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path
from typing import Any

from collector.cache import save_collect_cache
from collector.ingest.sources import _extract_single_conversation as _ingest_extract_single
from collector.core.constants import (
    DEFAULT_COLLECT_LOCK_TIMEOUT_SEC,
    FULL_COLLECT_LOCK_TIMEOUT_SEC,
)
from collector.core.records import ModelTotals
from collector.db import DB_FILENAME, build_dashboard_sqlite
from collector.discovery import (
    BrainArtifacts,
    discover_brain_artifacts,
    discover_conversation_db_candidates,
)
from collector.metadata import load_conversation_metadata
from collector.outputs import (
    _SNAPSHOT_FILES,
    align_subagent_workspaces_with_roots,
    compute_summary_stats,
    extract_all_conversations,
    finalize_payload_dict,
    managed_scratch_dir,
    percentile_linear,
    print_summary,
    publish_snapshot,
    recover_interrupted_snapshot,
)
from collector.storage.assembler import _assemble_conversations
from collector.storage.orchestrator import (
    _run_collect_locked as _impl_run_locked,
    build_payload as _impl_build_payload,
    run_collect as _impl_run_collect,
)


def build_payload(
    root_dir: Path,
    is_default_root: bool = True,
    *,
    cache_entries: dict[str, dict[str, Any]] | None = None,
    use_cache: bool = True,
    cache_out: dict[str, Any] | None = None,
    db_candidates_map: dict[str, list[tuple[Path, int, int, int, int]]] | None = None,
    brain_artifacts: BrainArtifacts | None = None,
    max_valid_ts: int | None = None,
) -> tuple[dict[str, Any], dict[str, ModelTotals]]:
    return _impl_build_payload(
        root_dir,
        is_default_root=is_default_root,
        cache_entries=cache_entries,
        use_cache=use_cache,
        cache_out=cache_out,
        db_candidates_map=db_candidates_map,
        brain_artifacts=brain_artifacts,
        max_valid_ts=max_valid_ts,
        discover_dbs_fn=discover_conversation_db_candidates,
        discover_brain_fn=discover_brain_artifacts,
        load_meta_fn=load_conversation_metadata,
        extract_all_fn=extract_all_conversations,
    )


def _pipeline_extract_single(
    conv_id: str,
    db_candidates: list[tuple[Path, int, int, int, int]],
    transcript_path: Path | None,
    *,
    need_first_user: bool,
    fallback_meta_ts: int,
    max_valid_ts: int | None = None,
    prev_extracted: Any = None,
    prev_inc_state: dict[str, Any] | None = None,
) -> Any:
    """Honor `collector.sources.collect_native_db_raw` patches while forwarding P2 incremental state."""
    sources_mod = sys.modules.get("collector.sources") or importlib.import_module("collector.sources")
    return _ingest_extract_single(
        conv_id, db_candidates, transcript_path,
        need_first_user=need_first_user, fallback_meta_ts=fallback_meta_ts,
        max_valid_ts=max_valid_ts, collect_native_fn=sources_mod.collect_native_db_raw,
        prev_extracted=prev_extracted, prev_inc_state=prev_inc_state,
    )


def _run_collect_locked(
    root_path: Path,
    out_path: Path,
    is_default_root: bool,
    use_cache: bool,
    t0: float,
    *,
    verbose: bool = False,
) -> dict[str, Any]:
    # Pass raw impl functions when unpatched so orchestrator can detect test monkeypatches cleanly.
    bp_fn = None if build_payload is _orig_build_payload else build_payload
    db_fn = None if build_dashboard_sqlite is _orig_build_sqlite else build_dashboard_sqlite
    sc_fn = None if save_collect_cache is _orig_save_cache else save_collect_cache
    ea_fn = None if extract_all_conversations is _orig_extract_all else extract_all_conversations
    return _impl_run_locked(
        root_path,
        out_path,
        is_default_root,
        use_cache,
        t0,
        verbose=verbose,
        discover_dbs_fn=discover_conversation_db_candidates,
        discover_brain_fn=discover_brain_artifacts,
        load_meta_fn=load_conversation_metadata,
        extract_conv_fn=_pipeline_extract_single,
        extract_all_fn=ea_fn,
        build_payload_fn=bp_fn,
        build_sqlite_fn=db_fn,
        save_cache_fn=sc_fn,
        scratch_dir_fn=managed_scratch_dir,
        publish_snapshot_fn=publish_snapshot,
    )


_orig_build_payload = build_payload
_orig_build_sqlite = build_dashboard_sqlite
_orig_save_cache = save_collect_cache
_orig_extract_all = extract_all_conversations


def run_collect(
    root: str | Path | None = None,
    out: str | Path | None = None,
    verbose: bool = True,
    *,
    use_cache: bool = True,
    lock_timeout_sec: float | None = None,
) -> dict[str, Any]:
    return _impl_run_collect(
        root=root,
        out=out,
        verbose=verbose,
        use_cache=use_cache,
        lock_timeout_sec=lock_timeout_sec,
        expanduser_fn=os.path.expanduser,
        recover_snapshot_fn=recover_interrupted_snapshot,
        run_locked_fn=_run_collect_locked,
        print_summary_fn=print_summary,
        default_out_dir=Path(__file__).resolve().parent.parent / "data",
    )


__all__ = [
    "DB_FILENAME",
    "DEFAULT_COLLECT_LOCK_TIMEOUT_SEC",
    "FULL_COLLECT_LOCK_TIMEOUT_SEC",
    "_SNAPSHOT_FILES",
    "_assemble_conversations",
    "_run_collect_locked",
    "align_subagent_workspaces_with_roots",
    "build_dashboard_sqlite",
    "build_payload",
    "compute_summary_stats",
    "discover_brain_artifacts",
    "discover_conversation_db_candidates",
    "extract_all_conversations",
    "finalize_payload_dict",
    "managed_scratch_dir",
    "percentile_linear",
    "print_summary",
    "publish_snapshot",
    "recover_interrupted_snapshot",
    "run_collect",
    "save_collect_cache",
]
