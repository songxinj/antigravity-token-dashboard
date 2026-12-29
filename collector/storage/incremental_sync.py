"""Fast-path verification, semantic no-op short-circuit, and in-place SQLite incremental sync."""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from collector.core.constants import CACHE_DB_FILENAME, DB_FILENAME
from collector.core.records import log_stderr
from collector.core.sqlite_io import is_dashboard_sqlite_fresh
from collector.ingest.cache_io import _build_outputs_fingerprint
from collector.ingest.discovery import BrainArtifacts
from collector.ingest.summaries_db import load_conversation_metadata
from collector.storage.assembler import assemble_lightweight_conversations, extract_delta_conversations
from collector.storage.cache_migration import build_legacy_migration_rows
from collector.storage.cache_store import CacheIndexSnapshot, apply_cache_delta, update_cache_meta_only
from collector.storage.collect_sync import compute_meta_hash, persist_incremental_cache
from collector.storage.conv_summary import ConvSummary, compute_incremental_data_version, decode_conv_summary
from collector.storage.serializer import compute_summary_stats_from_summaries
from collector.storage.sqlite_incremental import apply_sqlite_incremental, can_incremental_update
from collector.storage.summary_stats import read_speed_percentiles_from_sqlite


def attach_output_paths(
    stats: dict[str, Any], out_path: Path, *, t0: float, data_version: str | None = None,
) -> dict[str, Any]:
    stats["elapsed_ms"] = max(0, int(round((time.perf_counter() - t0) * 1000)))
    stats["db_path"] = str(out_path / DB_FILENAME)
    if data_version is not None:
        stats["data_version"] = data_version
    return stats


def _decode_summaries_map(rows: dict[str, Any]) -> dict[str, ConvSummary] | None:
    out: dict[str, ConvSummary] = {}
    for cid, row in rows.items():
        sm = decode_conv_summary(row.summary_json)
        if sm is None:
            return None
        out[cid] = sm
    return out


def _persist_fast_path_cache(
    cache_snap: CacheIndexSnapshot, out_path: Path, root_path: Path, is_default_root: bool, meta_updates: dict[str, str],
) -> None:
    cache_db = out_path / CACHE_DB_FILENAME
    if not cache_snap.migrated_from_legacy:
        if meta_updates:
            update_cache_meta_only(cache_db, meta_updates)
        return
    try:
        full_meta, upsert_idx, upsert_pay = build_legacy_migration_rows(cache_snap, extra_meta_updates=meta_updates)
        apply_cache_delta(
            cache_db, root_path, is_default_root,
            meta_updates=full_meta, upsert_index=upsert_idx, upsert_payloads=upsert_pay, delete_ids=[], full_replace=True,
        )
    except Exception as exc:
        log_stderr(f"[警告] 落地旧版缓存迁移失败 ({exc})，不影响本次数据输出")


def finish_unchanged(
    *, cache_snap: CacheIndexSnapshot, root_path: Path, out_path: Path, is_default_root: bool,
    verbose: bool, all_count: int, t0: float, extra_meta_updates: dict[str, str],
) -> dict[str, Any]:
    """Return fast unchanged stats when `dashboard.sqlite` is already up to date."""
    stats = dict(cache_snap.last_stats or {})
    stats["cache_hits"], stats["cache_misses"] = all_count, 0
    if verbose and int(stats.get("speed_samples") or 0) > 0 and float(stats.get("p50_speed") or 0.0) == 0.0 and float(stats.get("p90_speed") or 0.0) == 0.0:
        p50, p90 = read_speed_percentiles_from_sqlite(out_path / DB_FILENAME)
        stats["p50_speed"], stats["p90_speed"] = round(p50, 2), round(p90, 2)
    _persist_fast_path_cache(cache_snap, out_path, root_path, is_default_root, extra_meta_updates)
    stats["unchanged"] = True
    return attach_output_paths(stats, out_path, t0=t0)


def try_fast_path(
    *, cache_snap: CacheIndexSnapshot, root_path: Path, out_path: Path, is_default_root: bool,
    brain_artifacts: BrainArtifacts, fp_json_map: dict[str, str], current_meta_fp: list[Any],
    verbose: bool = False, t0: float, load_meta_fn: Any = None,
) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]] | None, dict[str, Any]]:
    """Attempt 0-write fast-path or metadata semantic no-op short-circuit."""
    if not (cache_snap.valid and cache_snap.rows and cache_snap.meta_fp is not None and cache_snap.db_fp is not None):
        return None, None, {}
    if not isinstance(cache_snap.last_stats, dict) or brain_artifacts.swarm_read_failed:
        return None, None, {}
    db_fp_cur = _build_outputs_fingerprint(out_path)
    exp_ver = str(cache_snap.last_stats.get("data_version") or "") or None
    if db_fp_cur != cache_snap.db_fp or not is_dashboard_sqlite_fresh(out_path / DB_FILENAME, expected_data_version=exp_ver):
        return None, None, {}
    if len(fp_json_map) != len(cache_snap.rows):
        return None, None, {}
    if not all((row := cache_snap.rows.get(cid)) is not None and row.fp_json == fpj for cid, fpj in fp_json_map.items()):
        return None, None, {}

    if current_meta_fp == cache_snap.meta_fp:
        res = finish_unchanged(
            cache_snap=cache_snap, root_path=root_path, out_path=out_path, is_default_root=is_default_root,
            verbose=verbose, all_count=len(fp_json_map), t0=t0, extra_meta_updates={},
        )
        return res, None, {}

    meta_status: dict[str, Any] = {}
    metadata = (load_meta_fn or load_conversation_metadata)(
        root_path, is_default_root=is_default_root,
        swarm_titles=brain_artifacts.swarm_titles, meta_status_out=meta_status,
    )
    meta_hash = compute_meta_hash(metadata)
    if bool(meta_status.get("ok", True)) and cache_snap.meta_content_hash and meta_hash == cache_snap.meta_content_hash:
        res = finish_unchanged(
            cache_snap=cache_snap, root_path=root_path, out_path=out_path, is_default_root=is_default_root,
            verbose=verbose, all_count=len(fp_json_map), t0=t0,
            extra_meta_updates={"meta_fp": json.dumps(current_meta_fp, ensure_ascii=False, separators=(",", ":"))},
        )
        return res, metadata, meta_status
    return None, metadata, meta_status


def _try_semantic_noop(
    *, cache_snap: CacheIndexSnapshot, root_path: Path, out_path: Path, is_default_root: bool,
    verbose: bool, all_count: int, t0: float, misses: int, hit_count: int,
    meta_ok: bool, swarm_failed: bool, content_ver: str, current_meta_fp: list[Any], meta_hash: str,
) -> dict[str, Any] | None:
    db_fp_cur = _build_outputs_fingerprint(out_path)
    if not (
        misses == 0 and hit_count == len(cache_snap.rows) and meta_ok and not swarm_failed
        and cache_snap.db_fp == db_fp_cur and cache_snap.content_version == content_ver
        and isinstance(cache_snap.last_stats, dict)
    ):
        return None
    exp_ver = str(cache_snap.last_stats.get("data_version") or "") or None
    if not is_dashboard_sqlite_fresh(out_path / DB_FILENAME, expected_data_version=exp_ver):
        return None
    return finish_unchanged(
        cache_snap=cache_snap, root_path=root_path, out_path=out_path, is_default_root=is_default_root,
        verbose=verbose, all_count=all_count, t0=t0,
        extra_meta_updates={
            "meta_fp": json.dumps(current_meta_fp, ensure_ascii=False, separators=(",", ":")),
            "meta_content_hash": meta_hash,
        },
    )


def _finalize_incremental_stats_and_cache(
    *, root_path: Path, out_path: Path, is_default_root: bool, verbose: bool,
    t0: float, gen_at: str, content_ver: str, meta_ok: bool, meta_hash: str,
    conv_dicts: list[dict[str, Any]], summaries: dict[str, ConvSummary], model_totals: dict[str, list[int]],
    cache_snap: CacheIndexSnapshot, all_count: int, swarm_failed: bool, hits: int, misses: int,
    dirty_idx: dict[str, tuple[Any, ...]], dirty_sums: dict[str, ConvSummary], dirty_pay: dict[str, str],
    hit_ids: set[str], current_meta_fp: list[Any], next_swarm: dict[str, list[Any]],
    wal_active: list[str], do_save_cache: Any,
) -> dict[str, Any]:
    elapsed_ms = max(0, int(round((time.perf_counter() - t0) * 1000)))
    stats = compute_summary_stats_from_summaries(
        generated_at=gen_at, root=str(root_path), conv_dicts=conv_dicts, summaries_by_id=summaries,
        model_stats=model_totals, db_path=out_path / DB_FILENAME, cache_hits=hits,
        cache_misses=misses, elapsed_ms=elapsed_ms, include_percentiles=verbose,
    )
    attach_output_paths(stats, out_path, t0=t0, data_version=content_ver)
    persist_incremental_cache(
        out_path=out_path, root_path=root_path, is_default_root=is_default_root,
        cache_snap=cache_snap, all_ids_count=all_count, metadata_ok=meta_ok, swarm_read_failed=swarm_failed,
        cache_misses=misses, dirty_index_meta=dirty_idx, dirty_summaries=dirty_sums,
        dirty_payload_json=dirty_pay, hit_ids=hit_ids, current_meta_fp=current_meta_fp,
        meta_content_hash=meta_hash, content_version=content_ver, next_swarm_cache=next_swarm,
        wal_active_ids=wal_active, stats=stats, save_cache_fn=do_save_cache,
    )
    return stats


def _load_meta_if_needed(
    root_path: Path, is_default_root: bool, brain_artifacts: BrainArtifacts,
    preloaded_meta: dict[str, dict[str, Any]] | None, preloaded_meta_status: dict[str, Any], load_meta_fn: Any,
) -> tuple[dict[str, dict[str, Any]], bool, str]:
    if preloaded_meta is not None:
        return preloaded_meta, bool(preloaded_meta_status.get("ok", True)), compute_meta_hash(preloaded_meta)
    meta_status: dict[str, Any] = {}
    metadata = (load_meta_fn or load_conversation_metadata)(
        root_path, is_default_root=is_default_root, swarm_titles=brain_artifacts.swarm_titles, meta_status_out=meta_status,
    )
    return metadata, bool(meta_status.get("ok", True)), compute_meta_hash(metadata)


def _build_inc_meta_info(content_ver: str, root_path: Path, t0: float) -> tuple[int, str, dict[str, str]]:
    collect_ms = max(0, int(round((time.perf_counter() - t0) * 1000)))
    gen_at = datetime.now().astimezone().isoformat(timespec="seconds")
    info = {
        "data_version": content_ver, "content_version": content_ver,
        "generated_at": gen_at, "root": str(root_path), "last_sync_ms": str(collect_ms),
    }
    return collect_ms, gen_at, info


def _try_apply_sqlite_upsert(
    *,
    out_path: Path,
    root_path: Path,
    t0: float,
    valid_upper: int,
    cache_snap: CacheIndexSnapshot,
    conv_fp_map: dict[str, Any],
    conv_dicts: list[dict[str, Any]],
    tree: dict[str, Any],
    summaries: dict[str, ConvSummary],
    dirty_ext: dict[str, Any],
    content_ver: str,
) -> str | None:
    deleted_cnt = sum(1 for cid in cache_snap.rows if cid not in conv_fp_map)
    exp_ver = str((cache_snap.last_stats or {}).get("data_version") or "") or None
    if not can_incremental_update(
        out_path / DB_FILENAME,
        use_cache=True,
        delta_count=len(dirty_ext) + deleted_cnt,
        total_convs=len(conv_dicts),
        expected_root=str(root_path),
        expected_data_version=exp_ver,
        expected_content_version=cache_snap.content_version,
        expected_db_fp=cache_snap.db_fp,
        actual_db_fp=_build_outputs_fingerprint(out_path),
    ):
        return None
    _collect_ms, gen_at, meta_info = _build_inc_meta_info(content_ver, root_path, t0)
    try:
        applied = apply_sqlite_incremental(
            out_path / DB_FILENAME, conv_dicts=conv_dicts, tree=tree,
            summaries_by_id=summaries, dirty_extracted=dirty_ext,
            valid_upper=valid_upper, meta_info=meta_info,
        )
    except (sqlite3.Error, OSError) as exc:
        log_stderr(f"[警告] 增量更新 dashboard.sqlite 失败，降级全量重建 ({exc})")
        return None
    return gen_at if applied else None


def try_incremental_pipeline(
    *, root_path: Path, out_path: Path, is_default_root: bool, verbose: bool,
    t0: float, valid_upper: int, cache_snap: CacheIndexSnapshot, db_candidates_map: dict[str, Any],
    brain_artifacts: BrainArtifacts, conv_fp_map: dict[str, tuple[Path | None, list[Any]]],
    fp_json_map: dict[str, str], wal_active: list[str], current_meta_fp: list[Any],
    next_swarm_cache: dict[str, list[Any]], preloaded_meta: dict[str, dict[str, Any]] | None,
    preloaded_meta_status: dict[str, Any], do_save_cache: Any,
    load_meta_fn: Any = None, extract_conv_fn: Any = None,
) -> dict[str, Any] | None:
    """Run zero-hydration delta extraction, lightweight tree assembly, and in-place SQLite UPSERT."""
    metadata, meta_ok, meta_hash = _load_meta_if_needed(
        root_path, is_default_root, brain_artifacts, preloaded_meta, preloaded_meta_status, load_meta_fn,
    )
    dirty_ext, dirty_sums, dirty_idx, dirty_pay, hit_rows, hits, misses = extract_delta_conversations(
        db_candidates_map=db_candidates_map, metadata=metadata, conv_fp_map=conv_fp_map, fp_json_map=fp_json_map,
        cache_snap=cache_snap, cache_db_path=out_path / CACHE_DB_FILENAME, valid_upper=valid_upper, extract_conv_fn=extract_conv_fn,
    )
    hit_sums = _decode_summaries_map(hit_rows)
    if hit_sums is None:
        return None
    summaries: dict[str, ConvSummary] = {**hit_sums, **dirty_sums}
    conv_dicts, tree, model_totals = assemble_lightweight_conversations(
        root_path, summaries_by_id=summaries, metadata=metadata, db_candidates_map=db_candidates_map, brain_artifacts=brain_artifacts,
    )
    content_ver = compute_incremental_data_version(conv_dicts, summaries, str(root_path))
    noop = _try_semantic_noop(
        cache_snap=cache_snap, root_path=root_path, out_path=out_path, is_default_root=is_default_root,
        verbose=verbose, all_count=len(conv_fp_map), t0=t0, misses=misses,
        hit_count=len(hit_rows), meta_ok=meta_ok, swarm_failed=brain_artifacts.swarm_read_failed,
        content_ver=content_ver, current_meta_fp=current_meta_fp, meta_hash=meta_hash,
    )
    if noop is not None:
        return noop
    gen_at = _try_apply_sqlite_upsert(
        out_path=out_path, root_path=root_path, t0=t0, valid_upper=valid_upper,
        cache_snap=cache_snap, conv_fp_map=conv_fp_map, conv_dicts=conv_dicts,
        tree=tree, summaries=summaries, dirty_ext=dirty_ext, content_ver=content_ver,
    )
    if gen_at is None:
        return None
    return _finalize_incremental_stats_and_cache(
        root_path=root_path, out_path=out_path, is_default_root=is_default_root, verbose=verbose,
        t0=t0, gen_at=gen_at, content_ver=content_ver, meta_ok=meta_ok, meta_hash=meta_hash, conv_dicts=conv_dicts,
        summaries=summaries, model_totals=model_totals, cache_snap=cache_snap, all_count=len(conv_fp_map),
        swarm_failed=brain_artifacts.swarm_read_failed, hits=hits, misses=misses, dirty_idx=dirty_idx, dirty_sums=dirty_sums,
        dirty_pay=dirty_pay, hit_ids=set(hit_rows), current_meta_fp=current_meta_fp, next_swarm=next_swarm_cache, wal_active=wal_active, do_save_cache=do_save_cache,
    )
