"""Conversation parent-child hierarchy builder (D3 @[Quote] guard & cycle breaking) and workspace inheritance."""

from __future__ import annotations

from typing import Any

from collector.core.constants import NO_WORKSPACE_LABEL
from collector.core.records import safe_nonneg_int


def _init_subagent_links(
    conversations: list[dict[str, Any]],
) -> tuple[list[int], list[int], list[int]]:
    n = len(conversations)
    id_by_id: dict[str, int] = {}
    for i, cv in enumerate(conversations):
        cid = str(cv.get("id") or "")
        if cid:
            id_by_id[cid] = i

    is_subagent = [0] * n
    parent_idx = [-1] * n
    orphan = [0] * n
    for i, cv in enumerate(conversations):
        parent_id = str(cv.get("parent") or "")
        agent = str(cv.get("agent") or "")
        user_msgs = safe_nonneg_int(cv.get("user_msgs"))
        # D3 guard: human @[Quote] conversations (no agent & user_msgs > 0) are never subagents
        if not parent_id or (not agent and user_msgs > 0):
            continue
        is_subagent[i] = 1
        p = id_by_id.get(parent_id, -1)
        if p != -1 and p != i:
            parent_idx[i] = p
        else:
            orphan[i] = 1
    return is_subagent, parent_idx, orphan


def _assign_walk_depths(
    path: list[int],
    cur: int,
    root: list[int],
    depth: list[int],
) -> None:
    last = len(path) - 1
    if cur == -1:
        root_i = path[last]
        root[root_i] = root_i
        depth[root_i] = 0
        last -= 1
        base_depth = 0
    else:
        root_i = root[cur]
        base_depth = depth[cur]

    for k in range(last, -1, -1):
        base_depth += 1
        root[path[k]] = root_i
        depth[path[k]] = base_depth


def _build_conversation_tree(conversations: list[dict[str, Any]]) -> dict[str, Any]:
    """Replicate assets/app/data-engine.js buildConversationTree with exact D3 & cycle rules."""
    n = len(conversations)
    is_subagent, parent_idx, orphan = _init_subagent_links(conversations)
    root = [-1] * n
    depth = [0] * n
    stamp = [0] * n
    walk_id = 0
    s = 0

    while s < n:
        if root[s] != -1:
            s += 1
            continue
        walk_id += 1
        path: list[int] = []
        cur = s
        while cur != -1 and root[cur] == -1 and stamp[cur] != walk_id:
            stamp[cur] = walk_id
            path.append(cur)
            cur = parent_idx[cur]

        if cur != -1 and root[cur] == -1:
            parent_idx[cur] = -1
            orphan[cur] = 1
            continue

        _assign_walk_depths(path, cur, root, depth)
        s += 1

    descendants: list[list[int]] = [[] for _ in range(n)]
    for d in range(n):
        # Propagate each node up the cycle-free parent chain so intermediate subagents also track their subtrees.
        anc = parent_idx[d]
        while anc != -1:
            descendants[anc].append(d)
            anc = parent_idx[anc]

    return {
        "is_subagent": is_subagent,
        "parent_idx": parent_idx,
        "root": root,
        "depth": depth,
        "orphan": orphan,
        "descendants": descendants,
    }


def _resolve_root_workspaces(
    convs_raw: list[dict[str, Any]],
    root_of: list[int],
) -> tuple[list[str], list[str]]:
    """Inherit effective workspace & workspace_path from root conversation (matches JS state.convWs)."""
    n_convs = len(convs_raw)
    conv_ws: list[str] = [NO_WORKSPACE_LABEL] * n_convs
    conv_ws_path: list[str] = [""] * n_convs
    for i in range(n_convs):
        rc = convs_raw[root_of[i]]
        ws = str(rc.get("workspace") or "").strip()
        conv_ws[i] = ws if ws else NO_WORKSPACE_LABEL
        wp = str(rc.get("workspace_path") or "").strip()
        if not wp:
            wp = str(convs_raw[i].get("workspace_path") or "").strip()
        conv_ws_path[i] = wp
    return conv_ws, conv_ws_path
