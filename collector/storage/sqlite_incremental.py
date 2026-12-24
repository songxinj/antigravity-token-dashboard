"""Incremental schema-v3 `dashboard.sqlite` UPSERT engine with stable IDs and conditional ANALYZE."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from collector.core.constants import DB_SCHEMA_VERSION
from collector.core.records import ExtractedConversation
from collector.core.sqlite_io import (
    close_sqlite_quietly,
    connect_dashboard_ro_with_retry,
)
from collector.storage.context_stats import _MAX_SQLITE_INT64
from collector.storage.conv_summary import ConvSummary, _filter_and_sort_records, _filter_and_sort_tools
from collector.storage.sqlite_inc_plan import (
    aggregate_global_tables,
    assign_stable_ids,
    plan_conv_mutations,
)
from collector.storage.tree import _resolve_root_workspaces

_MAX_STABLE_CONV_IDX = 10_000_000
_MAX_STABLE_MODEL_IDX = 4000
_CONV_COLS = (
    "idx, id, id_lower, title, title_lower, workspace, workspace_lower, "
    "workspace_path, parent, agent, user_msgs, first_ts, last_ts, "
    "ctx_limit, compactions, is_subagent, root_idx, root_id, depth, "
    "descendant_count, cur_ctx, peak_ctx, just_compacted, compaction_tokens, "
    "sub_max_peak_ctx, orphan, parent_idx, has_regular, all_peak_ctx, "
    "total_user_msgs, search_text, max_ctx_pct"
)
_UPSERT_CONV_SQL = f"INSERT OR REPLACE INTO conversations ({_CONV_COLS}) VALUES ({','.join('?' for _ in range(32))})"


def can_incremental_update(db_path: Path, *, use_cache: bool, delta_count: int, total_convs: int) -> bool:
    """Return True iff `db_path` is a healthy v3 DB eligible for fast incremental UPSERT."""
    if not use_cache or total_convs <= 0 or not db_path.is_file():
        return False
    if delta_count > max(100, total_convs // 4):
        return False
    conn: sqlite3.Connection | None = None
    try:
        conn = connect_dashboard_ro_with_retry(db_path)
        meta = {str(k): str(v) for k, v in conn.execute("SELECT key, value FROM meta").fetchall()}
        if meta.get("schema_version") != str(DB_SCHEMA_VERSION):
            return False
        max_c = int(conn.execute("SELECT COALESCE(MAX(idx), -1) FROM conversations").fetchone()[0])
        max_m = int(conn.execute("SELECT COALESCE(MAX(idx), -1) FROM models").fetchone()[0])
        if max_c >= _MAX_STABLE_CONV_IDX or max_m >= _MAX_STABLE_MODEL_IDX:
            return False
        page_cnt = int(conn.execute("PRAGMA page_count").fetchone()[0] or 0)
        free_cnt = int(conn.execute("PRAGMA freelist_count").fetchone()[0] or 0)
        # Compact via full rebuild once deleted/replaced pages reach 20% of DB size.
        return not (page_cnt > 16 and free_cnt * 5 >= page_cnt)
    except (sqlite3.Error, OSError, ValueError):
        return False
    finally:
        close_sqlite_quietly(conn)


def _open_inc_connection(target_db: Path) -> sqlite3.Connection | None:
    if not target_db.is_file():
        return None
    conn = sqlite3.connect(str(target_db), isolation_level=None, timeout=5.0)
    try:
        for p in ("busy_timeout = 5000", "synchronous = NORMAL", "cache_size = -32768", "temp_store = MEMORY"):
            conn.execute(f"PRAGMA {p}")
        return conn
    except BaseException:
        close_sqlite_quietly(conn)
        raise


def _write_delta_tables(
    conn: sqlite3.Connection,
    dirty_items: list[tuple[str, int, int, str, ExtractedConversation]],
    dirty_old_idxs: list[int],
    deleted_idxs: list[int],
    ws_root_updates: list[tuple[int, str, int]],
    conv_upserts: list[tuple[Any, ...]],
    model_map: dict[str, int],
    tool_map: dict[str, int],
    valid_upper: int,
) -> int:
    next_rec_seq = int(conn.execute("SELECT COALESCE(MAX(seq), -1) FROM records").fetchone()[0]) + 1
    next_tc_seq = int(conn.execute("SELECT COALESCE(MAX(seq), -1) FROM tool_calls").fetchone()[0]) + 1
    new_recs: list[tuple[Any, ...]] = []
    new_tcs: list[tuple[Any, ...]] = []
    for _, db_idx, db_root_idx, ws, ext in dirty_items:
        for ts, model, inp, cch, out_tok, dur, kind in _filter_and_sort_records(ext.raw_records, valid_upper):
            new_recs.append((next_rec_seq, ts, db_idx, db_root_idx, model_map[model], ws, inp, cch, out_tok, dur, kind))
            next_rec_seq += 1
        sorted_tcs, _, _ = _filter_and_sort_tools(ext.raw_tools, valid_upper, {})
        for ts, model, tool, dur, st, inp, cch, out_tok in sorted_tcs:
            new_tcs.append((next_tc_seq, ts, db_idx, db_root_idx, model_map[model], ws, tool_map[tool], dur, st, inp, cch, out_tok))
            next_tc_seq += 1

    del_ids = [(x,) for x in (*deleted_idxs, *dirty_old_idxs)]
    if del_ids:
        conn.executemany("DELETE FROM records WHERE conv_idx = ?", del_ids)
        conn.executemany("DELETE FROM tool_calls WHERE conv_idx = ?", del_ids)
    if deleted_idxs:
        conn.executemany("DELETE FROM conversations WHERE idx = ?", [(x,) for x in deleted_idxs])
    if new_recs:
        conn.executemany(
            "INSERT INTO records (seq, ts, conv_idx, root_idx, model_idx, workspace, "
            "input_tokens, cache_read_tokens, output_tokens, dur_s, kind) VALUES (?,?,?,?,?,?,?,?,?,?,?)", new_recs,
        )
    if new_tcs:
        conn.executemany(
            "INSERT INTO tool_calls (seq, ts, conv_idx, root_idx, model_idx, workspace, "
            "tool_idx, dur_s, status, input_tokens, cache_read_tokens, output_tokens) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", new_tcs,
        )
    if ws_root_updates:
        conn.executemany("UPDATE records SET root_idx = ?, workspace = ? WHERE conv_idx = ?", ws_root_updates)
        conn.executemany("UPDATE tool_calls SET root_idx = ?, workspace = ? WHERE conv_idx = ?", ws_root_updates)
    if conv_upserts:
        conn.executemany(_UPSERT_CONV_SQL, conv_upserts)
    return len(new_recs) + len(new_tcs) + len(deleted_idxs) * 16


def _write_summary_tables(
    conn: sqlite3.Connection,
    model_agg: dict[str, list[int]],
    tool_agg: dict[str, list[Any]],
    model_map: dict[str, int],
    tool_map: dict[str, int],
    ws_rows: list[tuple[str, str, str, int, int, int]],
    counts: tuple[int, int, int, int, int | None, int | None],
    total_convs: int,
    delta_rows: int,
    existing_meta: dict[str, str],
    meta_info: dict[str, Any],
) -> bool:
    main_c, sub_c, tot_r, tot_tc, min_ts, max_ts = counts
    conn.execute("DELETE FROM models")
    conn.executemany(
        "INSERT INTO models (idx, name, name_lower, total_tokens, total_requests) VALUES (?,?,?,?,?)",
        [(model_map[n], n, n.lower(), min(v[0], _MAX_SQLITE_INT64), v[1]) for n, v in model_agg.items()],
    )
    conn.execute("DELETE FROM tools")
    conn.executemany(
        "INSERT INTO tools (idx, name, name_lower, total_calls, total_tokens, total_dur_s) VALUES (?,?,?,?,?,?)",
        [(tool_map[n], n, n.lower(), v[0], min(v[1], _MAX_SQLITE_INT64), round(v[2], 2)) for n, v in tool_agg.items()],
    )
    conn.execute("DELETE FROM workspaces")
    conn.executemany(
        "INSERT INTO workspaces (name, name_lower, workspace_path, rec_count, conv_count, total_tokens) VALUES (?,?,?,?,?,?)",
        ws_rows,
    )
    total_rows = tot_r + tot_tc
    pending = int(existing_meta.get("pending_analyze_delta") or 0) + delta_rows
    prev_an = int(existing_meta.get("analyze_row_count") or 0)
    need_analyze = prev_an == 0 or pending >= max(1000, total_rows // 10)
    meta_rows = [
        ("schema_version", str(DB_SCHEMA_VERSION)), ("data_version", str(meta_info["data_version"])),
        ("content_version", str(meta_info["content_version"])), ("generated_at", str(meta_info["generated_at"])),
        ("root", str(meta_info["root"])), ("min_ts", str(min_ts) if min_ts is not None else ""),
        ("max_ts", str(max_ts) if max_ts is not None else ""), ("total_convs", str(total_convs)),
        ("main_convs", str(main_c)), ("subagent_convs", str(sub_c)),
        ("total_records", str(tot_r)), ("total_tool_calls", str(tot_tc)),
        ("last_sync_ms", str(meta_info["last_sync_ms"])),
        ("analyze_row_count", str(total_rows if need_analyze else prev_an)),
        ("pending_analyze_delta", "0" if need_analyze else str(pending)),
    ]
    conn.execute("DELETE FROM meta")
    conn.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", meta_rows)
    return need_analyze


def _run_tx_body(
    conn: sqlite3.Connection,
    conv_dicts: list[dict[str, Any]],
    tree: dict[str, Any],
    summaries_by_id: dict[str, ConvSummary],
    dirty_extracted: dict[str, ExtractedConversation],
    valid_upper: int,
    meta_info: dict[str, Any],
) -> bool:
    conn.execute("BEGIN IMMEDIATE")
    ex_meta = {str(k): str(v) for k, v in conn.execute("SELECT key, value FROM meta").fetchall()}
    ex_convs = {str(r[1]): r for r in conn.execute(f"SELECT {_CONV_COLS} FROM conversations").fetchall()}
    ex_models = {str(r[0]): int(r[1]) for r in conn.execute("SELECT name, idx FROM models").fetchall()}
    ex_tools = {str(r[0]): int(r[1]) for r in conn.execute("SELECT name, idx FROM tools").fetchall()}
    conv_ws, conv_ws_path = _resolve_root_workspaces(conv_dicts, tree["root"])
    model_agg, tool_agg, ws_rows, counts = aggregate_global_tables(conv_dicts, summaries_by_id, tree["root"], conv_ws, conv_ws_path)
    dirty_m = {m for c in dirty_extracted if c in summaries_by_id for m in (*summaries_by_id[c].model_totals, *summaries_by_id[c].extra_tool_models)}
    dirty_t = {t for c in dirty_extracted if c in summaries_by_id for t in summaries_by_id[c].tool_totals}
    model_map = assign_stable_ids(list(model_agg), ex_models, dirty_m)
    tool_map = assign_stable_ids(list(tool_agg), ex_tools, dirty_t)
    max_m_idx = max((model_map[n] for n in model_agg), default=-1) if model_map is not None else _MAX_STABLE_MODEL_IDX
    plan = None if (model_map is None or tool_map is None or max_m_idx >= _MAX_STABLE_MODEL_IDX) else plan_conv_mutations(
        conv_dicts, ex_convs, tree, conv_ws, conv_ws_path, summaries_by_id, dirty_extracted, max_conv_idx=_MAX_STABLE_CONV_IDX,
    )
    if plan is None or model_map is None or tool_map is None:
        conn.execute("ROLLBACK")
        return False
    dirty_items, dirty_old, ws_upd, conv_ups, del_idxs = plan
    delta_rows = _write_delta_tables(conn, dirty_items, dirty_old, del_idxs, ws_upd, conv_ups, model_map, tool_map, valid_upper)
    need_analyze = _write_summary_tables(conn, model_agg, tool_agg, model_map, tool_map, ws_rows, counts, len(conv_dicts), delta_rows, ex_meta, meta_info)
    # Run ANALYZE inside the active transaction so sqlite_stat1 stays atomic with meta counters.
    if need_analyze:
        conn.execute("ANALYZE")
    conn.execute("COMMIT")
    return True


def _rollback_quietly(conn: sqlite3.Connection | None) -> None:
    if conn is None:
        return
    try:
        conn.execute("ROLLBACK")
    except sqlite3.Error:
        pass


def apply_sqlite_incremental(
    target_db: Path,
    *,
    conv_dicts: list[dict[str, Any]],
    tree: dict[str, Any],
    summaries_by_id: dict[str, ConvSummary],
    dirty_extracted: dict[str, ExtractedConversation],
    valid_upper: int,
    meta_info: dict[str, Any],
) -> bool:
    """Apply delta UPSERT directly in-place (`journal_mode=DELETE`)."""
    conn: sqlite3.Connection | None = None
    try:
        conn = _open_inc_connection(target_db)
        if conn is None:
            return False
        ok = _run_tx_body(conn, conv_dicts, tree, summaries_by_id, dirty_extracted, valid_upper, meta_info)
        conn.close()
        conn = None
        return ok
    except BaseException:
        _rollback_quietly(conn)
        raise
    finally:
        close_sqlite_quietly(conn)
