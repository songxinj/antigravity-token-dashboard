"""Payload orchestration (`build_payload`) and locked incremental/atomic collection (`run_collect`)."""

from __future__ import annotations

import os
import stat
import time
from pathlib import Path
from typing import Any

from collector.core.constants import (
    DB_FILENAME,
    DEFAULT_COLLECT_LOCK_TIMEOUT_SEC,
    FULL_COLLECT_LOCK_TIMEOUT_SEC,
)
from collector.core.locks import interprocess_file_lock
from collector.core.records import ModelTotals, is_valid_record_ts, max_valid_epoch_sec
from collector.ingest.cache_io import save_collect_cache
from collector.ingest.discovery import BrainArtifacts, discover_brain_artifacts, discover_conversation_db_candidates
from collector.ingest.summaries_db import load_conversation_metadata
from collector.ingest.uris import iter_source_roots
from collector.storage.assembler import _assemble_conversations, extract_all_conversations
from collector.storage.cache_store import empty_cache_snapshot, load_cache_index
from collector.storage.collect_sync import call_with_supported_kwargs, run_parallel_discovery
from collector.storage.full_sync import record_build_cache_out, run_full_fallback
from collector.storage.incremental_sync import try_fast_path, try_incremental_pipeline
from collector.storage.serializer import finalize_payload_with_tree, print_summary
from collector.storage.snapshot import managed_scratch_dir, publish_snapshot, recover_interrupted_snapshot
from collector.storage.sqlite_store import build_dashboard_sqlite


def build_payload(
    root_dir: Path, is_default_root: bool = True, *,
    cache_entries: dict[str, dict[str, Any]] | None = None, use_cache: bool = True,
    cache_out: dict[str, Any] | None = None, db_candidates_map: dict[str, list[tuple[Path, int, int, int, int]]] | None = None,
    brain_artifacts: BrainArtifacts | None = None, max_valid_ts: int | None = None,
    discover_dbs_fn: Any = None, discover_brain_fn: Any = None, load_meta_fn: Any = None,
    extract_all_fn: Any = None, extract_conv_fn: Any = None, conv_fp_map: dict[str, tuple[Path | None, list[Any]]] | None = None,
) -> tuple[dict[str, Any], dict[str, ModelTotals]]:
    """Scan native conversation DBs + transcript fallbacks and assemble a complete payload."""
    valid_upper = max_valid_epoch_sec() if max_valid_ts is None else max_valid_ts
    db_map = db_candidates_map if db_candidates_map is not None else (discover_dbs_fn or discover_conversation_db_candidates)(root_dir, is_default_root)
    brain_art = brain_artifacts if brain_artifacts is not None else (discover_brain_fn or discover_brain_artifacts)(root_dir, is_default_root)
    meta_status: dict[str, Any] = {}
    metadata = (load_meta_fn or load_conversation_metadata)(
        root_dir, is_default_root=is_default_root, swarm_titles=brain_art.swarm_titles, meta_status_out=meta_status,
    )
    do_extract = extract_all_fn or extract_all_conversations
    ext_kw: dict[str, Any] = dict(
        db_candidates_map=db_map, brain_artifacts=brain_art, metadata=metadata,
        existing_cache=cache_entries if (use_cache and cache_entries is not None) else {},
        use_cache=use_cache, valid_upper=valid_upper,
    )
    if do_extract is extract_all_conversations:
        if conv_fp_map is not None:
            ext_kw["conv_fp_map"] = conv_fp_map
        if extract_conv_fn is not None:
            ext_kw["extract_conv_fn"] = extract_conv_fn
    extracted, next_cache, hits, misses = do_extract(root_dir, **ext_kw)
    collected_convs, model_totals_mut = _assemble_conversations(
        root_dir, extracted_by_id=extracted, metadata=metadata,
        db_candidates_map=db_map, brain_artifacts=brain_art, valid_upper=valid_upper, align_workspaces=False,
    )
    valid_tools = {cid: v for cid, ext in extracted.items() if ext.raw_tools if (v := [tc for tc in ext.raw_tools if is_valid_record_ts(tc.ts, max_ts=valid_upper)])}
    payload, stats_summary, tree = finalize_payload_with_tree(root_dir, collected_convs, model_totals_mut, raw_tools_by_conv_id=valid_tools)
    if cache_out is not None:
        record_build_cache_out(
            cache_out, hits=hits, misses=misses, next_cache=next_cache, meta_status=meta_status,
            metadata=metadata, tree=tree, extracted_by_id=extracted, payload=payload, root_dir=root_dir, valid_upper=valid_upper,
        )
    return payload, stats_summary


def _run_collect_locked(
    root_path: Path, out_path: Path, is_default_root: bool, use_cache: bool, t0: float, *,
    verbose: bool = False, discover_dbs_fn: Any = None,
    discover_brain_fn: Any = None, load_meta_fn: Any = None, extract_conv_fn: Any = None,
    extract_all_fn: Any = None, build_payload_fn: Any = None, build_sqlite_fn: Any = None,
    save_cache_fn: Any = None, scratch_dir_fn: Any = None,
    publish_snapshot_fn: Any = None,
) -> dict[str, Any]:
    cache_snap = load_cache_index(out_path, root_path, is_default_root) if use_cache else empty_cache_snapshot()
    db_cands, brain_art, next_swarm, conv_fp_map, fp_json_map, wal_active, cur_meta_fp = run_parallel_discovery(
        root_path, is_default_root, use_cache=use_cache, cache_snap=cache_snap,
        discover_dbs_fn=discover_dbs_fn or discover_conversation_db_candidates,
        discover_brain_fn=discover_brain_fn or discover_brain_artifacts,
    )
    do_scratch = scratch_dir_fn or managed_scratch_dir
    do_publish, do_build_db = publish_snapshot_fn or publish_snapshot, build_sqlite_fn or build_dashboard_sqlite
    do_save_cache = save_cache_fn or save_collect_cache
    preloaded_meta, preloaded_status = None, {}
    if use_cache:
        fast_stats, preloaded_meta, preloaded_status = try_fast_path(
            cache_snap=cache_snap, root_path=root_path, out_path=out_path, is_default_root=is_default_root,
            brain_artifacts=brain_art, fp_json_map=fp_json_map, current_meta_fp=cur_meta_fp,
            verbose=verbose, t0=t0, load_meta_fn=load_meta_fn,
        )
        if fast_stats is not None:
            return fast_stats
    valid_upper = max_valid_epoch_sec()
    payload_patched = build_payload_fn is not None and build_payload_fn is not build_payload
    sqlite_patched = build_sqlite_fn is not None and build_sqlite_fn is not build_dashboard_sqlite
    extract_all_patched = extract_all_fn is not None and extract_all_fn is not extract_all_conversations
    if use_cache and cache_snap.valid and not payload_patched and not sqlite_patched and not extract_all_patched:
        inc_stats = try_incremental_pipeline(
            root_path=root_path, out_path=out_path, is_default_root=is_default_root, verbose=verbose,
            t0=t0, valid_upper=valid_upper, cache_snap=cache_snap, db_candidates_map=db_cands, brain_artifacts=brain_art,
            conv_fp_map=conv_fp_map, fp_json_map=fp_json_map, wal_active=wal_active, current_meta_fp=cur_meta_fp,
            next_swarm_cache=next_swarm, preloaded_meta=preloaded_meta, preloaded_meta_status=preloaded_status,
            do_save_cache=do_save_cache, load_meta_fn=load_meta_fn, extract_conv_fn=extract_conv_fn,
        )
        if inc_stats is not None:
            return inc_stats
    return run_full_fallback(
        root_path=root_path, out_path=out_path, is_default_root=is_default_root, use_cache=use_cache,
        verbose=verbose, t0=t0, valid_upper=valid_upper, cache_snap=cache_snap, db_cands=db_cands, brain_art=brain_art,
        conv_fp_map=conv_fp_map, wal_active=wal_active, cur_meta_fp=cur_meta_fp, next_swarm=next_swarm,
        bp_fn=build_payload_fn or build_payload, is_default_bp=(not payload_patched), do_scratch=do_scratch,
        do_build_db=do_build_db, do_publish=do_publish, do_save_cache=do_save_cache,
        load_meta_fn=load_meta_fn, extract_all_fn=extract_all_fn, extract_conv_fn=extract_conv_fn,
    )


def _validate_collect_roots(root_path: Path, *, is_default_root: bool, explicit_root: bool) -> None:
    try:
        root_stat = root_path.stat()
    except FileNotFoundError as exc:
        if not is_default_root:
            raise FileNotFoundError(f"数据根目录不存在: {root_path}") from exc
        siblings = iter_source_roots(root_path, True)
        if any(c.is_dir() for c in siblings):
            return
        raise FileNotFoundError(f"未找到默认 Antigravity 数据目录（已检查: {', '.join(str(p) for p in siblings)}）") from exc
    if not stat.S_ISDIR(root_stat.st_mode):
        if explicit_root or not is_default_root:
            raise NotADirectoryError(f"数据根路径不是目录: {root_path}")
        if any(c != root_path and c.is_dir() for c in iter_source_roots(root_path, True)):
            return
        raise NotADirectoryError(f"数据根路径不是目录: {root_path}")


def _safe_expanduser_path(raw: str | Path, expanduser_fn: Any = None) -> Path:
    text = os.fspath(raw)
    if not text.startswith("~"):
        return Path(text)
    if expanduser_fn is not None:
        return Path(expanduser_fn(text))
    try:
        return Path(text).expanduser()
    except RuntimeError:
        return Path(os.path.expanduser(text))


def _resolve_collect_paths(root: str | Path | None, out: str | Path | None, default_out_dir: Path | None, do_expanduser: Any) -> tuple[Path, Path, bool]:
    default_exp = _safe_expanduser_path("~/.gemini/antigravity", do_expanduser)
    home_missing = str(default_exp).startswith("~")
    default_root = default_exp if home_missing else default_exp.resolve()
    raw_root = "~/.gemini/antigravity" if root is None else root
    root_path = _safe_expanduser_path(raw_root, do_expanduser)
    if os.fspath(raw_root).startswith("~") and str(root_path).startswith("~"):
        raise FileNotFoundError("无法确定当前用户主目录（HOME/USERPROFILE 未设置），请通过 --root 显式指定数据路径")
    is_default = root is None or (not home_missing and os.path.normcase(str(root_path.resolve())) == os.path.normcase(str(default_root)))
    fallback_out = default_out_dir or (Path(__file__).resolve().parent.parent.parent / "data")
    if out is not None and os.fspath(out).startswith("~"):
        out_path = _safe_expanduser_path(out, do_expanduser)
        if str(out_path).startswith("~"):
            raise FileNotFoundError("无法确定当前用户主目录（HOME/USERPROFILE 未设置），请通过 --out 显式指定输出路径")
    else:
        out_path = Path(out) if out is not None else fallback_out
    return root_path, out_path, is_default


def run_collect(
    root: str | Path | None = None,
    out: str | Path | None = None,
    verbose: bool = True,
    *,
    use_cache: bool = True,
    lock_timeout_sec: float | None = None,
    expanduser_fn: Any = None,
    recover_snapshot_fn: Any = None,
    run_locked_fn: Any = None,
    print_summary_fn: Any = None,
    default_out_dir: Path | None = None,
) -> dict[str, Any]:
    """Run read-only collection, update incremental cache, and publish `dashboard.sqlite`."""
    t0 = time.perf_counter()
    root_path, out_path, is_default_root = _resolve_collect_paths(root, out, default_out_dir, expanduser_fn or os.path.expanduser)
    _validate_collect_roots(root_path, is_default_root=is_default_root, explicit_root=root is not None)
    eff_timeout = float(lock_timeout_sec) if lock_timeout_sec is not None else (DEFAULT_COLLECT_LOCK_TIMEOUT_SEC if use_cache else FULL_COLLECT_LOCK_TIMEOUT_SEC)
    with interprocess_file_lock(out_path / ".collect.lock", timeout_sec=eff_timeout):
        (recover_snapshot_fn or recover_interrupted_snapshot)(out_path)
        stats = call_with_supported_kwargs(
            run_locked_fn or _run_collect_locked, root_path, out_path, is_default_root, use_cache, t0,
            verbose=verbose,
        )
    if verbose:
        (print_summary_fn or print_summary)(stats, out_path / DB_FILENAME)
    return stats
