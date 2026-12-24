"""Atomic SQLite3 v3 builder, streaming SHA-256 `data_version` digest, and RO metadata helpers."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any

from collector.core.constants import SQLITE_RO_RETRY_ATTEMPTS, SQLITE_RO_RETRY_BASE_DELAY
from collector.core.sqlite_io import (
    close_sqlite_quietly,
    connect_dashboard_ro_with_retry,
    fsync_file,
    is_dashboard_sqlite_fresh,
    is_transient_sqlite_error,
    read_dashboard_meta_quick,
    replace_file_with_retry,
)
from collector.storage.sqlite_rows import DbPreparedData, prepare_sqlite_rows
from collector.storage.sqlite_schema import (
    DB_FILENAME,
    DB_SCHEMA_VERSION,
    MIN_VALID_TS,
    _INDEX_DDL,
    _SCHEMA_DDL,
)

_HASH_LIST_CHUNK_SIZE = 4096

_INSERT_CONVS_SQL = """
INSERT INTO conversations (
    idx, id, id_lower, title, title_lower, workspace, workspace_lower,
    workspace_path, parent, agent, user_msgs, first_ts, last_ts,
    ctx_limit, compactions, is_subagent, root_idx, root_id, depth,
    descendant_count, cur_ctx, peak_ctx, just_compacted, compaction_tokens,
    sub_max_peak_ctx, orphan, parent_idx, has_regular, all_peak_ctx,
    total_user_msgs, search_text, max_ctx_pct
) VALUES (
    ?, ?, ?, ?, ?, ?, ?,
    ?, ?, ?, ?, ?, ?,
    ?, ?, ?, ?, ?, ?,
    ?, ?, ?, ?, ?,
    ?, ?, ?, ?, ?,
    ?, ?, ?
)
"""


def _update_sha256_compact_json(hasher: Any, obj: Any) -> None:
    """Feed compact UTF-8 JSON bytes into `hasher` without materializing huge payloads in memory."""
    if isinstance(obj, dict):
        hasher.update(b"{")
        first = True
        for k, v in obj.items():
            if first:
                first = False
            else:
                hasher.update(b",")
            hasher.update(json.dumps(k, ensure_ascii=False).encode("utf-8"))
            hasher.update(b":")
            if isinstance(v, list) and len(v) > _HASH_LIST_CHUNK_SIZE:
                _update_sha256_compact_json(hasher, v)
            else:
                hasher.update(json.dumps(v, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        hasher.update(b"}")
        return
    if isinstance(obj, list) and len(obj) > _HASH_LIST_CHUNK_SIZE:
        hasher.update(b"[")
        for offset in range(0, len(obj), _HASH_LIST_CHUNK_SIZE):
            if offset > 0:
                hasher.update(b",")
            chunk_str = json.dumps(
                obj[offset:offset + _HASH_LIST_CHUNK_SIZE], ensure_ascii=False, separators=(",", ":")
            )
            hasher.update(chunk_str[1:-1].encode("utf-8"))
        hasher.update(b"]")
        return
    hasher.update(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def compute_data_version(
    payload: dict[str, Any],
    *,
    raw_json: str | None = None,
) -> str:
    """Compute deterministic 24-hex-char SHA-256 digest representing the dashboard payload."""
    hasher = hashlib.sha256()
    if raw_json is not None:
        hasher.update(raw_json.encode("utf-8"))
    else:
        _update_sha256_compact_json(hasher, payload)
    return hasher.hexdigest()[:24]


def _is_transient_sqlite_or_win_err(exc: Exception) -> bool:
    return is_transient_sqlite_error(exc)


def _insert_prepared_tables(conn: sqlite3.Connection, prepared: DbPreparedData) -> None:
    conn.execute("BEGIN")
    conn.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", prepared.meta_rows)
    if prepared.model_rows:
        conn.executemany(
            "INSERT INTO models (idx, name, name_lower, total_tokens, total_requests) VALUES (?, ?, ?, ?, ?)",
            prepared.model_rows,
        )
    if prepared.tool_rows:
        conn.executemany(
            "INSERT INTO tools (idx, name, name_lower, total_calls, total_tokens, total_dur_s) VALUES (?, ?, ?, ?, ?, ?)",
            prepared.tool_rows,
        )
    if prepared.workspace_rows:
        conn.executemany(
            "INSERT INTO workspaces (name, name_lower, workspace_path, rec_count, conv_count, total_tokens) VALUES (?, ?, ?, ?, ?, ?)",
            prepared.workspace_rows,
        )
    if prepared.conv_rows:
        conn.executemany(_INSERT_CONVS_SQL, prepared.conv_rows)
    if prepared.record_rows:
        conn.executemany(
            "INSERT INTO records (seq, ts, conv_idx, root_idx, model_idx, workspace, "
            "input_tokens, cache_read_tokens, output_tokens, dur_s, kind) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            prepared.record_rows,
        )
    if prepared.tool_call_rows:
        conn.executemany(
            "INSERT INTO tool_calls (seq, ts, conv_idx, root_idx, model_idx, workspace, "
            "tool_idx, dur_s, status, input_tokens, cache_read_tokens, output_tokens) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            prepared.tool_call_rows,
        )
    for idx_sql in _INDEX_DDL:
        conn.execute(idx_sql)
    conn.execute("COMMIT")
    conn.execute("ANALYZE")


def _unlink_quietly(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def build_dashboard_sqlite(
    db_path: Path,
    payload: dict[str, Any],
    *,
    data_version: str | None = None,
    raw_json: str | None = None,
    max_valid_ts: int | None = None,
    collect_elapsed_ms: int | None = None,
    replace_fn: Any = None,
    precomputed_tree: dict[str, Any] | None = None,
    content_version: str | None = None,
) -> str:
    """Atomically build `dashboard.sqlite` (schema v3) with fsync and return `data_version`."""
    do_replace = replace_fn or replace_file_with_retry
    db_path.parent.mkdir(parents=True, exist_ok=True)
    version = data_version or compute_data_version(payload, raw_json=raw_json)
    prepared = prepare_sqlite_rows(
        payload, schema_version=DB_SCHEMA_VERSION, data_version=version,
        max_valid_ts=max_valid_ts, collect_elapsed_ms=collect_elapsed_ms,
        precomputed_tree=precomputed_tree, content_version=content_version,
    )
    tmp_path = db_path.parent / f"{db_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    tmp_journal = db_path.parent / f"{tmp_path.name}-journal"
    conn: sqlite3.Connection | None = None
    try:
        _unlink_quietly(tmp_path)
        conn = sqlite3.connect(str(tmp_path), isolation_level=None)
        for pragma in ("page_size = 8192", "journal_mode = OFF", "synchronous = OFF", "locking_mode = EXCLUSIVE", "cache_size = -32768", "temp_store = MEMORY"):
            conn.execute(f"PRAGMA {pragma}")
        conn.executescript(_SCHEMA_DDL)
        _insert_prepared_tables(conn, prepared)
        conn.close()
        conn = None
        fsync_file(tmp_path)
        do_replace(tmp_path, db_path)
    finally:
        close_sqlite_quietly(conn)
        _unlink_quietly(tmp_path)
        _unlink_quietly(tmp_journal)
    return version


__all__ = [
    "DB_FILENAME",
    "DB_SCHEMA_VERSION",
    "MIN_VALID_TS",
    "SQLITE_RO_RETRY_ATTEMPTS",
    "SQLITE_RO_RETRY_BASE_DELAY",
    "_INDEX_DDL",
    "_SCHEMA_DDL",
    "_is_transient_sqlite_or_win_err",
    "_update_sha256_compact_json",
    "build_dashboard_sqlite",
    "compute_data_version",
    "connect_dashboard_ro_with_retry",
    "is_dashboard_sqlite_fresh",
    "read_dashboard_meta_quick",
]
