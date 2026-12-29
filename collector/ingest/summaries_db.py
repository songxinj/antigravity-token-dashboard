"""Read-only `conversation_summaries.db` and Swarm `members.json` metadata loader."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from collector.core.constants import NO_WORKSPACE_LABEL
from collector.core.records import log_stderr
from collector.core.sqlite_io import (
    connect_sqlite_ro_with_retry,
    is_missing_table_error,
    run_sqlite_ro_with_retry,
    sqlite_ro_snapshot,
)
from collector.ingest.uris import (
    _parse_iso_epoch_sec,
    disambiguate_workspace_labels,
    iter_source_roots,
    parse_workspace,
)

_SUMMARY_OPTIONAL_COLS = (
    "title",
    "preview",
    "last_modified_time",
    "workspace_uris",
    "agent_name",
    "parent_conversation_id",
)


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


def _read_parents_table(cur: sqlite3.Cursor) -> dict[str, str]:
    """Read `conversation_parents`; tolerate missing table ONLY, re-raising lock/IO errors."""
    parents: dict[str, str] = {}
    try:
        rows = cur.execute("SELECT conversation_id, parent_id FROM conversation_parents").fetchall()
    except sqlite3.OperationalError as exc:
        if is_missing_table_error(exc):
            return parents
        raise

    for child_id, parent_id in rows:
        cid = str(child_id).strip() if child_id else ""
        pid = str(parent_id).strip() if parent_id else ""
        if cid and pid:
            parents[cid] = pid
    return parents


def _query_summaries_once(conn: sqlite3.Connection) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    with sqlite_ro_snapshot(conn) as cur:
        cols = {
            str(row[1]).lower()
            for row in cur.execute("PRAGMA table_info(conversation_summaries)").fetchall()
            if len(row) > 1
        }
        if "conversation_id" not in cols:
            return {}, {}

        col_exprs = [col if col in cols else "''" for col in _SUMMARY_OPTIONAL_COLS]
        rows = cur.execute(f"SELECT conversation_id, {', '.join(col_exprs)} FROM conversation_summaries").fetchall()
        parents = _read_parents_table(cur)

    summaries: dict[str, dict[str, Any]] = {}
    for conv_id, title, preview, last_mod, ws_uris, agent_name, parent_id in rows:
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
    return summaries, parents


def _read_single_summaries_db_checked(
    db_path: Path,
    *,
    open_fn: Callable[..., sqlite3.Connection] = connect_sqlite_ro_with_retry,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[bool, dict[str, dict[str, Any]], dict[str, str]]:
    """Read conversation_summaries & conversation_parents with single-layer RO retry."""
    if not db_path.is_file():
        return True, {}, {}

    ok, result, last_exc = run_sqlite_ro_with_retry(
        db_path,
        _query_summaries_once,
        open_fn=open_fn,
        sleep_fn=sleep_fn,
    )
    if ok and result is not None:
        return True, result[0], result[1]
    if last_exc is not None:
        log_stderr(f"[警告] 只读打开或查询 {db_path} 失败 ({last_exc})，跳过该元数据文件")
    return False, {}, {}


def _read_single_summaries_db(
    db_path: Path,
    *,
    open_fn: Callable[..., sqlite3.Connection] = connect_sqlite_ro_with_retry,
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Compatibility wrapper returning (summaries, parents) from a single summaries DB."""
    _ok, summaries, parents = _read_single_summaries_db_checked(db_path, open_fn=open_fn)
    return summaries, parents


def _extract_swarm_title_from_file(mpath: Path) -> str:
    try:
        raw = json.loads(mpath.read_text(encoding="utf-8", errors="replace"))
    except FileNotFoundError:
        return ""
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        log_stderr(f"[警告] 读取 Swarm members.json 失败 ({mpath}: {exc})")
        return ""
    if not isinstance(raw, dict):
        return ""
    title = raw.get("title")
    return " ".join(title.split()) if isinstance(title, str) else ""


def load_swarm_titles(root_dir: Path, is_default_root: bool = True) -> dict[str, str]:
    """Load clean Swarm titles from brain/*/.system_generated/swarm/members.json (newest wins)."""
    titles: dict[str, str] = {}
    ranks: dict[str, tuple[int, int]] = {}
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
            mpath = Path(entry.path) / ".system_generated" / "swarm" / "members.json"
            try:
                st = os.stat(mpath)
            except OSError:
                continue
            rank = (int(st.st_mtime_ns), int(st.st_size))
            if entry.name in ranks and rank <= ranks[entry.name]:
                continue
            cleaned = _extract_swarm_title_from_file(mpath)
            if cleaned:
                ranks[entry.name] = rank
                titles[entry.name] = cleaned
    return titles


def _merge_summary_entry(cur_meta: dict[str, Any], incoming: dict[str, Any]) -> None:
    incoming_newer = int(incoming.get("last_mod_ts") or 0) > int(cur_meta.get("last_mod_ts") or 0)
    for key in ("title", "preview", "last_mod_ts", "agent", "parent"):
        if incoming[key] and (incoming_newer or not cur_meta[key]):
            cur_meta[key] = incoming[key]
    if incoming["workspace"] != NO_WORKSPACE_LABEL and (incoming_newer or cur_meta["workspace"] == NO_WORKSPACE_LABEL):
        cur_meta["workspace"] = incoming["workspace"]
        cur_meta["workspace_path"] = incoming["workspace_path"]


def _absorb_db_summaries(
    metadata: dict[str, dict[str, Any]],
    parent_links: dict[str, str],
    db_summaries: dict[str, dict[str, Any]],
    db_parents: dict[str, str],
) -> None:
    for cid, entry in db_summaries.items():
        if cid not in metadata:
            metadata[cid] = entry
        else:
            _merge_summary_entry(metadata[cid], entry)
    for cid, pid in db_parents.items():
        parent_links.setdefault(cid, pid)


def load_conversation_metadata(
    root_dir: Path,
    is_default_root: bool = True,
    *,
    swarm_titles: dict[str, str] | None = None,
    meta_status_out: dict[str, Any] | None = None,
    read_db_fn: Callable[[Path], tuple[bool, dict[str, dict[str, Any]], dict[str, str]]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Load and merge conversation metadata, previews, Swarm titles & parent links."""
    roots = iter_source_roots(root_dir, is_default_root)
    candidate_dbs = [r / "conversation_summaries.db" for r in roots]
    existing_dbs = [p for p in candidate_dbs if p.is_file()]
    reader = read_db_fn or _read_single_summaries_db_checked
    metadata: dict[str, dict[str, Any]] = {}
    parent_links: dict[str, str] = {}
    failed_dbs: list[str] = []

    if not existing_dbs:
        log_stderr(f"[警告] 未找到会话元数据数据库: {candidate_dbs[0]}，将使用兜底标题")
    for db_path in existing_dbs:
        ok, db_summaries, db_parents = reader(db_path)
        if not ok:
            failed_dbs.append(str(db_path))
            continue
        _absorb_db_summaries(metadata, parent_links, db_summaries, db_parents)

    for cid, pid in parent_links.items():
        if cid not in metadata:
            metadata[cid] = _empty_meta_entry(parent=pid)
        elif not metadata[cid]["parent"]:
            metadata[cid]["parent"] = pid

    resolved_swarms = (
        swarm_titles if swarm_titles is not None else load_swarm_titles(root_dir, is_default_root=is_default_root)
    )
    for cid, stitle in resolved_swarms.items():
        if cid not in metadata:
            metadata[cid] = _empty_meta_entry(swarm_title=stitle)
        else:
            metadata[cid]["swarm_title"] = stitle

    disambiguate_workspace_labels(metadata)
    if meta_status_out is not None:
        meta_status_out["ok"] = len(failed_dbs) == 0
        meta_status_out["failed_dbs"] = failed_dbs
    return metadata


def compute_metadata_content_hash(metadata: dict[str, dict[str, Any]]) -> str:
    """Hash downstream-visible metadata fields to short-circuit no-op summaries.db WAL writes."""
    parts: list[str] = []
    for cid in sorted(metadata.keys()):
        m = metadata[cid]
        parts.append(
            f"{cid}\x1f{m.get('title', '')}\x1f{m.get('preview', '')}\x1f"
            f"{int(m.get('last_mod_ts') or 0)}\x1f{m.get('workspace', '')}\x1f"
            f"{m.get('workspace_path', '')}\x1f{m.get('agent', '')}\x1f"
            f"{m.get('parent', '')}\x1f{m.get('swarm_title', '')}"
        )
    return hashlib.blake2b("\x1e".join(parts).encode("utf-8"), digest_size=16).hexdigest()
