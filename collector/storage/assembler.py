"""Pass 1-3 conversation ancestor/subagent assembly (both lightweight header and full-record modes)."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from collector.core.constants import NO_WORKSPACE_LABEL
from collector.core.records import ExtractedConversation, RawRecord, is_valid_record_ts
from collector.ingest.discovery import BrainArtifacts, _resolve_transcript_for_conv
from collector.ingest.titles import (
    find_root_ancestor,
    is_true_subagent,
    resolve_main_title,
    resolve_subagent_workspace,
)
from collector.ingest.transcript_scan import extract_first_user_content_from_transcript
from collector.storage.conv_summary import ConvSummary
from collector.storage.extractor import (  # noqa: F401
    _try_hydrate_cached_conv,
    extract_all_conversations,
    extract_delta_conversations,
)
from collector.storage.serializer import align_conv_dicts_with_roots, align_subagent_workspaces_with_roots


def _build_ancestor_title_helpers(
    root_dir: Path,
    metadata: dict[str, dict[str, Any]],
    source_by_id: dict[str, Any],
    db_candidates_map: dict[str, list[tuple[Path, int, int, int, int]]],
    brain_artifacts: BrainArtifacts,
    resolved_main_titles: dict[str, str],
) -> tuple[Any, Any]:
    transcript_map = brain_artifacts.transcript_map

    def _get_or_resolve_ancestor_title(anc_id: str) -> str:
        if anc_id in resolved_main_titles:
            return resolved_main_titles[anc_id]
        anc_meta, anc_src = metadata.get(anc_id), source_by_id.get(anc_id)
        first_user = anc_src.first_user_content if anc_src is not None else None
        first_len = (getattr(anc_src, "first_user_clean_len", 0) or getattr(anc_src, "first_user_len", 0)) if anc_src is not None else 0
        already_checked = bool(getattr(anc_src, "first_user_checked", False))
        # Respect cached `first_user_checked` so confirmed-empty 0-record ancestors skip disk re-scans.
        if first_user is None and not already_checked and (
            anc_meta is None or (not anc_meta.get("title") and not anc_meta.get("preview")) or anc_meta.get("swarm_title")
        ):
            tr = _resolve_transcript_for_conv(anc_id, db_candidates_map.get(anc_id, []), transcript_map, root_dir, brain_artifacts=brain_artifacts)
            if tr is not None:
                first_user = extract_first_user_content_from_transcript(tr)
        if anc_meta is None and first_user is None and anc_src is None:
            return ""
        title = resolve_main_title(anc_id, anc_meta, first_user, first_user_clean_len=first_len)
        if anc_meta is None and anc_src is None and title == f"会话 {anc_id[:8]}":
            return ""
        resolved_main_titles[anc_id] = title
        return title

    def _format_subagent_title(cid: str, root_id: str, agent: str) -> str:
        root_title = _get_or_resolve_ancestor_title(root_id) if root_id != cid else ""
        if root_title and agent:
            return f"{root_title} · {agent}"
        if root_title:
            return f"{root_title} · 子会话"
        return f"{agent} ({cid[:8]})" if agent else f"会话 {cid[:8]}"

    return _get_or_resolve_ancestor_title, _format_subagent_title


def _make_conv_dict(
    cid: str, title: str, ws_label: str, ws_path: str, parent: str, agent: str,
    user_msgs: int, first_ts: int, last_ts: int, src: Any,
) -> dict[str, Any]:
    obj: dict[str, Any] = {
        "id": cid, "title": title, "workspace": ws_label, "workspace_path": ws_path,
        "parent": parent, "agent": agent, "user_msgs": user_msgs, "first_ts": first_ts,
        "last_ts": last_ts, "ctx_limit": src.ctx_limit if src is not None else 0,
        "compactions": src.compactions if src is not None else 0,
    }
    m_lim = getattr(src, "model_ctx_limits", None)
    if m_lim and len(m_lim) > 1:
        obj["model_ctx_limits"] = dict(m_lim)
    return obj


def _synthesize_missing_ancestors(
    ancestor_ts_bounds: dict[str, list[int]],
    collected_ids: set[str],
    metadata: dict[str, dict[str, Any]],
    source_by_id: dict[str, Any],
    user_msgs_by_id: dict[str, int],
    get_anc_title: Any,
    fmt_sub_title: Any,
) -> list[dict[str, Any]]:
    added: list[dict[str, Any]] = []
    for anc_id, (a_first, a_last) in sorted(ancestor_ts_bounds.items()):
        if anc_id in collected_ids:
            continue
        m, anc_src = metadata.get(anc_id), source_by_id.get(anc_id)
        if m is None and anc_src is None:
            continue
        md = m or {}
        anc_u = anc_src.user_msgs if anc_src is not None else 0
        anc_agent = str(md.get("agent", "") or "").strip()
        raw_parent = str(md.get("parent", "") or "").strip()
        anc_is_sub = is_true_subagent(m, anc_u) if anc_src is not None else (bool(raw_parent) and bool(anc_agent))
        if anc_is_sub:
            root_id, anc_anc = find_root_ancestor(anc_id, metadata, user_msgs_by_id=user_msgs_by_id)
            anc_ws, anc_wp = resolve_subagent_workspace(anc_id, metadata, anc_anc)
            exp_parent, anc_title = raw_parent, fmt_sub_title(anc_id, root_id, anc_agent)
        else:
            anc_title = get_anc_title(anc_id) or f"会话 {anc_id[:8]}"
            anc_ws, anc_wp, exp_parent = str(md.get("workspace") or NO_WORKSPACE_LABEL), str(md.get("workspace_path") or ""), ""
        collected_ids.add(anc_id)
        added.append(_make_conv_dict(anc_id, anc_title, anc_ws, anc_wp, exp_parent, anc_agent, anc_u, a_first, a_last, anc_src))
    return added


def _merge_ancestor_bounds(
    anc_bounds: dict[str, list[int]],
    ancestors: list[str],
    f_ts: int,
    l_ts: int,
    metadata: dict[str, dict[str, Any]],
    source_by_id: dict[str, Any],
) -> None:
    for aid in ancestors:
        if aid not in metadata and aid not in source_by_id:
            continue
        b = anc_bounds.get(aid)
        anc_bounds[aid] = [f_ts, l_ts] if b is None else [min(b[0], f_ts), max(b[1], l_ts)]


def _run_passes_1_to_3(
    root_dir: Path,
    *,
    active_bounds: dict[str, tuple[int, int]],
    source_by_id: dict[str, Any],
    metadata: dict[str, dict[str, Any]],
    db_candidates_map: dict[str, list[tuple[Path, int, int, int, int]]],
    brain_artifacts: BrainArtifacts,
) -> list[dict[str, Any]]:
    user_msgs_by_id = {cid: src.user_msgs for cid, src in source_by_id.items()}
    resolved_titles: dict[str, str] = {}
    for cid in active_bounds:
        src, m = source_by_id[cid], metadata.get(cid)
        if not is_true_subagent(m, src.user_msgs):
            flen = getattr(src, "first_user_clean_len", 0) or getattr(src, "first_user_len", 0)
            resolved_titles[cid] = resolve_main_title(cid, m, src.first_user_content, first_user_clean_len=flen)
    get_anc, fmt_sub = _build_ancestor_title_helpers(root_dir, metadata, source_by_id, db_candidates_map, brain_artifacts, resolved_titles)

    conv_dicts: list[dict[str, Any]] = []
    collected_ids: set[str] = set()
    anc_bounds: dict[str, list[int]] = {}
    for cid, (f_ts, l_ts) in active_bounds.items():
        src, m = source_by_id[cid], metadata.get(cid) or {}
        agent, raw_parent = str(m.get("agent", "") or "").strip(), str(m.get("parent", "") or "").strip()
        if is_true_subagent(m, src.user_msgs):
            root_id, ancestors = find_root_ancestor(cid, metadata, user_msgs_by_id=user_msgs_by_id)
            ws_label, ws_path = resolve_subagent_workspace(cid, metadata, ancestors)
            exp_parent, title = raw_parent, fmt_sub(cid, root_id, agent)
            _merge_ancestor_bounds(anc_bounds, ancestors, f_ts, l_ts, metadata, source_by_id)
        else:
            flen = getattr(src, "first_user_clean_len", 0) or getattr(src, "first_user_len", 0)
            title = resolved_titles.get(cid) or resolve_main_title(cid, m, src.first_user_content, first_user_clean_len=flen)
            ws_label, ws_path, exp_parent = str(m.get("workspace") or NO_WORKSPACE_LABEL), str(m.get("workspace_path") or ""), ""
        collected_ids.add(cid)
        conv_dicts.append(_make_conv_dict(cid, title, ws_label, ws_path, exp_parent, agent, src.user_msgs, f_ts, l_ts, src))

    conv_dicts.extend(_synthesize_missing_ancestors(anc_bounds, collected_ids, metadata, source_by_id, user_msgs_by_id, get_anc, fmt_sub))
    return conv_dicts


def assemble_lightweight_conversations(
    root_dir: Path,
    *,
    summaries_by_id: dict[str, ConvSummary],
    metadata: dict[str, dict[str, Any]],
    db_candidates_map: dict[str, list[tuple[Path, int, int, int, int]]],
    brain_artifacts: BrainArtifacts,
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, list[int]]]:
    """Assemble all conversations purely from lightweight `ConvSummary` headers with single tree build."""
    active_bounds = {cid: (sm.first_ts, sm.last_ts) for cid, sm in summaries_by_id.items() if sm.rec_count > 0}
    conv_dicts = _run_passes_1_to_3(
        root_dir, active_bounds=active_bounds, source_by_id=summaries_by_id,
        metadata=metadata, db_candidates_map=db_candidates_map, brain_artifacts=brain_artifacts,
    )
    conv_dicts.sort(key=lambda item: (-item["last_ts"], item["id"]))
    tree = align_conv_dicts_with_roots(conv_dicts)
    model_totals_mut: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0, 0])
    for cid in active_bounds:
        for model_name, mv in summaries_by_id[cid].model_totals.items():
            st = model_totals_mut[model_name]
            st[0] += mv[0]
            st[1] += mv[1]
            st[2] += mv[2]
            st[3] += mv[0] + mv[1] + mv[2]
            st[4] += mv[3]
    return conv_dicts, tree, model_totals_mut


def _assemble_conversations(
    root_dir: Path,
    *,
    extracted_by_id: dict[str, ExtractedConversation],
    metadata: dict[str, dict[str, Any]],
    db_candidates_map: dict[str, list[tuple[Path, int, int, int, int]]],
    brain_artifacts: BrainArtifacts,
    valid_upper: int,
    align_workspaces: bool = True,
) -> tuple[list[tuple[dict[str, Any], list[RawRecord]]], dict[str, list[int]]]:
    """Full-record Passes 1-3 assembly for `build_payload` compatibility."""
    valid_recs_by_id: dict[str, list[RawRecord]] = {}
    active_bounds: dict[str, tuple[int, int]] = {}
    for cid, ext in extracted_by_id.items():
        if not ext.raw_records:
            continue
        vrecs = [r for r in ext.raw_records if is_valid_record_ts(r.ts, max_ts=valid_upper)]
        if vrecs:
            valid_recs_by_id[cid] = vrecs
            active_bounds[cid] = (min(r.ts for r in vrecs), max(r.ts for r in vrecs))

    conv_dicts = _run_passes_1_to_3(
        root_dir, active_bounds=active_bounds, source_by_id=extracted_by_id,
        metadata=metadata, db_candidates_map=db_candidates_map, brain_artifacts=brain_artifacts,
    )
    collected_convs: list[tuple[dict[str, Any], list[RawRecord]]] = []
    model_totals_mut: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0, 0])
    for cv in conv_dicts:
        recs = valid_recs_by_id.get(cv["id"], [])
        collected_convs.append((cv, recs))
        for rec in recs:
            st = model_totals_mut[rec.model]
            st[0] += rec.inp
            st[1] += rec.cache_read
            st[2] += rec.out
            st[3] += rec.inp + rec.cache_read + rec.out
            st[4] += 1
    if align_workspaces:
        align_subagent_workspaces_with_roots(collected_convs)
    return collected_convs, model_totals_mut
