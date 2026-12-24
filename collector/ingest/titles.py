"""Linear-time prompt cleaning, conversation title resolution, and subagent ancestor chains."""

from __future__ import annotations

from typing import Any

from collector.core.constants import (
    LOW_QUALITY_TITLE_PREFIXES,
    MAX_FALLBACK_TITLE_LEN,
    MAX_FIRST_USER_EXTRACT_LEN,
    MAX_PREVIEW_TITLE_LEN,
    NO_WORKSPACE_LABEL,
)

_OPEN_TAG_LOWER = "<user_request>"
_CLOSE_TAG_LOWER = "</user_request>"
_OPEN_TAG_LEN = len(_OPEN_TAG_LOWER)
_CLOSE_TAG_LEN = len(_CLOSE_TAG_LOWER)


def slice_first_user_content(raw: str) -> tuple[str, int]:
    """Bound extracted first USER_INPUT content in O(N) while recording cleaned prompt length."""
    if len(raw) <= MAX_FIRST_USER_EXTRACT_LEN:
        cleaned = clean_prompt_text(raw, max_len=None)
        return raw, len(cleaned)

    # Locate <USER_REQUEST> within a bounded prefix to avoid multi-MB lowercasing.
    probe = raw[: MAX_FIRST_USER_EXTRACT_LEN * 4]
    open_pos = probe.lower().find(_OPEN_TAG_LOWER)
    if open_pos >= 0:
        sliced = raw[open_pos : open_pos + MAX_FIRST_USER_EXTRACT_LEN]
    else:
        sliced = raw[:MAX_FIRST_USER_EXTRACT_LEN]
    cleaned = clean_prompt_text(sliced, max_len=None)
    # Record original lower-bound length so >512-char title quality checks stay invariant.
    eff_len = max(len(cleaned), len(raw)) if cleaned else 0
    return sliced, eff_len


def _extract_tagged_user_request(raw: str) -> str | None:
    """Find first non-empty <USER_REQUEST>...</USER_REQUEST> span in strictly O(N) time."""
    low = raw.lower()
    pos = 0
    while True:
        open_idx = low.find(_OPEN_TAG_LOWER, pos)
        if open_idx == -1:
            return None
        inner_start = open_idx + _OPEN_TAG_LEN
        close_idx = low.find(_CLOSE_TAG_LOWER, inner_start)
        if close_idx == -1:
            return None
        inner = raw[inner_start:close_idx]
        if inner.strip():
            return inner
        pos = close_idx + _CLOSE_TAG_LEN


def _strip_unclosed_request_tags(raw: str) -> str:
    """Strip unclosed leading <USER_REQUEST> and/or trailing </USER_REQUEST> in O(N) without regex."""
    cand = raw.lstrip()
    if cand[:_OPEN_TAG_LEN].lower() == _OPEN_TAG_LOWER:
        cand = cand[_OPEN_TAG_LEN:].lstrip()
    else:
        cand = raw

    rstripped = cand.rstrip()
    if rstripped[-_CLOSE_TAG_LEN:].lower() == _CLOSE_TAG_LOWER:
        cand = rstripped[:-_CLOSE_TAG_LEN].rstrip()
    return cand


def clean_prompt_text(raw: str | None, max_len: int | None = None) -> str:
    """Strip <USER_REQUEST> wrapper tags in guaranteed O(N) time and collapse whitespace."""
    if not isinstance(raw, str):
        return ""
    if not raw or raw.isspace():
        return ""

    tagged = _extract_tagged_user_request(raw)
    candidate = tagged if tagged is not None else _strip_unclosed_request_tags(raw)
    collapsed = " ".join(candidate.split())
    if not collapsed:
        return ""
    if max_len is not None and len(collapsed) > max_len:
        return collapsed[:max_len].rstrip() + "…"
    return collapsed


def extract_fallback_title(conv_id: str, first_user_content: str | None, agent: str) -> str:
    """Build a readable fallback title from first USER_INPUT or agent metadata."""
    cleaned = clean_prompt_text(first_user_content, max_len=None)
    if cleaned:
        return cleaned[:MAX_FALLBACK_TITLE_LEN]
    return f"{agent} ({conv_id[:8]})" if agent else f"会话 {conv_id[:8]}"


def _is_low_quality_main_title(
    title: str,
    first_user_content: str | None,
    *,
    first_user_clean_len: int = 0,
) -> bool:
    """Detect low-quality DB titles that should be superseded by a clean Swarm title."""
    t = title.strip()
    if not t or t.startswith(LOW_QUALITY_TITLE_PREFIXES):
        return True
    if not first_user_content:
        return False

    cleaned_prompt = clean_prompt_text(first_user_content, max_len=None)
    if not cleaned_prompt:
        return False
    eff_prompt_len = max(len(cleaned_prompt), int(first_user_clean_len or 0))
    t_cmp = t[:-1].rstrip() if t.endswith("…") else t
    if len(t_cmp) < 12 or eff_prompt_len <= len(t_cmp):
        return False
    if len(t_cmp) <= len(cleaned_prompt):
        return cleaned_prompt.startswith(t_cmp)
    return t_cmp.startswith(cleaned_prompt)


def resolve_main_title(
    conv_id: str,
    meta: dict[str, Any] | None,
    first_user_content: str | None,
    *,
    first_user_clean_len: int = 0,
) -> str:
    """Resolve the best main conversation title from merged title, preview, Swarm title & prompt."""
    m = meta or {}
    db_title = clean_prompt_text(m.get("title", ""), max_len=None)
    effective_db_title = db_title or clean_prompt_text(m.get("preview", ""), max_len=MAX_PREVIEW_TITLE_LEN)
    swarm_title = clean_prompt_text(m.get("swarm_title", ""), max_len=None)
    if swarm_title and _is_low_quality_main_title(
        effective_db_title, first_user_content, first_user_clean_len=first_user_clean_len
    ):
        return swarm_title
    return effective_db_title or extract_fallback_title(conv_id, first_user_content, str(m.get("agent", "")))


def is_true_subagent(meta: dict[str, Any] | None, user_msgs: int) -> bool:
    """Identify subagent/worker sessions (parent present and agent set or zero user messages)."""
    m = meta or {}
    if not str(m.get("parent", "") or "").strip():
        return False
    return bool(str(m.get("agent", "") or "").strip()) or user_msgs == 0


def _is_ancestor_subagent(
    anc_id: str,
    anc_meta: dict[str, Any],
    user_msgs_by_id: dict[str, int] | None,
) -> bool:
    if user_msgs_by_id is None:
        return True
    if anc_id in user_msgs_by_id:
        return is_true_subagent(anc_meta, user_msgs_by_id[anc_id])
    return bool(str(anc_meta.get("agent", "") or "").strip())


def find_root_ancestor(
    conv_id: str,
    metadata: dict[str, dict[str, Any]],
    *,
    user_msgs_by_id: dict[str, int] | None = None,
) -> tuple[str, list[str]]:
    """Walk parent chain with cycle guard; return (root_id, ordered_ancestors_from_parent_to_root)."""
    visited: set[str] = {conv_id}
    ancestors: list[str] = []
    cur = str((metadata.get(conv_id) or {}).get("parent", "") or "").strip()
    root_id = conv_id

    while cur and cur not in visited:
        visited.add(cur)
        ancestors.append(cur)
        root_id = cur
        p_meta = metadata.get(cur)
        if p_meta is None or not _is_ancestor_subagent(cur, p_meta, user_msgs_by_id):
            break
        cur = str(p_meta.get("parent", "") or "").strip()
    return root_id, ancestors


def resolve_subagent_workspace(
    conv_id: str,
    metadata: dict[str, dict[str, Any]],
    ancestors: list[str],
) -> tuple[str, str]:
    """Resolve workspace for a true subagent, inheriting from ancestor chain if missing."""
    m = metadata.get(conv_id) or {}
    ws = str(m.get("workspace") or NO_WORKSPACE_LABEL)
    if ws != NO_WORKSPACE_LABEL:
        return ws, str(m.get("workspace_path") or "")
    for anc_id in ancestors:
        p_meta = metadata.get(anc_id)
        if p_meta is None:
            continue
        p_ws = str(p_meta.get("workspace") or NO_WORKSPACE_LABEL)
        if p_ws != NO_WORKSPACE_LABEL:
            return p_ws, str(p_meta.get("workspace_path") or "")
    return NO_WORKSPACE_LABEL, ""
