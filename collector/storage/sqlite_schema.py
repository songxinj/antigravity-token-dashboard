"""SQLite3 schema v4 DDL, canonical column constants, and shared sidecar/rollback utilities."""

from __future__ import annotations

from pathlib import Path

from collector.core.constants import (
    DB_FILENAME,
    DB_SCHEMA_VERSION,
    MIN_VALID_EPOCH_SEC,
    PACKED_MAX_MODEL_IDX,
    PACKED_MAX_ROOT_IDX,
)
from collector.core.sqlite_io import rollback_sqlite_quietly

MIN_VALID_TS = MIN_VALID_EPOCH_SEC

MAX_STABLE_CONV_IDX = 10_000_000
MAX_STABLE_MODEL_IDX = 4000

CONV_COLUMNS: tuple[str, ...] = (
    "idx", "id", "id_lower", "title", "title_lower", "workspace", "workspace_lower",
    "workspace_path", "parent", "agent", "user_msgs", "first_ts", "last_ts",
    "ctx_limit", "compactions", "is_subagent", "root_idx", "root_id", "depth",
    "descendant_count", "cur_ctx", "peak_ctx", "just_compacted", "compaction_tokens",
    "sub_max_peak_ctx", "orphan", "parent_idx", "has_regular", "all_peak_ctx",
    "total_user_msgs", "search_text", "max_ctx_pct",
)
CONV_COLS_SQL = ", ".join(CONV_COLUMNS)
CONV_COL_IDX: dict[str, int] = {col: i for i, col in enumerate(CONV_COLUMNS)}
_CONV_PLACEHOLDERS = ",".join("?" for _ in CONV_COLUMNS)
CONV_INSERT_SQL = f"INSERT INTO conversations ({CONV_COLS_SQL}) VALUES ({_CONV_PLACEHOLDERS})"
CONV_UPSERT_SQL = f"INSERT OR REPLACE INTO conversations ({CONV_COLS_SQL}) VALUES ({_CONV_PLACEHOLDERS})"

MODEL_INSERT_SQL = "INSERT INTO models (idx, name, name_lower, total_tokens, total_requests) VALUES (?, ?, ?, ?, ?)"
TOOL_INSERT_SQL = "INSERT INTO tools (idx, name, name_lower, total_calls, total_tokens, total_dur_s) VALUES (?, ?, ?, ?, ?, ?)"
WORKSPACE_INSERT_SQL = (
    "INSERT INTO workspaces (name, name_lower, workspace_path, rec_count, conv_count, total_tokens) "
    "VALUES (?, ?, ?, ?, ?, ?)"
)
RECORD_INSERT_SQL = (
    "INSERT INTO records (seq, ts, conv_idx, root_idx, model_idx, workspace, "
    "input_tokens, cache_read_tokens, output_tokens, dur_s, kind, ttft_s) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
TOOL_CALL_INSERT_SQL = (
    "INSERT INTO tool_calls (seq, ts, conv_idx, root_idx, model_idx, workspace, "
    "tool_idx, dur_s, status, input_tokens, cache_read_tokens, output_tokens) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)

_SQLITE_SIDECAR_SUFFIXES = ("-journal", "-wal", "-shm")


def unlink_path_quietly(path: Path | None) -> None:
    """Remove a single path best-effort without raising OSError."""
    if path is None:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def cleanup_sqlite_sidecars(db_path: Path) -> None:
    """Remove stale `-journal`/`-wal`/`-shm` sidecars so a replaced SQLite DB cannot replay old logs."""
    base = str(db_path)
    for suffix in _SQLITE_SIDECAR_SUFFIXES:
        unlink_path_quietly(Path(f"{base}{suffix}"))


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
    search_text TEXT NOT NULL DEFAULT '',
    max_ctx_pct REAL NOT NULL DEFAULT -1.0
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
    kind INTEGER NOT NULL,
    ttft_s REAL NOT NULL DEFAULT 0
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
    "CREATE INDEX idx_rec_sub_ts ON records (ts, conv_idx) WHERE conv_idx != root_idx",
    "CREATE INDEX idx_conv_root ON conversations (root_idx)",
    "CREATE INDEX idx_conv_sub_orphan ON conversations (is_subagent, orphan, idx, workspace, workspace_path)",
    "CREATE INDEX idx_tc_ts_model_ws ON tool_calls (ts, model_idx, workspace)",
    "CREATE INDEX idx_tc_model_ts ON tool_calls (model_idx, ts)",
    "CREATE INDEX idx_tc_ws_ts ON tool_calls (workspace, ts)",
    "CREATE INDEX idx_tc_root_ts ON tool_calls (root_idx, ts)",
    "CREATE INDEX idx_tc_conv_ts ON tool_calls (conv_idx, ts)",
)

__all__ = [
    "CONV_COLUMNS",
    "CONV_COLS_SQL",
    "CONV_COL_IDX",
    "CONV_INSERT_SQL",
    "CONV_UPSERT_SQL",
    "DB_FILENAME",
    "DB_SCHEMA_VERSION",
    "MAX_STABLE_CONV_IDX",
    "MAX_STABLE_MODEL_IDX",
    "MIN_VALID_TS",
    "MODEL_INSERT_SQL",
    "PACKED_MAX_MODEL_IDX",
    "PACKED_MAX_ROOT_IDX",
    "RECORD_INSERT_SQL",
    "TOOL_CALL_INSERT_SQL",
    "TOOL_INSERT_SQL",
    "WORKSPACE_INSERT_SQL",
    "_INDEX_DDL",
    "_SCHEMA_DDL",
    "cleanup_sqlite_sidecars",
    "rollback_sqlite_quietly",
    "unlink_path_quietly",
]
