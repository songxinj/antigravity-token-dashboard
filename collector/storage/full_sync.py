"""Cold / `--full` / bulk-delta full-rebuild pipeline helpers."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from collector.core.constants import CACHE_DB_FILENAME, DB_FILENAME
from collector.ingest.discovery import BrainArtifacts
from collector.storage.cache_store import load_cache_payloads
from collector.storage.collect_sync import compute_meta_hash, persist_full_entries_cache
from collector.storage.conv_summary import compute_incremental_data_version, summarize_extracted_conv
from collector.storage.incremental_sync import attach_output_paths
from collector.storage.serializer import compute_summary_stats
from collector.storage.snapshot import _SNAPSHOT_FILES
from collector.storage.sqlite_store import build_dashboard_sqlite


def record_build_cache_out(
    cache_out: dict[str, Any],
    *,
    hits: int,
    misses: int,
    next_cache: dict[str, dict[str, Any]],
    meta_status: dict[str, Any],
    metadata: dict[str, dict[str, Any]],
    tree: dict[str, Any],
    extracted_by_id: dict[str, Any],
    payload: dict[str, Any],
    root_dir: Path,
    valid_upper: int,
) -> None:
    cache_out["hits"], cache_out["misses"], cache_out["entries"] = hits, misses, next_cache
    cache_out["metadata_ok"] = bool(meta_status.get("ok", True))
    cache_out["meta_content_hash"] = compute_meta_hash(metadata)
    cache_out["tree"] = tree
    cache_out["ckpts"] = {
        cid: inc for cid, ext in extracted_by_id.items()
        if isinstance((inc := getattr(ext, "inc_state", None)), dict)
    }
    sums = {cid: summarize_extracted_conv(ext, valid_upper) for cid, ext in extracted_by_id.items()}
    cache_out["content_version"] = compute_incremental_data_version(payload["conversations"], sums, str(root_dir))


def stage_full_artifacts(
    out_path: Path,
    payload: dict[str, Any],
    *,
    valid_upper: int,
    collect_elapsed_ms: int,
    precomputed_tree: dict[str, Any] | None,
    content_version: str | None,
    do_scratch: Any,
    do_build_sqlite: Any,
    do_publish: Any,
) -> str:
    """Stage full SQLite in scratch dir and publish atomically."""
    with do_scratch(out_path) as scratch:
        incoming = scratch / "snapshot" / "incoming"
        incoming.mkdir(parents=True, exist_ok=True)
        build_kw: dict[str, Any] = dict(
            data_version=content_version, max_valid_ts=valid_upper, collect_elapsed_ms=collect_elapsed_ms,
        )
        if do_build_sqlite is build_dashboard_sqlite:
            build_kw["precomputed_tree"] = precomputed_tree
            build_kw["content_version"] = content_version
        data_version = do_build_sqlite(incoming / DB_FILENAME, payload, **build_kw)
        do_publish(out_path, incoming, snapshot_files=_SNAPSHOT_FILES)
    return str(data_version)


def _load_fallback_cache_entries(out_path: Path, use_cache: bool, cache_snap: Any) -> dict[str, dict[str, Any]]:
    if not (use_cache and cache_snap.valid):
        return {}
    if cache_snap.migrated_from_legacy and cache_snap.legacy_payloads:
        return {cid: json.loads(pj) for cid, pj in cache_snap.legacy_payloads.items()}
    return load_cache_payloads(out_path / CACHE_DB_FILENAME, list(cache_snap.rows))


def run_full_fallback(
    *, root_path: Path, out_path: Path, is_default_root: bool, use_cache: bool,
    verbose: bool, t0: float, valid_upper: int, cache_snap: Any, db_cands: dict[str, Any],
    brain_art: BrainArtifacts, conv_fp_map: dict[str, tuple[Path | None, list[Any]]],
    wal_active: list[str], cur_meta_fp: list[Any], next_swarm: dict[str, list[Any]],
    bp_fn: Any, is_default_bp: bool, do_scratch: Any, do_build_db: Any,
    do_publish: Any, do_save_cache: Any, load_meta_fn: Any = None,
    extract_all_fn: Any = None, extract_conv_fn: Any = None,
) -> dict[str, Any]:
    """Execute full `build_payload` -> full SQLite build -> cache persistence."""
    cache_out: dict[str, Any] = {}
    bp_kw: dict[str, Any] = dict(
        is_default_root=is_default_root, cache_entries=_load_fallback_cache_entries(out_path, use_cache, cache_snap),
        use_cache=use_cache, cache_out=cache_out, db_candidates_map=db_cands,
        brain_artifacts=brain_art, max_valid_ts=valid_upper,
    )
    if is_default_bp:
        bp_kw["conv_fp_map"] = conv_fp_map
        if load_meta_fn is not None:
            bp_kw["load_meta_fn"] = load_meta_fn
        if extract_all_fn is not None:
            bp_kw["extract_all_fn"] = extract_all_fn
        if extract_conv_fn is not None:
            bp_kw["extract_conv_fn"] = extract_conv_fn
    payload, model_stats = bp_fn(root_path, **bp_kw)
    collect_ms = max(0, int(round((time.perf_counter() - t0) * 1000)))
    payload["summary"] = {"collect_elapsed_ms": collect_ms}
    data_version = stage_full_artifacts(
        out_path, payload, valid_upper=valid_upper,
        collect_elapsed_ms=collect_ms, precomputed_tree=cache_out.get("tree"),
        content_version=cache_out.get("content_version"), do_scratch=do_scratch,
        do_build_sqlite=do_build_db, do_publish=do_publish,
    )
    elapsed_ms = max(0, int(round((time.perf_counter() - t0) * 1000)))
    stats = compute_summary_stats(
        payload, model_stats, cache_hits=int(cache_out.get("hits", 0)),
        cache_misses=int(cache_out.get("misses", 0)), elapsed_ms=elapsed_ms,
        unchanged=False, include_percentiles=verbose,
    )
    attach_output_paths(stats, out_path, t0=t0, data_version=data_version)
    persist_full_entries_cache(
        out_path=out_path, root_path=root_path, is_default_root=is_default_root,
        cache_out=cache_out, cache_snap=cache_snap, all_ids_count=len(conv_fp_map),
        swarm_read_failed=brain_art.swarm_read_failed, current_meta_fp=cur_meta_fp,
        meta_content_hash=cache_out.get("meta_content_hash"), content_version=cache_out.get("content_version"),
        next_swarm_cache=next_swarm, wal_active_ids=wal_active, valid_upper=valid_upper,
        stats=stats, save_cache_fn=do_save_cache,
    )
    return stats
