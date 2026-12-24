"""Parallel source discovery, single-pass fingerprinting, and delta SQLite cache persistence."""

from __future__ import annotations

import inspect
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from collector.core.constants import CACHE_DB_FILENAME
from collector.core.records import log_stderr
from collector.ingest import discovery as discovery_mod
from collector.ingest import summaries_db as summaries_mod
from collector.ingest.cache_codec import _cache_entry_to_extracted
from collector.ingest.cache_io import (
    _build_conv_fingerprint,
    _build_metadata_fingerprint,
    _build_outputs_fingerprint,
    save_collect_cache,
)
from collector.ingest.discovery import BrainArtifacts, _resolve_transcript_for_conv
from collector.storage.cache_store import CacheIndexSnapshot, apply_cache_delta
from collector.storage.conv_summary import (
    ConvSummary,
    encode_conv_summary,
    fallback_metadata_content_hash,
    summarize_extracted_conv,
)


def call_with_supported_kwargs(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Invoke `fn` passing only optional kwargs it declares (safe for legacy test mocks)."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return fn(*args, **kwargs)
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return fn(*args, **kwargs)
    return fn(*args, **{k: v for k, v in kwargs.items() if k in params})


def compute_meta_hash(metadata: dict[str, dict[str, Any]]) -> str:
    fn = getattr(summaries_mod, "compute_metadata_content_hash", None)
    return str(fn(metadata)) if callable(fn) else fallback_metadata_content_hash(metadata)


def build_conv_fp_maps(
    root_dir: Path,
    db_candidates_map: dict[str, list[tuple[Path, int, int, int, int]]],
    brain_artifacts: BrainArtifacts,
) -> tuple[dict[str, tuple[Path | None, list[Any]]], dict[str, str], list[str]]:
    """Build `(conv_fp_map, fp_json_map, wal_active_ids)` once for reuse across fast-path & extract."""
    fast_builder = getattr(discovery_mod, "build_all_conv_fingerprints", None)
    if callable(fast_builder):
        conv_fp_map: dict[str, tuple[Path | None, list[Any]]] = fast_builder(root_dir, db_candidates_map, brain_artifacts)
    else:
        tr_map = brain_artifacts.transcript_map
        conv_fp_map = {}
        for cid in sorted(set(db_candidates_map) | set(tr_map)):
            db_cands = db_candidates_map.get(cid, [])
            tr_path = _resolve_transcript_for_conv(cid, db_cands, tr_map, root_dir, brain_artifacts=brain_artifacts)
            conv_fp_map[cid] = (tr_path, _build_conv_fingerprint(db_cands, tr_path, transcript_stats=brain_artifacts.transcript_stats))

    fp_json_map: dict[str, str] = {}
    wal_active: list[str] = []
    for cid, (_, fp) in conv_fp_map.items():
        fp_json_map[cid] = json.dumps(fp, ensure_ascii=False, separators=(",", ":"))
        db_fp = fp[0] if isinstance(fp, list) and fp else ()
        if any(isinstance(item, list) and len(item) >= 5 and int(item[4] or 0) > 0 for item in db_fp):
            wal_active.append(cid)
    return conv_fp_map, fp_json_map, wal_active


def run_parallel_discovery(
    root_path: Path,
    is_default_root: bool,
    *,
    use_cache: bool,
    cache_snap: CacheIndexSnapshot,
    discover_dbs_fn: Any,
    discover_brain_fn: Any,
) -> tuple[dict[str, list[tuple[Path, int, int, int, int]]], BrainArtifacts, dict[str, list[Any]], dict[str, tuple[Path | None, list[Any]]], dict[str, str], list[str], list[Any]]:
    """Run conversation DB discovery & brain discovery concurrently, then probe changed swarm dirs."""
    next_swarm_cache: dict[str, list[Any]] = {}
    prev_wal = set(cache_snap.wal_active_ids) if (use_cache and cache_snap.valid) else None
    prev_known = set(cache_snap.rows.keys()) if (use_cache and cache_snap.valid) else None

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_db = pool.submit(call_with_supported_kwargs, discover_dbs_fn, root_path, is_default_root, prev_wal_active_ids=prev_wal)
        fut_brain = pool.submit(
            call_with_supported_kwargs, discover_brain_fn, root_path, is_default_root,
            prev_swarm_cache=cache_snap.swarm_cache if use_cache else None,
            swarm_cache_out=next_swarm_cache, prev_known_ids=prev_known,
        )
        db_candidates_map = fut_db.result()
        brain_artifacts = fut_brain.result()

    conv_fp_map, fp_json_map, wal_active = build_conv_fp_maps(root_path, db_candidates_map, brain_artifacts)
    probe_fn = getattr(discovery_mod, "probe_missing_swarm_titles", None)
    if callable(probe_fn) and prev_known is not None:
        changed_ids = {cid for cid, fpj in fp_json_map.items() if (cid not in cache_snap.rows) or (cache_snap.rows[cid].fp_json != fpj)}
        if changed_ids:
            updated = call_with_supported_kwargs(
                probe_fn, brain_artifacts, changed_ids,
                root_dir=root_path, is_default_root=is_default_root,
                prev_swarm_cache=cache_snap.swarm_cache if use_cache else None, swarm_cache_out=next_swarm_cache,
            )
            if isinstance(updated, BrainArtifacts):
                brain_artifacts = updated

    current_meta_fp = _build_metadata_fingerprint(root_path, is_default_root, brain_artifacts.members_fp)
    return db_candidates_map, brain_artifacts, next_swarm_cache, conv_fp_map, fp_json_map, wal_active, current_meta_fp


def _resolve_cache_meta_state(
    out_path: Path,
    *,
    can_fast: bool,
    current_meta_fp: list[Any],
    meta_content_hash: str | None,
    content_version: str | None,
    next_swarm_cache: dict[str, list[Any]],
    wal_active_ids: list[str],
    stats: dict[str, Any],
) -> tuple[list[Any] | None, list[int] | None, dict[str, str]]:
    db_fp_cur = _build_outputs_fingerprint(out_path)
    new_meta_fp = current_meta_fp if can_fast else None
    new_db_fp = db_fp_cur if can_fast else None
    dumps = lambda obj: json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    meta_updates = {
        "meta_fp": dumps(new_meta_fp),
        "meta_content_hash": (meta_content_hash or "") if can_fast else "",
        "db_fp": dumps(new_db_fp),
        "content_version": (content_version or "") if can_fast else "",
        "last_stats": dumps(stats if can_fast else None),
        "swarm_cache": dumps(next_swarm_cache),
        "wal_active_ids": dumps(sorted(wal_active_ids)),
    }
    return new_meta_fp, new_db_fp, meta_updates


def _is_cache_unchanged(
    cache_snap: CacheIndexSnapshot,
    *,
    cache_misses: int,
    has_row_changes: bool,
    new_meta_fp: list[Any] | None,
    new_db_fp: list[int] | None,
    next_swarm_cache: dict[str, list[Any]],
) -> bool:
    return (
        cache_misses == 0
        and cache_snap.valid
        and not cache_snap.migrated_from_legacy
        and not has_row_changes
        and new_meta_fp == cache_snap.meta_fp
        and new_db_fp == cache_snap.db_fp
        and next_swarm_cache == cache_snap.swarm_cache
    )


def _build_delta_upsert_rows(
    cache_snap: CacheIndexSnapshot,
    hit_ids: set[str],
    dirty_index_meta: dict[str, tuple[Any, ...]],
    dirty_summaries: dict[str, ConvSummary],
    dirty_payload_json: dict[str, str],
    *,
    full_replace: bool,
) -> tuple[list[tuple[str, str, int, int, int, str, str, str | None]], list[tuple[str, str]]]:
    upsert_idx: list[tuple[str, str, int, int, int, str, str, str | None]] = []
    upsert_pay: list[tuple[str, str]] = []
    if full_replace and cache_snap.migrated_from_legacy:
        for cid in hit_ids:
            r = cache_snap.rows[cid]
            upsert_idx.append((cid, r.fp_json, r.fallback_meta_ts, int(r.used_meta_ts), int(r.first_user_checked), r.source_kind, r.summary_json, r.ckpt_json))
            if cache_snap.legacy_payloads and cid in cache_snap.legacy_payloads:
                upsert_pay.append((cid, cache_snap.legacy_payloads[cid]))
    for cid, (fp_j, fb_ts, u_mts, fu_chk, skind, ckpt_j) in dirty_index_meta.items():
        upsert_idx.append((cid, fp_j, fb_ts, u_mts, fu_chk, skind, encode_conv_summary(dirty_summaries[cid]), ckpt_j))
        upsert_pay.append((cid, dirty_payload_json[cid]))
    return upsert_idx, upsert_pay


def _build_full_upsert_rows(
    next_entries: dict[str, dict[str, Any]],
    ckpts: dict[str, Any],
    valid_upper: int,
) -> tuple[list[tuple[str, str, int, int, int, str, str, str | None]], list[tuple[str, str]]]:
    upsert_idx: list[tuple[str, str, int, int, int, str, str, str | None]] = []
    upsert_pay: list[tuple[str, str]] = []
    for cid, entry in next_entries.items():
        ext = _cache_entry_to_extracted(cid, entry)
        if ext is None:
            continue
        fp_j = json.dumps(entry.get("fp"), ensure_ascii=False, separators=(",", ":"))
        sm_j = encode_conv_summary(summarize_extracted_conv(ext, valid_upper))
        ckpt_v = ckpts.get(cid)
        ckpt_j = json.dumps(ckpt_v, ensure_ascii=False, separators=(",", ":")) if isinstance(ckpt_v, dict) else None
        upsert_idx.append((cid, fp_j, int(entry.get("fallback_meta_ts") or 0), int(bool(entry.get("used_meta_ts"))), int(bool(entry.get("first_user_checked"))), str(entry.get("source_kind") or "empty"), sm_j, ckpt_j))
        upsert_pay.append((cid, json.dumps(entry, ensure_ascii=False, separators=(",", ":"))))
    return upsert_idx, upsert_pay


def persist_incremental_cache(
    *, out_path: Path, root_path: Path, is_default_root: bool,
    cache_snap: CacheIndexSnapshot, all_ids_count: int, metadata_ok: bool, swarm_read_failed: bool,
    cache_misses: int, dirty_index_meta: dict[str, tuple[Any, ...]], dirty_summaries: dict[str, ConvSummary],
    dirty_payload_json: dict[str, str], hit_ids: set[str], current_meta_fp: list[Any],
    meta_content_hash: str | None, content_version: str | None, next_swarm_cache: dict[str, list[Any]],
    wal_active_ids: list[str], stats: dict[str, Any], save_cache_fn: Any,
) -> None:
    """Persist only delta conversations into `.collect_cache.sqlite`."""
    try:
        can_fast = bool(metadata_ok) and (not swarm_read_failed) and (len(hit_ids) + len(dirty_index_meta) == all_ids_count)
        new_mfp, new_dfp, meta_updates = _resolve_cache_meta_state(
            out_path, can_fast=can_fast, current_meta_fp=current_meta_fp,
            meta_content_hash=meta_content_hash, content_version=content_version,
            next_swarm_cache=next_swarm_cache, wal_active_ids=wal_active_ids, stats=stats,
        )
        # O(N) 零拷贝集合差集判定，避免循环内反复构建临时并集
        delete_ids = [cid for cid in cache_snap.rows if cid not in hit_ids and cid not in dirty_index_meta]
        if _is_cache_unchanged(cache_snap, cache_misses=cache_misses, has_row_changes=bool(delete_ids or dirty_index_meta), new_meta_fp=new_mfp, new_db_fp=new_dfp, next_swarm_cache=next_swarm_cache):
            return
        cache_db = out_path / CACHE_DB_FILENAME
        if save_cache_fn is not None and save_cache_fn is not save_collect_cache:
            save_cache_fn(cache_db, root_path, is_default_root, {}, meta_fp=new_mfp, outputs_fp=new_dfp, last_stats=(stats if can_fast else None), swarm_cache=next_swarm_cache)
            return
        full_replace = (not cache_snap.valid) or cache_snap.migrated_from_legacy
        upsert_idx, upsert_pay = _build_delta_upsert_rows(cache_snap, hit_ids, dirty_index_meta, dirty_summaries, dirty_payload_json, full_replace=full_replace)
        apply_cache_delta(cache_db, root_path, is_default_root, meta_updates=meta_updates, upsert_index=upsert_idx, upsert_payloads=upsert_pay, delete_ids=delete_ids, full_replace=full_replace)
    except Exception as exc:
        log_stderr(f"[警告] 写入增量缓存失败 ({exc})，不影响本次数据输出")


def persist_full_entries_cache(
    *, out_path: Path, root_path: Path, is_default_root: bool,
    cache_out: dict[str, Any], cache_snap: CacheIndexSnapshot, all_ids_count: int, swarm_read_failed: bool,
    current_meta_fp: list[Any], meta_content_hash: str | None, content_version: str | None,
    next_swarm_cache: dict[str, list[Any]], wal_active_ids: list[str], valid_upper: int,
    stats: dict[str, Any], save_cache_fn: Any,
) -> None:
    """Persist full `build_payload` cache entries into `.collect_cache.sqlite`."""
    next_entries = cache_out.get("entries")
    if not isinstance(next_entries, dict):
        return
    try:
        can_fast = bool(cache_out.get("metadata_ok", True)) and (not swarm_read_failed) and (len(next_entries) == all_ids_count)
        new_mfp, new_dfp, meta_updates = _resolve_cache_meta_state(
            out_path, can_fast=can_fast, current_meta_fp=current_meta_fp,
            meta_content_hash=meta_content_hash, content_version=content_version,
            next_swarm_cache=next_swarm_cache, wal_active_ids=wal_active_ids, stats=stats,
        )
        if _is_cache_unchanged(cache_snap, cache_misses=int(cache_out.get("misses", 0)), has_row_changes=(set(next_entries) != set(cache_snap.rows)), new_meta_fp=new_mfp, new_db_fp=new_dfp, next_swarm_cache=next_swarm_cache):
            return
        cache_db = out_path / CACHE_DB_FILENAME
        if save_cache_fn is not None and save_cache_fn is not save_collect_cache:
            save_cache_fn(cache_db, root_path, is_default_root, next_entries, meta_fp=new_mfp, outputs_fp=new_dfp, last_stats=(stats if can_fast else None), swarm_cache=next_swarm_cache)
            return
        ckpts = cache_out.get("ckpts") if isinstance(cache_out.get("ckpts"), dict) else {}
        upsert_idx, upsert_pay = _build_full_upsert_rows(next_entries, ckpts, valid_upper)
        apply_cache_delta(cache_db, root_path, is_default_root, meta_updates=meta_updates, upsert_index=upsert_idx, upsert_payloads=upsert_pay, delete_ids=[], full_replace=True)
    except Exception as exc:
        log_stderr(f"[警告] 写入增量缓存失败 ({exc})，不影响本次数据输出")
