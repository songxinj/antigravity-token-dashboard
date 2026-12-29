"""Deterministic payload sorting and workspace alignment."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from collector.core.constants import NO_WORKSPACE_LABEL
from collector.core.records import ModelTotals, RawRecord, RawToolCall
from collector.storage.summary_stats import (  # noqa: F401
    compute_summary_stats,
    compute_summary_stats_from_summaries,
    percentile_linear,
    print_summary,
)
from collector.storage.tree import _build_conversation_tree


def align_conv_dicts_with_roots(
    convs_only: list[dict[str, Any]],
    *,
    precomputed_tree: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Align subagent workspace/workspace_path in-place on header dicts and return the built tree."""
    tree = precomputed_tree if precomputed_tree is not None else _build_conversation_tree(convs_only)
    root_of: list[int] = tree["root"]
    for i, conv_obj in enumerate(convs_only):
        r_idx = root_of[i]
        if r_idx == i:
            continue
        rc = convs_only[r_idx]
        root_ws = str(rc.get("workspace") or "").strip()
        conv_obj["workspace"] = root_ws if root_ws else NO_WORKSPACE_LABEL
        root_wp = str(rc.get("workspace_path") or "").strip()
        if root_wp:
            conv_obj["workspace_path"] = root_wp
    return tree


def align_subagent_workspaces_with_roots(
    collected_convs: list[tuple[dict[str, Any], list[RawRecord]]],
    *,
    precomputed_tree: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Align subagent workspace/workspace_path with their root conversation and return the tree."""
    return align_conv_dicts_with_roots([item[0] for item in collected_convs], precomputed_tree=precomputed_tree)


def _index_tools_and_models(
    collected_convs: list[tuple[dict[str, Any], list[RawRecord]]],
    tools_map: dict[str, list[RawToolCall]],
    sorted_models: list[str],
    model_index: dict[str, int],
) -> tuple[list[str], dict[str, int]]:
    tool_counts: dict[str, int] = {}
    for conv_obj, _ in collected_convs:
        cid = str(conv_obj.get("id") or "")
        for tc in tools_map.get(cid, ()):
            tool_counts[tc.tool] = tool_counts.get(tc.tool, 0) + 1
            if tc.model not in model_index:
                model_index[tc.model] = len(sorted_models)
                sorted_models.append(tc.model)
    sorted_tools = sorted(tool_counts.keys(), key=lambda name: (-tool_counts[name], name))
    return sorted_tools, {name: idx for idx, name in enumerate(sorted_tools)}


def finalize_payload_with_tree(
    root_dir: Path,
    collected_convs: list[tuple[dict[str, Any], list[RawRecord]]],
    model_totals_mut: dict[str, list[int]],
    *,
    raw_tools_by_conv_id: dict[str, list[RawToolCall]] | None = None,
) -> tuple[dict[str, Any], dict[str, ModelTotals], dict[str, Any]]:
    """Sort deterministically, build the conversation tree once, and assemble the JSON payload."""
    collected_convs.sort(key=lambda item: (-item[0]["last_ts"], item[0]["id"]))
    tree = align_subagent_workspaces_with_roots(collected_convs)
    sorted_models = sorted(model_totals_mut.keys(), key=lambda name: (-model_totals_mut[name][3], name))
    model_index = {name: idx for idx, name in enumerate(sorted_models)}
    tools_map = raw_tools_by_conv_id or {}
    sorted_tools, tool_index = _index_tools_and_models(collected_convs, tools_map, sorted_models, model_index)

    conversations: list[dict[str, Any]] = []
    sort_items: list[tuple[int, int, int, list[int | float]]] = []
    tool_sort_items: list[tuple[int, int, int, list[int | float]]] = []
    for conv_idx, (conv_obj, raw_records) in enumerate(collected_convs):
        conversations.append(conv_obj)
        for seq_in_conv, rec in enumerate(raw_records):
            sort_items.append((rec.ts, conv_idx, seq_in_conv, [rec.ts, conv_idx, model_index[rec.model], rec.inp, rec.cache_read, rec.out, rec.dur_s, rec.kind, rec.ttft_s]))
        cid = str(conv_obj.get("id") or "")
        for seq_tc, tc in enumerate(tools_map.get(cid, ())):
            tool_sort_items.append((tc.ts, conv_idx, seq_tc, [tc.ts, conv_idx, model_index[tc.model], tool_index[tc.tool], tc.dur_s, tc.status, tc.inp, tc.cache_read, tc.out]))

    sort_items.sort(key=lambda item: (item[0], item[1], item[2]))
    tool_sort_items.sort(key=lambda item: (item[0], item[1], item[2]))
    payload: dict[str, Any] = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "root": str(root_dir),
        "models": sorted_models,
        "tools": sorted_tools,
        "conversations": conversations,
        "records": [item[3] for item in sort_items],
        "tool_calls": [item[3] for item in tool_sort_items],
    }
    stats_summary = {n: ModelTotals(v[0], v[1], v[2], v[3], v[4]) for n, v in model_totals_mut.items()}
    return payload, stats_summary, tree


def finalize_payload_dict(
    root_dir: Path,
    collected_convs: list[tuple[dict[str, Any], list[RawRecord]]],
    model_totals_mut: dict[str, list[int]],
    *,
    raw_tools_by_conv_id: dict[str, list[RawToolCall]] | None = None,
) -> tuple[dict[str, Any], dict[str, ModelTotals]]:
    payload, stats_summary, _ = finalize_payload_with_tree(
        root_dir, collected_convs, model_totals_mut, raw_tools_by_conv_id=raw_tools_by_conv_id
    )
    return payload, stats_summary
