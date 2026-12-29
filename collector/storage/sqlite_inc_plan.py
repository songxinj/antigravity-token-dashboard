"""Planning helpers for incremental `dashboard.sqlite` UPSERT (aggregates, row diff, stable IDs)."""

from __future__ import annotations

from typing import Any

from collector.core.records import ExtractedConversation
from collector.storage.context_stats import _MAX_SQLITE_INT64, _safe_sqlite_int
from collector.storage.conv_summary import ConvSummary
from collector.storage.sqlite_schema import CONV_COL_IDX

_COL_IDX = CONV_COL_IDX["idx"]
_COL_WS = CONV_COL_IDX["workspace"]
_COL_ROOT_IDX = CONV_COL_IDX["root_idx"]


def _accumulate_conv_models_and_tools(
    sm: ConvSummary,
    model_agg: dict[str, list[int]],
    tool_agg: dict[str, list[Any]],
) -> int:
    conv_tok = 0
    for m_name, mv in sm.model_totals.items():
        tok = mv[0] + mv[1] + mv[2]
        conv_tok += tok
        cm = model_agg.get(m_name)
        model_agg[m_name] = [tok, mv[3]] if cm is None else [cm[0] + tok, cm[1] + mv[3]]
    for extra_m in sm.extra_tool_models:
        model_agg.setdefault(extra_m, [0, 0])
    for t_name, tv in sm.tool_totals.items():
        ct = tool_agg.get(t_name)
        tool_agg[t_name] = [tv[0], tv[1], tv[2]] if ct is None else [ct[0] + tv[0], ct[1] + tv[1], ct[2] + tv[2]]
    return conv_tok


def _accumulate_workspace_row(
    ws_agg: dict[str, list[Any]],
    ws_name: str,
    ws_path: str,
    *,
    is_root: bool,
    rec_count: int,
    conv_tok: int,
) -> None:
    we = ws_agg.get(ws_name)
    if we is None:
        ws_agg[ws_name] = [ws_path if is_root else "", rec_count, 1 if is_root else 0, conv_tok]
        return
    we[1] += rec_count
    we[3] += conv_tok
    if is_root:
        we[2] += 1
        if ws_path and ws_path > we[0]:
            we[0] = ws_path


def aggregate_global_tables(
    conv_dicts: list[dict[str, Any]],
    summaries_by_id: dict[str, ConvSummary],
    root_of: list[int],
    conv_ws: list[str],
    conv_ws_path: list[str],
) -> tuple[dict[str, list[int]], dict[str, list[Any]], list[tuple[str, str, str, int, int, int]], tuple[int, int, int, int, int | None, int | None]]:
    """Aggregate `models`, `tools`, `workspaces`, and global counts in O(C) from `ConvSummary`."""
    model_agg: dict[str, list[int]] = {}
    tool_agg: dict[str, list[Any]] = {}
    ws_agg: dict[str, list[Any]] = {}
    main_c = sub_c = tot_r = tot_tc = 0
    min_ts: int | None = None
    max_ts: int | None = None

    for i, cv in enumerate(conv_dicts):
        sm = summaries_by_id.get(str(cv.get("id") or ""))
        is_root = root_of[i] == i
        main_c += 1 if is_root else 0
        sub_c += 0 if is_root else 1
        conv_tok = 0
        if sm is not None:
            tot_r += sm.rec_count
            tot_tc += sm.tc_count
            if sm.rec_count > 0:
                min_ts = sm.first_ts if (min_ts is None or sm.first_ts < min_ts) else min_ts
                max_ts = sm.last_ts if (max_ts is None or sm.last_ts > max_ts) else max_ts
            conv_tok = _accumulate_conv_models_and_tools(sm, model_agg, tool_agg)
        _accumulate_workspace_row(
            ws_agg, conv_ws[i], conv_ws_path[i],
            is_root=is_root, rec_count=(sm.rec_count if sm is not None else 0), conv_tok=conv_tok,
        )

    ws_rows = [
        (n, n.lower(), v[0], v[1], v[2], min(v[3], _MAX_SQLITE_INT64))
        for n, v in sorted(ws_agg.items(), key=lambda kv: (-kv[1][3], kv[0].lower()))
    ]
    return model_agg, tool_agg, ws_rows, (main_c, sub_c, tot_r, tot_tc, min_ts, max_ts)


def build_incremental_conv_row(
    pos: int,
    conv_dicts: list[dict[str, Any]],
    pos_to_db: list[int],
    tree: dict[str, Any],
    conv_ws: list[str],
    conv_ws_path: list[str],
    summaries_by_id: dict[str, ConvSummary],
) -> tuple[Any, ...]:
    """Build 32-column `conversations` row using stable DB indices for `idx`/`root_idx`/`parent_idx`."""
    cv = conv_dicts[pos]
    cid = str(cv.get("id") or f"conv-{pos}")
    r_pos, p_pos = tree["root"][pos], tree["parent_idx"][pos]
    db_idx, db_root_idx = pos_to_db[pos], pos_to_db[r_pos]
    db_parent_idx = pos_to_db[p_pos] if p_pos >= 0 else -1
    root_id = str(conv_dicts[r_pos].get("id") or f"conv-{r_pos}")
    title, agent = str(cv.get("title") or ""), str(cv.get("agent") or "")
    u_msgs = _safe_sqlite_int(cv.get("user_msgs"))
    sm = summaries_by_id.get(cid)

    sub_max_pk, tot_u_msgs = 0, u_msgs
    search_parts = [title, cid, conv_ws[pos], agent]
    for d_pos in tree["descendants"][pos]:
        sc = conv_dicts[d_pos]
        d_sm = summaries_by_id.get(str(sc.get("id") or ""))
        sub_max_pk = max(sub_max_pk, max(d_sm.peak_ctx, d_sm.all_peak_ctx) if d_sm else 0)
        tot_u_msgs += _safe_sqlite_int(sc.get("user_msgs"))
        search_parts.extend((str(sc.get("title") or ""), str(sc.get("id") or ""), str(sc.get("agent") or "")))

    return (
        db_idx, cid, cid.lower(), title, title.lower(), conv_ws[pos], conv_ws[pos].lower(),
        conv_ws_path[pos], str(cv.get("parent") or ""), agent, u_msgs,
        _safe_sqlite_int(cv.get("first_ts")) or (sm.first_ts if sm else 0),
        _safe_sqlite_int(cv.get("last_ts")) or (sm.last_ts if sm else 0),
        sm.eff_ctx_limit if sm else 0, sm.eff_compactions if sm else 0,
        tree["is_subagent"][pos], db_root_idx, root_id, tree["depth"][pos],
        len(tree["descendants"][pos]), sm.cur_ctx if sm else 0, sm.peak_ctx if sm else 0,
        sm.just_compacted if sm else 0, sm.compaction_tokens if sm else 0,
        min(sub_max_pk, _MAX_SQLITE_INT64), tree["orphan"][pos], db_parent_idx,
        sm.has_regular if sm else 0, sm.all_peak_ctx if sm else 0,
        min(tot_u_msgs, _MAX_SQLITE_INT64), "\n".join(search_parts).lower(),
        sm.max_ctx_pct if sm else -1.0,
    )


def assign_stable_ids(names: list[str], existing: dict[str, int], dirty_names: set[str]) -> dict[str, int] | None:
    """Reuse existing integer IDs and allocate `MAX+1` for new dirty names; abort if integrity drifts."""
    assigned = dict(existing)
    next_id = max(existing.values(), default=-1) + 1
    for name in sorted(names):
        if name in assigned:
            continue
        if name not in dirty_names:
            return None
        assigned[name] = next_id
        next_id += 1
    return assigned


def _allocate_conv_ids(
    conv_dicts: list[dict[str, Any]],
    existing_convs: dict[str, tuple[Any, ...]],
    max_conv_idx: int,
) -> tuple[list[int], set[str]] | None:
    next_c = max((int(r[_COL_IDX]) for r in existing_convs.values()), default=-1) + 1
    pos_to_db: list[int] = []
    active_ids: set[str] = set()
    for cv in conv_dicts:
        cid = str(cv.get("id") or "")
        active_ids.add(cid)
        prev = existing_convs.get(cid)
        pos_to_db.append(int(prev[_COL_IDX]) if prev is not None else next_c)
        if prev is None:
            next_c += 1
    # Guard sparse MAX(idx) against overflowing 24-bit packed keys in overview.py.
    if max(pos_to_db, default=-1) >= max_conv_idx:
        return None
    return pos_to_db, active_ids


def plan_conv_mutations(
    conv_dicts: list[dict[str, Any]],
    existing_convs: dict[str, tuple[Any, ...]],
    tree: dict[str, Any],
    conv_ws: list[str],
    conv_ws_path: list[str],
    summaries_by_id: dict[str, ConvSummary],
    dirty_extracted: dict[str, ExtractedConversation],
    *,
    max_conv_idx: int = 10_000_000,
) -> tuple[list[tuple[str, int, int, str, ExtractedConversation]], list[int], list[tuple[int, str, int]], list[tuple[Any, ...]], list[int]] | None:
    """Diff assembled headers against DB rows into delta record writes, ws/root updates, and deletes."""
    alloc = _allocate_conv_ids(conv_dicts, existing_convs, max_conv_idx)
    if alloc is None:
        return None
    pos_to_db, active_ids = alloc

    dirty_items: list[tuple[str, int, int, str, ExtractedConversation]] = []
    dirty_old_idxs: list[int] = []
    ws_root_updates: list[tuple[int, str, int]] = []
    conv_upserts: list[tuple[Any, ...]] = []
    for pos, cv in enumerate(conv_dicts):
        cid = str(cv.get("id") or "")
        new_row = build_incremental_conv_row(pos, conv_dicts, pos_to_db, tree, conv_ws, conv_ws_path, summaries_by_id)
        old_row = existing_convs.get(cid)
        if cid in dirty_extracted:
            dirty_items.append((cid, int(new_row[_COL_IDX]), int(new_row[_COL_ROOT_IDX]), str(new_row[_COL_WS]), dirty_extracted[cid]))
            if old_row is not None:
                dirty_old_idxs.append(int(old_row[_COL_IDX]))
            conv_upserts.append(new_row)
            continue
        if old_row is None:
            sm = summaries_by_id.get(cid)
            if sm is not None and (sm.rec_count > 0 or sm.tc_count > 0):
                return None
            conv_upserts.append(new_row)
            continue
        if old_row[_COL_WS] != new_row[_COL_WS] or int(old_row[_COL_ROOT_IDX]) != int(new_row[_COL_ROOT_IDX]):
            ws_root_updates.append((int(new_row[_COL_ROOT_IDX]), str(new_row[_COL_WS]), int(new_row[_COL_IDX])))
        if old_row != new_row:
            conv_upserts.append(new_row)

    deleted_idxs = [int(r[_COL_IDX]) for cid, r in existing_convs.items() if cid not in active_ids]
    return dirty_items, dirty_old_idxs, ws_root_updates, conv_upserts, deleted_idxs
