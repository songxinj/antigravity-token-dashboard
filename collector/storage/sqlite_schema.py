"""SQLite3 schema v3 DDL and covering B-tree index definitions for `dashboard.sqlite`."""

from __future__ import annotations

from collector.core.constants import DB_FILENAME, DB_SCHEMA_VERSION, MIN_VALID_EPOCH_SEC

MIN_VALID_TS = MIN_VALID_EPOCH_SEC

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
    "CREATE INDEX idx_conv_sub_orphan ON conversations (is_subagent, orphan, idx, workspace, workspace_path)",
    "CREATE INDEX idx_tc_ts_model_ws ON tool_calls (ts, model_idx, workspace)",
    "CREATE INDEX idx_tc_model_ts ON tool_calls (model_idx, ts)",
    "CREATE INDEX idx_tc_ws_ts ON tool_calls (workspace, ts)",
    "CREATE INDEX idx_tc_root_ts ON tool_calls (root_idx, ts)",
    "CREATE INDEX idx_tc_conv_ts ON tool_calls (conv_idx, ts)",
    "CREATE INDEX idx_tc_tool_ts ON tool_calls (tool_idx, ts)",
)

__all__ = [
    "DB_FILENAME",
    "DB_SCHEMA_VERSION",
    "MIN_VALID_TS",
    "_INDEX_DDL",
    "_SCHEMA_DDL",
]
