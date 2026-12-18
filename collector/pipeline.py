"""Payload aggregation and locked atomic `run_collect` orchestration pipeline."""

from __future__ import annotations

import json
import os
import stat
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from collector.cache import (
    LoadedCacheDoc,
    _build_metadata_fingerprint,
    _build_outputs_fingerprint,
    load_collect_cache_doc,
    save_collect_cache,
    try_unchanged_fast_path,
)
from collector.db import (
    DB_FILENAME,
    build_dashboard_sqlite,
)
from collector.metadata import (
    find_root_ancestor,
    is_true_subagent,
    load_conversation_metadata,
    resolve_main_title,
    resolve_subagent_workspace,
)
from collector.models import (
    CACHE_FILENAME,
    NO_WORKSPACE_LABEL,
    ExtractedConversation,
    ModelTotals,
    RawRecord,
    RawToolCall,
    is_valid_record_ts,
    log_stderr,
    max_valid_epoch_sec,
)
from collector.outputs import (  # noqa: F401
    _SNAPSHOT_FILES,
    _SQLITE_ONLY_SNAPSHOT_FILES,
    _escape_json_for_js,
    align_subagent_workspaces_with_roots,
    compute_summary_stats,
    extract_all_conversations,
    finalize_payload_dict,
    managed_scratch_dir,
    percentile_linear,
    print_summary,
    publish_snapshot,
    recover_interrupted_snapshot,
    write_outputs,
)
from collector.sources import (
    BrainArtifacts,
    _resolve_transcript_for_conv,
    discover_brain_artifacts,
    discover_conversation_db_candidates,
    extract_first_user_content_from_transcript,
)
from collector.sqlite_utils import interprocess_file_lock


def _assemble_conversations(
    root_dir: Path,
    *,
    extracted_by_id: dict[str, ExtractedConversation],
    metadata: dict[str, dict[str, Any]],
    db_candidates_map: dict[str, list[tuple[Path, int, int, int, int]]],
    brain_artifacts: BrainArtifacts,
    valid_upper: int,
) -> tuple[list[tuple[dict[str, Any], list[RawRecord]]], dict[str, list[int]]]:
    """Run Passes 1–3 to build conversations, synthesize missing ancestors, and align workspaces."""
    transcript_map = brain_artifacts.transcript_map
    user_msgs_by_id: dict[str, int] = {cid: ext.user_msgs for cid, ext in extracted_by_id.items()}

    # Enforce shared timestamp validity bounds across both freshly extracted & cached records.
    valid_recs_by_id: dict[str, list[RawRecord]] = {}
    for cid, ext in extracted_by_id.items():
        if not ext.raw_records:
            continue
        valid_recs = [r for r in ext.raw_records if is_valid_record_ts(r.ts, max_ts=valid_upper)]
        if valid_recs:
            valid_recs_by_id[cid] = valid_recs

    active_ids = list(valid_recs_by_id.keys())
    resolved_main_titles: dict[str, str] = {}

    # Pass 1: Build resolved main titles for all collected non-subagent conversations.
    for cid in active_ids:
        ext = extracted_by_id[cid]
        m = metadata.get(cid)
        if not is_true_subagent(m, ext.user_msgs):
            resolved_main_titles[cid] = resolve_main_title(cid, m, ext.first_user_content)

    def _get_or_resolve_ancestor_title(anc_id: str) -> str:
        if anc_id in resolved_main_titles:
            return resolved_main_titles[anc_id]
        anc_meta = metadata.get(anc_id)
        anc_ext = extracted_by_id.get(anc_id)
        first_user = anc_ext.first_user_content if anc_ext is not None else None
        if first_user is None and anc_meta is not None:
            if (not anc_meta.get("title") and not anc_meta.get("preview")) or anc_meta.get("swarm_title"):
                tr = _resolve_transcript_for_conv(
                    anc_id, db_candidates_map.get(anc_id, []), transcript_map, root_dir,
                    brain_artifacts=brain_artifacts,
                )
                if tr is not None:
                    first_user = extract_first_user_content_from_transcript(tr)
        if anc_meta is None and first_user is None:
            return ""
        title = resolve_main_title(anc_id, anc_meta, first_user)
        if anc_meta is None and title == f"会话 {anc_id[:8]}":
            return ""
        resolved_main_titles[anc_id] = title
        return title

    def _format_subagent_title(cid: str, root_id: str, agent: str) -> str:
        root_title = _get_or_resolve_ancestor_title(root_id) if root_id != cid else ""
        if root_title and agent:
            return f"{root_title} · {agent}"
        if root_title:
            return f"{root_title} · 子会话"
        if agent:
            return f"{agent} ({cid[:8]})"
        return f"会话 {cid[:8]}"

    # Pass 2: Build active conversation objects & track ancestor time bounds.
    collected_convs: list[tuple[dict[str, Any], list[RawRecord]]] = []
    collected_conv_ids: set[str] = set()
    model_totals_mut: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0, 0])
    ancestor_ts_bounds: dict[str, list[int]] = {}

    for cid in active_ids:
        ext = extracted_by_id[cid]
        recs = valid_recs_by_id[cid]
        m = metadata.get(cid) or {}
        first_ts = min(r.ts for r in recs)
        last_ts = max(r.ts for r in recs)
        agent = str(m.get("agent", "") or "").strip()
        raw_parent = str(m.get("parent", "") or "").strip()

        if is_true_subagent(m, ext.user_msgs):
            root_id, ancestors = find_root_ancestor(cid, metadata, user_msgs_by_id=user_msgs_by_id)
            ws_label, ws_path = resolve_subagent_workspace(cid, metadata, ancestors)
            exported_parent = raw_parent
            title = _format_subagent_title(cid, root_id, agent)

            for anc_id in ancestors:
                if anc_id in metadata:
                    bounds = ancestor_ts_bounds.get(anc_id)
                    if bounds is None:
                        ancestor_ts_bounds[anc_id] = [first_ts, last_ts]
                    else:
                        if first_ts < bounds[0]:
                            bounds[0] = first_ts
                        if last_ts > bounds[1]:
                            bounds[1] = last_ts
        else:
            title = resolved_main_titles.get(cid) or resolve_main_title(cid, m, ext.first_user_content)
            ws_label = str(m.get("workspace") or NO_WORKSPACE_LABEL)
            ws_path = str(m.get("workspace_path") or "")
            exported_parent = ""

        conv_obj = {
            "id": cid,
            "title": title,
            "workspace": ws_label,
            "workspace_path": ws_path,
            "parent": exported_parent,
            "agent": agent,
            "user_msgs": ext.user_msgs,
            "first_ts": first_ts,
            "last_ts": last_ts,
            "ctx_limit": ext.ctx_limit,
            "compactions": ext.compactions,
        }
        collected_conv_ids.add(cid)
        collected_convs.append((conv_obj, recs))

        for rec in recs:
            stats = model_totals_mut[rec.model]
            stats[0] += rec.inp
            stats[1] += rec.cache_read
            stats[2] += rec.out
            stats[3] += rec.inp + rec.cache_read + rec.out
            stats[4] += 1

    # Pass 3: Synthesize 0-direct-record ancestors (preserving ctx_limit/compactions & human @[Quote] guard).
    for anc_id, (a_first, a_last) in sorted(ancestor_ts_bounds.items()):
        if anc_id in collected_conv_ids:
            continue
        m = metadata.get(anc_id)
        if m is None:
            continue
        anc_ext = extracted_by_id.get(anc_id)
        anc_user_msgs = anc_ext.user_msgs if anc_ext is not None else 0
        anc_agent = str(m.get("agent", "") or "").strip()
        raw_anc_parent = str(m.get("parent", "") or "").strip()

        # When local DB/transcript is missing (anc_ext is None), only classify as subagent if `agent` is set
        # so missing-local-DB human @[Quote] ancestors are never misclassified as subagents.
        anc_is_sub = (
            is_true_subagent(m, anc_user_msgs)
            if anc_ext is not None
            else (bool(raw_anc_parent) and bool(anc_agent))
        )

        if anc_is_sub:
            root_id, anc_ancestors = find_root_ancestor(anc_id, metadata, user_msgs_by_id=user_msgs_by_id)
            anc_ws, anc_ws_path = resolve_subagent_workspace(anc_id, metadata, anc_ancestors)
            exported_anc_parent = raw_anc_parent
            anc_title = _format_subagent_title(anc_id, root_id, anc_agent)
        else:
            anc_title = _get_or_resolve_ancestor_title(anc_id) or f"会话 {anc_id[:8]}"
            anc_ws = str(m.get("workspace") or NO_WORKSPACE_LABEL)
            anc_ws_path = str(m.get("workspace_path") or "")
            exported_anc_parent = ""

        collected_conv_ids.add(anc_id)
        collected_convs.append(
            (
                {
                    "id": anc_id,
                    "title": anc_title,
                    "workspace": anc_ws,
                    "workspace_path": anc_ws_path,
                    "parent": exported_anc_parent,
                    "agent": anc_agent,
                    "user_msgs": anc_user_msgs,
                    "first_ts": a_first,
                    "last_ts": a_last,
                    "ctx_limit": anc_ext.ctx_limit if anc_ext is not None else 0,
                    "compactions": anc_ext.compactions if anc_ext is not None else 0,
                },
                [],
            )
        )

    align_subagent_workspaces_with_roots(collected_convs)
    return collected_convs, model_totals_mut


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
    """Scan native conversation DBs + transcript fallbacks using incremental cache & parallel I/O."""
    valid_upper = max_valid_epoch_sec() if max_valid_ts is None else max_valid_ts
    if db_candidates_map is None:
        db_candidates_map = discover_conversation_db_candidates(root_dir, is_default_root)
    if brain_artifacts is None:
        brain_artifacts = discover_brain_artifacts(root_dir, is_default_root)

    meta_status: dict[str, Any] = {}
    metadata = load_conversation_metadata(
        root_dir,
        is_default_root=is_default_root,
        swarm_titles=brain_artifacts.swarm_titles,
        meta_status_out=meta_status,
    )
    existing_cache = cache_entries if (use_cache and cache_entries is not None) else {}

    extracted_by_id, next_cache_entries, cache_hits, cache_misses = extract_all_conversations(
        root_dir,
        db_candidates_map=db_candidates_map,
        brain_artifacts=brain_artifacts,
        metadata=metadata,
        existing_cache=existing_cache,
        use_cache=use_cache,
        valid_upper=valid_upper,
    )

    if cache_out is not None:
        cache_out["hits"] = cache_hits
        cache_out["misses"] = cache_misses
        cache_out["entries"] = next_cache_entries
        cache_out["metadata_ok"] = bool(meta_status.get("ok", True))

    collected_convs, model_totals_mut = _assemble_conversations(
        root_dir,
        extracted_by_id=extracted_by_id,
        metadata=metadata,
        db_candidates_map=db_candidates_map,
        brain_artifacts=brain_artifacts,
        valid_upper=valid_upper,
    )
    valid_tools_by_id: dict[str, list[RawToolCall]] = {}
    for cid, ext in extracted_by_id.items():
        if not ext.raw_tools:
            continue
        valid_tcs = [tc for tc in ext.raw_tools if is_valid_record_ts(tc.ts, max_ts=valid_upper)]
        if valid_tcs:
            valid_tools_by_id[cid] = valid_tcs
    return finalize_payload_dict(
        root_dir,
        collected_convs,
        model_totals_mut,
        raw_tools_by_conv_id=valid_tools_by_id,
    )


DEFAULT_COLLECT_LOCK_TIMEOUT_SEC = 180.0
FULL_COLLECT_LOCK_TIMEOUT_SEC = 300.0


def run_collect(
    root: str | Path | None = None,
    out: str | Path | None = None,
    verbose: bool = True,
    *,
    use_cache: bool = True,
    write_offline: bool = True,
    lock_timeout_sec: float | None = None,
) -> dict[str, Any]:
    """Run read-only collection, update incremental cache, and atomically publish SQLite (+ optional offline JSON/JS)."""
    t0 = time.perf_counter()
    default_root_path = Path(os.path.expanduser("~/.gemini/antigravity")).resolve()
    root_path = (
        Path(root).expanduser()
        if root is not None
        else Path(os.path.expanduser("~/.gemini/antigravity"))
    )
    is_default_root = (
        root is None
        or os.path.normcase(str(root_path.resolve())) == os.path.normcase(str(default_root_path))
    )
    out_path = (
        Path(out).expanduser()
        if out is not None
        else Path(__file__).resolve().parent.parent / "data"
    )
    try:
        root_stat = root_path.stat()
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"数据根目录不存在: {root_path}") from exc
    if not stat.S_ISDIR(root_stat.st_mode):
        raise NotADirectoryError(f"数据根路径不是目录: {root_path}")

    effective_timeout = (
        float(lock_timeout_sec)
        if lock_timeout_sec is not None
        else (DEFAULT_COLLECT_LOCK_TIMEOUT_SEC if use_cache else FULL_COLLECT_LOCK_TIMEOUT_SEC)
    )
    with interprocess_file_lock(out_path / ".collect.lock", timeout_sec=effective_timeout):
        recover_interrupted_snapshot(out_path)
        stats = _run_collect_locked(
            root_path, out_path, is_default_root, use_cache, t0, write_offline=write_offline
        )

    if verbose:
        print_summary(stats, out_path / "data.js", out_path / "data.json")
    return stats


def _run_collect_locked(
    root_path: Path,
    out_path: Path,
    is_default_root: bool,
    use_cache: bool,
    t0: float,
    *,
    write_offline: bool = True,
) -> dict[str, Any]:
    cache_path = out_path / CACHE_FILENAME
    js_path = out_path / "data.js"
    json_path = out_path / "data.json"
    db_path = out_path / DB_FILENAME

    loaded_doc = (
        load_collect_cache_doc(cache_path, root_path, is_default_root)
        if use_cache
        else LoadedCacheDoc({}, None, None, None)
    )

    next_swarm_cache: dict[str, list[Any]] = {}
    db_candidates_map = discover_conversation_db_candidates(root_path, is_default_root)
    brain_artifacts = discover_brain_artifacts(
        root_path,
        is_default_root,
        prev_swarm_cache=loaded_doc.swarm_cache if use_cache else None,
        swarm_cache_out=next_swarm_cache,
    )
    current_meta_fp = _build_metadata_fingerprint(
        root_path, is_default_root, brain_artifacts.members_fp
    )

    if use_cache and not brain_artifacts.swarm_read_failed:
        fast_stats = try_unchanged_fast_path(
            loaded_doc=loaded_doc,
            root_dir=root_path,
            out_dir=out_path,
            db_candidates_map=db_candidates_map,
            brain_artifacts=brain_artifacts,
            current_meta_fp=current_meta_fp,
            include_offline=write_offline,
        )
        if fast_stats is not None:
            fast_stats["elapsed_ms"] = int(round((time.perf_counter() - t0) * 1000))
            fast_stats["js_path"] = str(js_path)
            fast_stats["json_path"] = str(json_path)
            fast_stats["db_path"] = str(db_path)
            fast_stats["write_offline"] = bool(write_offline)
            return fast_stats

    valid_upper = max_valid_epoch_sec()
    cache_out: dict[str, Any] = {}
    payload, model_stats = build_payload(
        root_path,
        is_default_root=is_default_root,
        cache_entries=loaded_doc.entries if use_cache else {},
        use_cache=use_cache,
        cache_out=cache_out,
        db_candidates_map=db_candidates_map,
        brain_artifacts=brain_artifacts,
        max_valid_ts=valid_upper,
    )

    collect_elapsed_ms = max(0, int(round((time.perf_counter() - t0) * 1000)))
    payload["summary"] = {"collect_elapsed_ms": collect_elapsed_ms}
    json_str = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) if write_offline else None
    snapshot_files = _SNAPSHOT_FILES if write_offline else _SQLITE_ONLY_SNAPSHOT_FILES

    with managed_scratch_dir(out_path) as scratch:
        incoming = scratch / "snapshot" / "incoming"
        if write_offline:
            write_outputs(incoming, payload, json_str=json_str)
        else:
            incoming.mkdir(parents=True, exist_ok=True)
        data_version = build_dashboard_sqlite(
            incoming / DB_FILENAME,
            payload,
            raw_json=json_str,
            max_valid_ts=valid_upper,
            collect_elapsed_ms=collect_elapsed_ms,
        )
        publish_snapshot(out_path, incoming, snapshot_files=snapshot_files)

    elapsed_ms = max(0, int(round((time.perf_counter() - t0) * 1000)))
    stats = compute_summary_stats(
        payload,
        model_stats,
        cache_hits=int(cache_out.get("hits", 0)),
        cache_misses=int(cache_out.get("misses", 0)),
        elapsed_ms=elapsed_ms,
        unchanged=False,
    )
    stats["js_path"] = str(js_path)
    stats["json_path"] = str(json_path)
    stats["db_path"] = str(db_path)
    stats["data_version"] = data_version
    stats["write_offline"] = bool(write_offline)

    next_entries = cache_out.get("entries")
    if isinstance(next_entries, dict):
        try:
            outputs_fp = _build_outputs_fingerprint(out_path, include_offline=write_offline)
            all_ids_count = len(set(db_candidates_map) | set(brain_artifacts.transcript_map))
            metadata_ok = bool(cache_out.get("metadata_ok", True))
            can_fast_path = (
                metadata_ok
                and (not brain_artifacts.swarm_read_failed)
                and (len(next_entries) == all_ids_count)
            )
            new_meta_fp = current_meta_fp if can_fast_path else None
            new_outputs_fp = outputs_fp if can_fast_path else None
            new_last_stats = stats if can_fast_path else None

            cache_unchanged = (
                int(cache_out.get("misses", 0)) == 0
                and loaded_doc.valid
                and next_entries.keys() == loaded_doc.entries.keys()
                and new_meta_fp == loaded_doc.meta_fp
                and new_outputs_fp == loaded_doc.outputs_fp
                and next_swarm_cache == (loaded_doc.swarm_cache or {})
            )
            if not cache_unchanged:
                save_collect_cache(
                    cache_path,
                    root_path,
                    is_default_root,
                    next_entries,
                    meta_fp=new_meta_fp,
                    outputs_fp=new_outputs_fp,
                    last_stats=new_last_stats,
                    swarm_cache=next_swarm_cache,
                )
        except Exception as exc:
            log_stderr(f"[警告] 写入增量缓存失败 ({exc})，不影响本次数据输出")

    return stats
