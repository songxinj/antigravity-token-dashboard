"""Parallel conversation extraction: zero-hydration delta path and full-hydration fallback."""

from __future__ import annotations

import inspect
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from collector.core.records import ExtractedConversation
from collector.ingest.cache_codec import _cache_entry_to_extracted, _extracted_to_cache_entry
from collector.ingest.cache_io import _build_conv_fingerprint
from collector.ingest.discovery import BrainArtifacts, _resolve_transcript_for_conv
from collector.ingest.sources import _extract_single_conversation
from collector.storage.cache_store import CacheIndexSnapshot, ConvIndexRow, load_cache_payloads
from collector.storage.conv_summary import ConvSummary, summarize_extracted_conv


def _supports_incremental_extract(fn: Any) -> bool:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return True
    return "prev_extracted" in params and "prev_inc_state" in params


def _try_hydrate_cached_conv(
    conv_id: str,
    cached: Any,
    fp: list[Any],
    *,
    need_first_user: bool,
    fallback_meta_ts: int,
) -> ExtractedConversation | None:
    if not isinstance(cached, dict) or cached.get("fp") != fp:
        return None
    if cached.get("used_meta_ts") and cached.get("fallback_meta_ts") != fallback_meta_ts:
        return None
    cand = _cache_entry_to_extracted(conv_id, cached)
    if cand is None or (need_first_user and not cand.first_user_checked):
        return None
    return cand


def _dispatch_extraction(
    work_items: list[tuple[Any, ...]],
    *,
    do_extract: Any,
    valid_upper: int,
    pass_inc: bool,
) -> list[tuple[str, list[Any], int, ExtractedConversation]]:
    def _run_one(item: tuple[Any, ...]) -> tuple[str, list[Any], int, ExtractedConversation]:
        cid, db_cands, tr_path, fp, need_first, fb_ts, prev_ext, prev_inc = item
        kw: dict[str, Any] = {
            "need_first_user": need_first, "fallback_meta_ts": fb_ts, "max_valid_ts": valid_upper,
        }
        if pass_inc and prev_ext is not None and prev_inc is not None:
            kw["prev_extracted"] = prev_ext
            kw["prev_inc_state"] = prev_inc
        return cid, fp, fb_ts, do_extract(cid, db_cands, tr_path, **kw)

    max_workers = min(8, os.cpu_count() or 4, len(work_items))
    if max_workers <= 1:
        return [_run_one(it) for it in work_items]
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        return list(executor.map(_run_one, work_items))


def extract_all_conversations(
    root_dir: Path,
    *,
    db_candidates_map: dict[str, list[tuple[Path, int, int, int, int]]],
    brain_artifacts: BrainArtifacts,
    metadata: dict[str, dict[str, Any]],
    existing_cache: dict[str, dict[str, Any]],
    use_cache: bool,
    valid_upper: int,
    extract_conv_fn: Any = None,
    conv_fp_map: dict[str, tuple[Path | None, list[Any]]] | None = None,
) -> tuple[dict[str, ExtractedConversation], dict[str, dict[str, Any]], int, int]:
    """Full-hydration extraction path used by `build_payload` and cold `--full` scans."""
    do_extract = extract_conv_fn or _extract_single_conversation
    transcript_map = brain_artifacts.transcript_map
    all_conv_ids = sorted(conv_fp_map.keys()) if conv_fp_map is not None else sorted(set(db_candidates_map) | set(transcript_map))
    extracted_by_id: dict[str, ExtractedConversation] = {}
    next_cache: dict[str, dict[str, Any]] = {}
    work_items: list[tuple[Any, ...]] = []
    cache_hits = cache_misses = 0

    for cid in all_conv_ids:
        db_cands = db_candidates_map.get(cid, [])
        if conv_fp_map is not None:
            tr_path, fp = conv_fp_map[cid]
        else:
            tr_path = _resolve_transcript_for_conv(cid, db_cands, transcript_map, root_dir, brain_artifacts=brain_artifacts)
            fp = _build_conv_fingerprint(db_cands, tr_path, transcript_stats=brain_artifacts.transcript_stats)
        m = metadata.get(cid) or {}
        need_first = (not m.get("title") and not m.get("preview")) or bool(m.get("swarm_title"))
        fb_ts = int(m.get("last_mod_ts") or 0) if db_cands else 0
        cached = existing_cache.get(cid) if use_cache else None
        hydrated = _try_hydrate_cached_conv(cid, cached, fp, need_first_user=need_first, fallback_meta_ts=fb_ts)
        if hydrated is not None:
            cache_hits += 1
            extracted_by_id[cid] = hydrated
            next_cache[cid] = cached  # type: ignore[assignment]
        else:
            cache_misses += 1
            work_items.append((cid, db_cands, tr_path, fp, need_first, fb_ts, None, None))

    if work_items:
        for cid, fp, fb_ts, ext in _dispatch_extraction(work_items, do_extract=do_extract, valid_upper=valid_upper, pass_inc=False):
            extracted_by_id[cid] = ext
            if ext.cacheable:
                next_cache[cid] = _extracted_to_cache_entry(fp, ext, fallback_meta_ts=fb_ts)
    return extracted_by_id, next_cache, cache_hits, cache_misses


def _restore_prev_inc_state(
    cid: str,
    prev_row: ConvIndexRow | None,
    prev_payloads: dict[str, dict[str, Any]],
) -> tuple[ExtractedConversation | None, dict[str, Any] | None]:
    if prev_row is None or not prev_row.ckpt_json or cid not in prev_payloads:
        return None, None
    try:
        parsed = json.loads(prev_row.ckpt_json)
    except ValueError:
        return None, None
    if not isinstance(parsed, dict):
        return None, None
    prev_ext = _cache_entry_to_extracted(cid, prev_payloads[cid])
    return (prev_ext, parsed) if prev_ext is not None else (None, None)


def _build_delta_work_items(
    miss_specs: list[tuple[str, list[Any], Path | None, list[Any], bool, int, ConvIndexRow | None]],
    *,
    cache_db_path: Path,
    pass_inc: bool,
) -> list[tuple[Any, ...]]:
    prev_payloads: dict[str, dict[str, Any]] = {}
    if pass_inc and miss_specs:
        need_ids = [s[0] for s in miss_specs if s[6] is not None and s[6].ckpt_json]
        if need_ids:
            prev_payloads = load_cache_payloads(cache_db_path, need_ids)

    work_items: list[tuple[Any, ...]] = []
    for cid, db_cands, tr_path, fp, need_first, fb_ts, prev_row in miss_specs:
        prev_ext, prev_inc = _restore_prev_inc_state(cid, prev_row, prev_payloads) if pass_inc else (None, None)
        work_items.append((cid, db_cands, tr_path, fp, need_first, fb_ts, prev_ext, prev_inc))
    return work_items


def extract_delta_conversations(
    *, db_candidates_map: dict[str, list[tuple[Path, int, int, int, int]]],
    metadata: dict[str, dict[str, Any]], conv_fp_map: dict[str, tuple[Path | None, list[Any]]],
    fp_json_map: dict[str, str], cache_snap: CacheIndexSnapshot, cache_db_path: Path,
    valid_upper: int, extract_conv_fn: Any = None,
) -> tuple[dict[str, ExtractedConversation], dict[str, ConvSummary], dict[str, tuple[Any, ...]], dict[str, str], dict[str, ConvIndexRow], int, int]:
    """Extract ONLY cache-miss conversations without hydrating unchanged historical records."""
    do_extract = extract_conv_fn or _extract_single_conversation
    pass_inc = _supports_incremental_extract(do_extract)
    hit_rows: dict[str, ConvIndexRow] = {}
    miss_specs: list[tuple[str, list[Any], Path | None, list[Any], bool, int, ConvIndexRow | None]] = []
    for cid in sorted(conv_fp_map):
        db_cands = db_candidates_map.get(cid, [])
        tr_path, fp = conv_fp_map[cid]
        m = metadata.get(cid) or {}
        need_first = (not m.get("title") and not m.get("preview")) or bool(m.get("swarm_title"))
        fb_ts = int(m.get("last_mod_ts") or 0) if db_cands else 0
        row = cache_snap.rows.get(cid)
        if row is not None and row.fp_json == fp_json_map[cid] and not (row.used_meta_ts and row.fallback_meta_ts != fb_ts) and not (need_first and not row.first_user_checked):
            hit_rows[cid] = row
        else:
            miss_specs.append((cid, db_cands, tr_path, fp, need_first, fb_ts, row))

    dirty_ext: dict[str, ExtractedConversation] = {}
    dirty_sums: dict[str, ConvSummary] = {}
    dirty_idx_meta: dict[str, tuple[Any, ...]] = {}
    dirty_pay: dict[str, str] = {}
    if miss_specs:
        work_items = _build_delta_work_items(miss_specs, cache_db_path=cache_db_path, pass_inc=pass_inc)
        for cid, fp, fb_ts, ext in _dispatch_extraction(work_items, do_extract=do_extract, valid_upper=valid_upper, pass_inc=pass_inc):
            dirty_ext[cid] = ext
            dirty_sums[cid] = summarize_extracted_conv(ext, valid_upper)
            if not ext.cacheable:
                continue
            inc_raw = getattr(ext, "inc_state", None)
            ckpt_str = json.dumps(inc_raw, ensure_ascii=False, separators=(",", ":")) if isinstance(inc_raw, dict) else None
            entry = _extracted_to_cache_entry(fp, ext, fallback_meta_ts=fb_ts)
            dirty_idx_meta[cid] = (fp_json_map[cid], fb_ts, int(ext.used_meta_ts), int(ext.first_user_checked), ext.source_kind, ckpt_str)
            dirty_pay[cid] = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
    return dirty_ext, dirty_sums, dirty_idx_meta, dirty_pay, hit_rows, len(hit_rows), len(miss_specs)
