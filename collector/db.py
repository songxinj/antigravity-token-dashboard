"""Atomic SQLite3 schema v3 builder and metadata reader for `data/dashboard.sqlite`."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any

from collector.cache import _replace_with_retry
from collector.db_aggregate import (  # noqa: F401
    _build_conversation_tree,
    _sanitize_duration,
    prepare_sqlite_rows,
)
from collector.models import MIN_VALID_EPOCH_SEC
from collector.sqlite_utils import (
    close_sqlite_quietly,
    connect_sqlite_ro_with_retry,
    fsync_file,
    is_transient_sqlite_error,
)

DB_SCHEMA_VERSION = 3
DB_FILENAME = "dashboard.sqlite"
MIN_VALID_TS = MIN_VALID_EPOCH_SEC
SQLITE_RO_RETRY_ATTEMPTS = 6
SQLITE_RO_RETRY_BASE_DELAY = 0.03

_SCHEMA_DDL = """
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE models (
    idx INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    name_lower TEXT NOT NULL,
    total_tokens INTEGER NOT NULL,
    total_requests INTEGER NOT NULL
);
CREATE TABLE tools (
    idx INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    name_lower TEXT NOT NULL,
    total_calls INTEGER NOT NULL,
    total_tokens INTEGER NOT NULL,
    total_dur_s REAL NOT NULL
);
CREATE TABLE workspaces (
    name TEXT PRIMARY KEY,
    name_lower TEXT NOT NULL,
    workspace_path TEXT NOT NULL DEFAULT '',
    rec_count INTEGER NOT NULL,
    conv_count INTEGER NOT NULL,
    total_tokens INTEGER NOT NULL
);
CREATE TABLE conversations (
    idx INTEGER PRIMARY KEY,
    id TEXT UNIQUE NOT NULL,
    id_lower TEXT NOT NULL,
    title TEXT NOT NULL,
    title_lower TEXT NOT NULL,
    workspace TEXT NOT NULL,
    workspace_lower TEXT NOT NULL,
    workspace_path TEXT NOT NULL,
    parent TEXT NOT NULL,
    agent TEXT NOT NULL,
    user_msgs INTEGER NOT NULL,
    first_ts INTEGER NOT NULL,
    last_ts INTEGER NOT NULL,
    ctx_limit INTEGER NOT NULL,
    compactions INTEGER NOT NULL,
    is_subagent INTEGER NOT NULL,
    root_idx INTEGER NOT NULL,
    root_id TEXT NOT NULL,
    depth INTEGER NOT NULL,
    descendant_count INTEGER NOT NULL,
    cur_ctx INTEGER NOT NULL,
    peak_ctx INTEGER NOT NULL,
    just_compacted INTEGER NOT NULL,
    compaction_tokens INTEGER NOT NULL,
    sub_max_peak_ctx INTEGER NOT NULL,
    orphan INTEGER NOT NULL DEFAULT 0,
    parent_idx INTEGER NOT NULL DEFAULT -1,
    has_regular INTEGER NOT NULL DEFAULT 0,
    all_peak_ctx INTEGER NOT NULL DEFAULT 0,
    total_user_msgs INTEGER NOT NULL DEFAULT 0,
    search_text TEXT NOT NULL DEFAULT ''
);
CREATE TABLE records (
    seq INTEGER PRIMARY KEY,
    ts INTEGER NOT NULL,
    conv_idx INTEGER NOT NULL,
    root_idx INTEGER NOT NULL,
    model_idx INTEGER NOT NULL,
    workspace TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    cache_read_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    dur_s REAL NOT NULL,
    kind INTEGER NOT NULL
);
CREATE TABLE tool_calls (
    seq INTEGER PRIMARY KEY,
    ts INTEGER NOT NULL,
    conv_idx INTEGER NOT NULL,
    root_idx INTEGER NOT NULL,
    model_idx INTEGER NOT NULL,
    workspace TEXT NOT NULL,
    tool_idx INTEGER NOT NULL,
    dur_s REAL NOT NULL,
    status INTEGER NOT NULL,
    input_tokens INTEGER NOT NULL,
    cache_read_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL
);
"""

_INDEX_DDL = (
    "CREATE INDEX idx_rec_ts_model_ws ON records (ts, model_idx, workspace)",
    "CREATE INDEX idx_rec_model_ts ON records (model_idx, ts)",
    "CREATE INDEX idx_rec_ws_ts ON records (workspace, ts)",
    "CREATE INDEX idx_rec_root_ts ON records (root_idx, ts)",
    "CREATE INDEX idx_rec_conv_ts ON records (conv_idx, ts)",
    "CREATE INDEX idx_conv_root ON conversations (root_idx)",
    "CREATE INDEX idx_tc_ts_model_ws ON tool_calls (ts, model_idx, workspace)",
    "CREATE INDEX idx_tc_root_ts ON tool_calls (root_idx, ts)",
    "CREATE INDEX idx_tc_conv_ts ON tool_calls (conv_idx, ts)",
    "CREATE INDEX idx_tc_tool_ts ON tool_calls (tool_idx, ts)",
)


_HASH_LIST_CHUNK_SIZE = 4096


def _update_sha256_compact_json(hasher: Any, obj: Any) -> None:
    """Feed compact UTF-8 JSON bytes into `hasher` without materializing huge payloads in memory.

    Produces the exact same byte stream as `json.dumps(obj, ensure_ascii=False, separators=(",", ":"))`
    while chunking large lists (records / tool_calls) through C-accelerated `json.dumps`.
    """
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
            chunk_str = json.dumps(obj[offset:offset + _HASH_LIST_CHUNK_SIZE], ensure_ascii=False, separators=(",", ":"))
            # Strip enclosing '[' and ']' from chunk serialization.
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
    """Compatibility alias delegating to collector.sqlite_utils.is_transient_sqlite_error."""
    return is_transient_sqlite_error(exc)


def connect_dashboard_ro_with_retry(
    db_path: Path,
    *,
    max_attempts: int = SQLITE_RO_RETRY_ATTEMPTS,
) -> sqlite3.Connection:
    """Open `dashboard.sqlite` strictly read-only (`?mode=ro`) via shared retry helper."""
    return connect_sqlite_ro_with_retry(
        db_path,
        max_attempts=max_attempts,
        base_delay=SQLITE_RO_RETRY_BASE_DELAY,
        max_delay=0.4,
        backoff=1.6,
        linear_backoff=False,
        probe_sql=None,
        pragmas=("PRAGMA query_only = ON", "PRAGMA temp_store = MEMORY"),
        allow_immutable=True,
        check_exists=True,
    )


def build_dashboard_sqlite(
    db_path: Path,
    payload: dict[str, Any],
    *,
    data_version: str | None = None,
    raw_json: str | None = None,
    max_valid_ts: int | None = None,
    collect_elapsed_ms: int | None = None,
) -> str:
    """Atomically build `dashboard.sqlite` (schema v3) with fsync and return `data_version`."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    version = data_version or compute_data_version(payload, raw_json=raw_json)
    prepared = prepare_sqlite_rows(
        payload,
        schema_version=DB_SCHEMA_VERSION,
        data_version=version,
        max_valid_ts=max_valid_ts,
        collect_elapsed_ms=collect_elapsed_ms,
    )

    suffix = f".{os.getpid()}.{threading.get_ident()}.tmp"
    tmp_path = db_path.parent / f"{db_path.name}{suffix}"
    tmp_journal = db_path.parent / f"{tmp_path.name}-journal"

    conn: sqlite3.Connection | None = None
    try:
        if tmp_path.exists():
            tmp_path.unlink()
        conn = sqlite3.connect(str(tmp_path), isolation_level=None)
        conn.execute("PRAGMA page_size = 8192")
        conn.execute("PRAGMA journal_mode = OFF")
        conn.execute("PRAGMA synchronous = OFF")
        conn.execute("PRAGMA locking_mode = EXCLUSIVE")
        conn.execute("PRAGMA cache_size = -32768")
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.executescript(_SCHEMA_DDL)

        conn.execute("BEGIN")
        conn.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", prepared.meta_rows)
        if prepared.model_rows:
            conn.executemany(
                "INSERT INTO models (idx, name, name_lower, total_tokens, total_requests) "
                "VALUES (?, ?, ?, ?, ?)",
                prepared.model_rows,
            )
        if prepared.tool_rows:
            conn.executemany(
                "INSERT INTO tools (idx, name, name_lower, total_calls, total_tokens, total_dur_s) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                prepared.tool_rows,
            )
        if prepared.workspace_rows:
            conn.executemany(
                "INSERT INTO workspaces (name, name_lower, workspace_path, rec_count, conv_count, total_tokens) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                prepared.workspace_rows,
            )
        if prepared.conv_rows:
            conn.executemany(
                """
                INSERT INTO conversations (
                    idx, id, id_lower, title, title_lower, workspace, workspace_lower,
                    workspace_path, parent, agent, user_msgs, first_ts, last_ts,
                    ctx_limit, compactions, is_subagent, root_idx, root_id, depth,
                    descendant_count, cur_ctx, peak_ctx, just_compacted, compaction_tokens,
                    sub_max_peak_ctx, orphan, parent_idx, has_regular, all_peak_ctx,
                    total_user_msgs, search_text
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?
                )
                """,
                prepared.conv_rows,
            )
        if prepared.record_rows:
            conn.executemany(
                """
                INSERT INTO records (
                    seq, ts, conv_idx, root_idx, model_idx, workspace,
                    input_tokens, cache_read_tokens, output_tokens, dur_s, kind
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                prepared.record_rows,
            )
        if prepared.tool_call_rows:
            conn.executemany(
                """
                INSERT INTO tool_calls (
                    seq, ts, conv_idx, root_idx, model_idx, workspace,
                    tool_idx, dur_s, status, input_tokens, cache_read_tokens, output_tokens
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                prepared.tool_call_rows,
            )

        for idx_sql in _INDEX_DDL:
            conn.execute(idx_sql)
        conn.execute("COMMIT")
        conn.execute("ANALYZE")
        conn.close()
        conn = None

        fsync_file(tmp_path)
        _replace_with_retry(tmp_path, db_path)
    finally:
        close_sqlite_quietly(conn)
        for cleanup_p in (tmp_path, tmp_journal):
            try:
                if cleanup_p.exists():
                    cleanup_p.unlink()
            except OSError:
                pass

    return version


def read_dashboard_meta_quick(db_path: Path) -> dict[str, str] | None:
    """Read key-value rows from `meta` in read-only mode, returning None if missing/invalid."""
    conn: sqlite3.Connection | None = None
    try:
        conn = connect_dashboard_ro_with_retry(db_path)
        rows = conn.execute("SELECT key, value FROM meta").fetchall()
        return {str(k): str(v) for k, v in rows}
    except Exception:
        return None
    finally:
        close_sqlite_quietly(conn)


def is_dashboard_sqlite_fresh(
    db_path: Path,
    expected_data_version: str | None = None,
) -> bool:
    """Return True iff `dashboard.sqlite` exists with current schema_version (and optional data_version)."""
    meta = read_dashboard_meta_quick(db_path)
    if not meta:
        return False
    if meta.get("schema_version") != str(DB_SCHEMA_VERSION):
        return False
    ver = meta.get("data_version") or ""
    if not ver:
        return False
    if expected_data_version is not None and ver != expected_data_version:
        return False
    return True
