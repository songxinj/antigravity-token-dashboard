"""Conversation metadata, workspace URIs, disambiguation, title resolution, and subagent chains."""

from __future__ import annotations

import json
import os
import sqlite3
import time
import urllib.parse
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from collector.models import (
    CLOSE_USER_REQUEST_RE,
    LOW_QUALITY_TITLE_PREFIXES,
    MAX_FALLBACK_TITLE_LEN,
    MAX_PREVIEW_TITLE_LEN,
    NO_WORKSPACE_LABEL,
    OPEN_USER_REQUEST_RE,
    SIBLING_DIR_NAMES,
    SQLITE_RETRY_ATTEMPTS,
    SQLITE_RETRY_DELAY_SEC,
    USER_REQUEST_RE,
    WIN_DRIVE_URI_RE,
    is_valid_record_ts,
    log_stderr,
)
from collector.sqlite_utils import close_sqlite_quietly, connect_sqlite_ro_with_retry


def iter_source_roots(root_dir: Path, is_default_root: bool) -> list[Path]:
    """Return ordered, deduplicated source root directories to scan."""
    candidates: list[Path] = [root_dir]
    if is_default_root:
        gemini_parent = root_dir.parent
        candidates.extend(gemini_parent / name for name in SIBLING_DIR_NAMES)

    roots: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        try:
            key = os.path.normcase(str(path.resolve()))
        except OSError:
            key = os.path.normcase(str(path))
        if key not in seen:
            seen.add(key)
            roots.append(path)
    return roots


def parse_workspace(raw_uris: str | None) -> tuple[str, str]:
    """Parse workspace_uris JSON string into (workspace_label, workspace_path)."""
    if not raw_uris:
        return NO_WORKSPACE_LABEL, ""
    try:
        parsed = json.loads(raw_uris)
    except Exception:
        return NO_WORKSPACE_LABEL, ""

    if isinstance(parsed, str):
        candidates = [parsed]
    elif isinstance(parsed, list):
        candidates = parsed
    else:
        return NO_WORKSPACE_LABEL, ""

    uri = ""
    for item in candidates:
        if isinstance(item, str) and item.strip():
            uri = item.strip()
            break
    if not uri:
        return NO_WORKSPACE_LABEL, ""

    if uri.startswith("file:///"):
        rest = uri[8:]
        raw_path = rest if WIN_DRIVE_URI_RE.match(rest) else "/" + rest
    elif uri.startswith("file://"):
        rest = uri[7:]
        raw_path = rest if WIN_DRIVE_URI_RE.match(rest) else "//" + rest.lstrip("/")
    else:
        raw_path = uri

    unquoted = urllib.parse.unquote(raw_path).strip().replace("\\", "/")
    if not unquoted:
        return NO_WORKSPACE_LABEL, ""

    if len(unquoted) >= 2 and unquoted[1] == ":" and unquoted[0].isalpha():
        unquoted = unquoted[0].upper() + unquoted[1:]

    is_win_root = len(unquoted) == 3 and unquoted[1:] == ":/"
    if len(unquoted) > 1 and not is_win_root:
        unquoted = unquoted.rstrip("/")

    if unquoted == "/":
        label = "/"
    elif len(unquoted) in (2, 3) and unquoted[1] == ":" and unquoted.rstrip("/") == unquoted[:2]:
        label = unquoted[:2]
    else:
        label = unquoted.rsplit("/", 1)[-1] or unquoted

    return label, unquoted


def _canonical_ws_path_key(raw_path: str) -> str:
    """Normalize a workspace path for collision comparison (case-insensitive on Windows paths)."""
    if len(raw_path) >= 2 and raw_path[1] == ":" and raw_path[0].isalpha():
        return raw_path.lower()
    return raw_path


def _trailing_path_label(raw_path: str, depth: int) -> str:
    parts = [p for p in raw_path.split("/") if p]
    if not parts or depth >= len(parts):
        return raw_path
    return "/".join(parts[-depth:])


def disambiguate_workspace_labels(metadata: dict[str, dict[str, Any]]) -> None:
    """Include parent path segments ONLY when distinct workspace roots share the same leaf name."""
    by_label: dict[str, dict[str, str]] = defaultdict(dict)
    for entry in metadata.values():
        ws = str(entry.get("workspace") or NO_WORKSPACE_LABEL)
        ws_path = str(entry.get("workspace_path") or "").strip()
        if ws == NO_WORKSPACE_LABEL or not ws_path:
            continue
        canon = _canonical_ws_path_key(ws_path)
        if canon not in by_label[ws]:
            by_label[ws][canon] = ws_path

    relabelled: dict[str, str] = {}
    for _base_label, canon_to_raw in by_label.items():
        if len(canon_to_raw) <= 1:
            continue
        items = list(canon_to_raw.items())
        max_segs = max(len([p for p in raw.split("/") if p]) for _, raw in items)
        resolved_map: dict[str, str] = {}
        depth = 2
        while depth <= max_segs + 1:
            tentative = {canon: _trailing_path_label(raw, depth) for canon, raw in items}
            if len(set(tentative.values())) == len(tentative):
                resolved_map = tentative
                break
            depth += 1
        if not resolved_map:
            resolved_map = {canon: raw for canon, raw in items}
        relabelled.update(resolved_map)

    if not relabelled:
        return

    for entry in metadata.values():
        ws_path = str(entry.get("workspace_path") or "").strip()
        if not ws_path:
            continue
        new_lbl = relabelled.get(_canonical_ws_path_key(ws_path))
        if new_lbl:
            entry["workspace"] = new_lbl


def parse_datetime_utc(value: Any) -> datetime | None:
    """Parse ISO-8601 UTC timestamp string into timezone-aware datetime."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _parse_iso_epoch_sec(value: Any) -> int:
    """Parse ISO-8601 datetime into valid UTC epoch seconds or 0."""
    dt = parse_datetime_utc(value)
    if dt is None:
        return 0
    ts = int(dt.timestamp())
    return ts if is_valid_record_ts(ts) else 0


def _read_single_summaries_db_checked(
    db_path: Path,
) -> tuple[bool, dict[str, dict[str, Any]], dict[str, str]]:
    """Read conversation_summaries & conversation_parents with RO retry + immutable fallback.

    Returns `(ok, summaries, parents)` so callers can disable fast-path caching on read failure.
    """
    if not db_path.is_file():
        return True, {}, {}

    last_exc: Exception | None = None
    for attempt in range(SQLITE_RETRY_ATTEMPTS):
        conn: sqlite3.Connection | None = None
        summaries: dict[str, dict[str, Any]] = {}
        parents: dict[str, str] = {}
        try:
            conn = connect_sqlite_ro_with_retry(
                db_path,
                max_attempts=SQLITE_RETRY_ATTEMPTS,
                base_delay=SQLITE_RETRY_DELAY_SEC,
                linear_backoff=True,
                probe_sql="SELECT 1 FROM sqlite_master LIMIT 1",
                allow_immutable=True,
            )
            cur = conn.cursor()
            cols = {
                str(row[1]).lower()
                for row in cur.execute("PRAGMA table_info(conversation_summaries)").fetchall()
                if len(row) > 1
            }
            if "conversation_id" not in cols:
                return True, summaries, parents

            col_exprs = [
                col if col in cols else "''"
                for col in (
                    "title", "preview", "last_modified_time",
                    "workspace_uris", "agent_name", "parent_conversation_id",
                )
            ]
            cur.execute(f"SELECT conversation_id, {', '.join(col_exprs)} FROM conversation_summaries")
            for conv_id, title, preview, last_mod, ws_uris, agent_name, parent_id in cur.fetchall():
                if not conv_id:
                    continue
                ws_label, ws_path = parse_workspace(ws_uris)
                summaries[str(conv_id)] = {
                    "title": " ".join(str(title).split()) if title else "",
                    "preview": " ".join(str(preview).split()) if preview else "",
                    "last_mod_ts": _parse_iso_epoch_sec(last_mod),
                    "workspace": ws_label,
                    "workspace_path": ws_path,
                    "agent": str(agent_name).strip() if agent_name else "",
                    "parent": str(parent_id).strip() if parent_id else "",
                    "swarm_title": "",
                }

            try:
                for child_id, parent_id in cur.execute(
                    "SELECT conversation_id, parent_id FROM conversation_parents"
                ).fetchall():
                    cid = str(child_id).strip() if child_id else ""
                    pid = str(parent_id).strip() if parent_id else ""
                    if cid and pid:
                        parents[cid] = pid
            except sqlite3.OperationalError:
                pass

            return True, summaries, parents
        except sqlite3.OperationalError as exc:
            last_exc = exc
            msg = str(exc).lower()
            if attempt < SQLITE_RETRY_ATTEMPTS - 1 and ("locked" in msg or "busy" in msg):
                time.sleep(SQLITE_RETRY_DELAY_SEC * (attempt + 1))
                continue
            break
        except Exception as exc:
            last_exc = exc
            break
        finally:
            close_sqlite_quietly(conn)

    if last_exc is not None:
        log_stderr(f"[警告] 只读打开或查询 {db_path} 失败 ({last_exc})，跳过该元数据文件")
    return False, {}, {}


def _read_single_summaries_db(
    db_path: Path,
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Compatibility wrapper returning (summaries, parents) from a single summaries DB."""
    _ok, summaries, parents = _read_single_summaries_db_checked(db_path)
    return summaries, parents


def load_swarm_titles(root_dir: Path, is_default_root: bool = True) -> dict[str, str]:
    """Load clean Swarm titles from brain/*/.system_generated/swarm/members.json via os.scandir."""
    titles: dict[str, str] = {}
    for src_root in iter_source_roots(root_dir, is_default_root):
        bdir = src_root / "brain"
        try:
            with os.scandir(bdir) as it:
                entries = sorted(
                    (e for e in it if e.is_dir(follow_symlinks=False)),
                    key=lambda e: e.name,
                )
        except OSError:
            continue
        for entry in entries:
            conv_id = entry.name
            if conv_id in titles:
                continue
            mpath = Path(entry.path) / ".system_generated" / "swarm" / "members.json"
            try:
                raw = json.loads(mpath.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                continue
            if isinstance(raw, dict):
                t = raw.get("title")
                if isinstance(t, str):
                    cleaned = " ".join(t.split())
                    if cleaned:
                        titles[conv_id] = cleaned
    return titles


def _empty_meta_entry(*, parent: str = "", swarm_title: str = "") -> dict[str, Any]:
    return {
        "title": "",
        "preview": "",
        "last_mod_ts": 0,
        "workspace": NO_WORKSPACE_LABEL,
        "workspace_path": "",
        "agent": "",
        "parent": parent,
        "swarm_title": swarm_title,
    }


def load_conversation_metadata(
    root_dir: Path,
    is_default_root: bool = True,
    *,
    swarm_titles: dict[str, str] | None = None,
    meta_status_out: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Load and merge conversation metadata, previews, Swarm titles & parent links."""
    roots = iter_source_roots(root_dir, is_default_root)
    candidate_dbs = [r / "conversation_summaries.db" for r in roots]
    existing_dbs = [p for p in candidate_dbs if p.is_file()]

    metadata: dict[str, dict[str, Any]] = {}
    parent_links: dict[str, str] = {}
    failed_dbs: list[str] = []

    if not existing_dbs:
        log_stderr(f"[警告] 未找到会话元数据数据库: {candidate_dbs[0]}，将使用兜底标题")
    else:
        for db_path in existing_dbs:
            ok, db_summaries, db_parents = _read_single_summaries_db_checked(db_path)
            if not ok:
                failed_dbs.append(str(db_path))
                continue
            for cid, entry in db_summaries.items():
                cur_meta = metadata.get(cid)
                if cur_meta is None:
                    metadata[cid] = entry
                else:
                    for key in ("title", "preview", "last_mod_ts", "agent", "parent"):
                        if not cur_meta[key] and entry[key]:
                            cur_meta[key] = entry[key]
                    if (
                        cur_meta["workspace"] == NO_WORKSPACE_LABEL
                        and entry["workspace"] != NO_WORKSPACE_LABEL
                    ):
                        cur_meta["workspace"] = entry["workspace"]
                        cur_meta["workspace_path"] = entry["workspace_path"]

            for cid, pid in db_parents.items():
                parent_links.setdefault(cid, pid)

    for cid, pid in parent_links.items():
        if cid not in metadata:
            metadata[cid] = _empty_meta_entry(parent=pid)
        elif not metadata[cid]["parent"]:
            metadata[cid]["parent"] = pid

    loaded_swarm_titles = (
        swarm_titles
        if swarm_titles is not None
        else load_swarm_titles(root_dir, is_default_root=is_default_root)
    )
    for cid, swarm_title in loaded_swarm_titles.items():
        if cid not in metadata:
            metadata[cid] = _empty_meta_entry(swarm_title=swarm_title)
        else:
            metadata[cid]["swarm_title"] = swarm_title

    disambiguate_workspace_labels(metadata)

    if meta_status_out is not None:
        meta_status_out["ok"] = len(failed_dbs) == 0
        meta_status_out["failed_dbs"] = failed_dbs

    return metadata


# ---------------------------------------------------------------------------
# Title Cleaning, Subagent Detection & Ancestor Resolution
# ---------------------------------------------------------------------------


def clean_prompt_text(raw: str | None, max_len: int | None = None) -> str:
    """Strip <USER_REQUEST> wrapper tags (even when unclosed/truncated) and collapse whitespace."""
    if not isinstance(raw, str) or not raw.strip():
        return ""
    match = USER_REQUEST_RE.search(raw)
    if match and match.group(1).strip():
        candidate = match.group(1)
    else:
        candidate = OPEN_USER_REQUEST_RE.sub("", raw)
        candidate = CLOSE_USER_REQUEST_RE.sub("", candidate)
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


def _is_low_quality_main_title(title: str, first_user_content: str | None) -> bool:
    """Detect low-quality DB titles that should be superseded by a clean Swarm title."""
    t = title.strip()
    if not t or t.startswith(LOW_QUALITY_TITLE_PREFIXES):
        return True
    if first_user_content:
        cleaned_prompt = clean_prompt_text(first_user_content, max_len=None)
        t_cmp = t[:-1].rstrip() if t.endswith("…") else t
        if cleaned_prompt and len(t_cmp) >= 12 and len(cleaned_prompt) > len(t_cmp):
            return cleaned_prompt.startswith(t_cmp)
    return False


def resolve_main_title(conv_id: str, meta: dict[str, Any] | None, first_user_content: str | None) -> str:
    """Resolve the best main conversation title from merged title, preview, Swarm title & prompt."""
    m = meta or {}
    db_title = clean_prompt_text(m.get("title", ""), max_len=None)
    effective_db_title = db_title or clean_prompt_text(m.get("preview", ""), max_len=MAX_PREVIEW_TITLE_LEN)
    swarm_title = clean_prompt_text(m.get("swarm_title", ""), max_len=None)
    if swarm_title and _is_low_quality_main_title(effective_db_title, first_user_content):
        return swarm_title
    return effective_db_title or extract_fallback_title(conv_id, first_user_content, str(m.get("agent", "")))


def is_true_subagent(meta: dict[str, Any] | None, user_msgs: int) -> bool:
    """Identify subagent/worker sessions (parent present and agent set or zero user messages)."""
    m = meta or {}
    if not str(m.get("parent", "") or "").strip():
        return False
    return bool(str(m.get("agent", "") or "").strip()) or user_msgs == 0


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
        if p_meta is None:
            break
        if user_msgs_by_id is not None:
            if cur in user_msgs_by_id:
                if not is_true_subagent(p_meta, user_msgs_by_id[cur]):
                    break
            elif not str(p_meta.get("agent", "") or "").strip():
                break
        nxt = str(p_meta.get("parent", "") or "").strip()
        if not nxt:
            break
        cur = nxt
    return root_id, ancestors


def resolve_subagent_workspace(
    conv_id: str, metadata: dict[str, dict[str, Any]], ancestors: list[str]
) -> tuple[str, str]:
    """Resolve workspace for a true subagent, inheriting from ancestor chain if missing."""
    m = metadata.get(conv_id) or {}
    ws = str(m.get("workspace") or NO_WORKSPACE_LABEL)
    if ws != NO_WORKSPACE_LABEL:
        return ws, str(m.get("workspace_path") or "")
    for anc_id in ancestors:
        p_meta = metadata.get(anc_id)
        if p_meta is not None:
            p_ws = str(p_meta.get("workspace") or NO_WORKSPACE_LABEL)
            if p_ws != NO_WORKSPACE_LABEL:
                return p_ws, str(p_meta.get("workspace_path") or "")
    return NO_WORKSPACE_LABEL, ""
