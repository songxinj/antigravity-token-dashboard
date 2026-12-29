"""Single-pass native SQLite `steps` and `gen_metadata` table reader."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from collector.core import constants as C
from collector.core.model_norm import normalize_model_name
from collector.core.proto import parse_fields, parse_timestamp_sec, proto_nonneg_int
from collector.core.sqlite_io import (
    connect_sqlite_ro_with_retry,
    run_sqlite_ro_with_retry,
    sqlite_ro_snapshot,
)
from collector.ingest.native_decode import NativeDbTables
from collector.ingest.native_tools import parse_tool_from_meta_fields
from collector.ingest.transcript_scan import _is_real_db_compaction

# Browser subagent (step_type=85) emits both billing records and tool steps; decode its protobuf once.
_WANTED_BROWSER_AND_TOOL_META = C.WANTED_STEP_SPECIAL_META_FIELDS | C.WANTED_STEP_TOOL_META_FIELDS
_MERGE_BROWSER_AND_TOOL_META = C.MERGE_STEP_SPECIAL_META_FIELDS | C.MERGE_STEP_TOOL_META_FIELDS


class DecodedStepBatch(NamedTuple):
    step_ts_by_idx: dict[int, int]
    done_step_ts_list: list[int | None]
    step_model_by_idx: dict[int, int]
    non_planner_models: dict[int, int]
    db_compaction_steps: set[int]
    db_compaction_billed: list[tuple[int, int | None, str, int, int, int]]
    browser_billed: list[tuple[int, int | None, str, int, int, int]]
    tool_steps: list[tuple[int, int | None, int, str, float, int]]
    default_enum: int
    user_msgs: int
    step_count: int
    max_step_idx: int
    has_running: bool


def _extract_step_ts_multi(mf: dict[int, int | bytes], valid_upper: int) -> int | None:
    return (
        parse_timestamp_sec(mf.get(C.PB_STEP_CREATED_TS), max_ts=valid_upper)
        or parse_timestamp_sec(mf.get(C.PB_STEP_ALT_TS_32), max_ts=valid_upper)
        or parse_timestamp_sec(mf.get(C.PB_STEP_ALT_TS_8), max_ts=valid_upper)
    )


def _decode_user_input_step(
    step_idx: Any, meta_blob: Any, valid_step_blob: bool, valid_upper: int,
    step_ts_by_idx: dict[int, int], non_planner_models: dict[int, int],
) -> None:
    if not valid_step_blob or not isinstance(step_idx, int):
        return
    mf = parse_fields(meta_blob, wanted=C.WANTED_STEP_META_FIELDS, merge_fields=C.MERGE_STEP_META_FIELDS)
    sec = parse_timestamp_sec(mf.get(C.PB_STEP_CREATED_TS), max_ts=valid_upper)
    if sec is not None:
        step_ts_by_idx[step_idx] = sec
    f11 = proto_nonneg_int(mf.get(C.PB_STEP_MODEL_ENUM))
    if f11 > 0:
        non_planner_models[step_idx] = f11


def _decode_generic_tool_step(
    step_idx: int, status: Any, has_err: Any, meta_blob: bytes | bytearray | memoryview,
    valid_step_blob: bool, valid_upper: int,
    tool_steps: list[tuple[int, int | None, int, str, float, int]], non_planner_models: dict[int, int],
) -> None:
    mf = parse_fields(meta_blob, wanted=C.WANTED_STEP_TOOL_META_FIELDS, merge_fields=C.MERGE_STEP_TOOL_META_FIELDS)
    parsed_tool = parse_tool_from_meta_fields(step_idx, status, has_err, mf, valid_upper)
    if parsed_tool is not None:
        tool_steps.append(parsed_tool)
    if valid_step_blob:
        f11 = proto_nonneg_int(mf.get(C.PB_STEP_MODEL_ENUM))
        if f11 > 0:
            non_planner_models[step_idx] = f11


def _decode_browser_and_tool_step(
    step_idx: int, status: Any, has_err: Any, meta_blob: bytes | bytearray | memoryview,
    valid_upper: int, step_ts_by_idx: dict[int, int],
    browser_billed: list[tuple[int, int | None, str, int, int, int]],
    tool_steps: list[tuple[int, int | None, int, str, float, int]], non_planner_models: dict[int, int],
) -> None:
    mf = parse_fields(meta_blob, wanted=_WANTED_BROWSER_AND_TOOL_META, merge_fields=_MERGE_BROWSER_AND_TOOL_META)
    parsed_tool = parse_tool_from_meta_fields(step_idx, status, has_err, mf, valid_upper)
    if parsed_tool is not None:
        tool_steps.append(parsed_tool)
    f11 = proto_nonneg_int(mf.get(C.PB_STEP_MODEL_ENUM))
    if f11 > 0:
        non_planner_models[step_idx] = f11
    ts_b = _extract_step_ts_multi(mf, valid_upper)
    if ts_b is not None:
        step_ts_by_idx[step_idx] = ts_b
    f9 = mf.get(C.PB_STEP_USAGE)
    if not isinstance(f9, bytes) or not f9:
        return
    u = parse_fields(f9, wanted=C.WANTED_GEN_USAGE_FIELDS)
    inp_b, out_b, cch_b = (
        proto_nonneg_int(u.get(C.PB_USAGE_INPUT_TOKENS)),
        proto_nonneg_int(u.get(C.PB_USAGE_OUTPUT_TOKENS)),
        proto_nonneg_int(u.get(C.PB_USAGE_CACHE_READ_TOKENS)),
    )
    if inp_b + cch_b + out_b <= 0:
        return
    enum_b = proto_nonneg_int(u.get(C.PB_USAGE_MODEL_ENUM))
    fb_b = f"Browser Subagent (enum {enum_b})" if enum_b > 0 else C.UNKNOWN_MODEL
    browser_billed.append((step_idx, ts_b, normalize_model_name("", "", enum_b, default_unknown=fb_b), inp_b, cch_b, out_b))


def _decode_planner_step(
    step_idx: Any, status: Any, meta_blob: Any, valid_step_blob: bool, valid_upper: int,
    step_ts_by_idx: dict[int, int], step_model_by_idx: dict[int, int],
    done_step_ts_list: list[int | None], default_enum: int,
) -> int:
    ts_val: int | None = None
    if valid_step_blob:
        mf = parse_fields(meta_blob, wanted=C.WANTED_STEP_META_FIELDS, merge_fields=C.MERGE_STEP_META_FIELDS)
        sec = parse_timestamp_sec(mf.get(C.PB_STEP_CREATED_TS), max_ts=valid_upper)
        if sec is not None:
            ts_val = sec
            if isinstance(step_idx, int):
                step_ts_by_idx[step_idx] = sec
        f11 = proto_nonneg_int(mf.get(C.PB_STEP_MODEL_ENUM))
        if f11 > 0:
            if isinstance(step_idx, int):
                step_model_by_idx[step_idx] = f11
            if default_enum == 0:
                default_enum = f11
    if status == C.STEP_STATUS_DONE:
        done_step_ts_list.append(ts_val)
    return default_enum


def _decode_checkpoint_step(
    step_idx: int, status_val: int, meta_blob: Any, payload_prefix: Any, valid_upper: int,
    step_ts_by_idx: dict[int, int], db_compaction_steps: set[int],
    db_compaction_billed: list[tuple[int, int | None, str, int, int, int]], non_planner_models: dict[int, int],
) -> None:
    valid_meta = isinstance(meta_blob, (bytes, bytearray, memoryview)) and 0 < len(meta_blob) <= C.MAX_STEP_META_BYTES
    mf = parse_fields(meta_blob, wanted=C.WANTED_STEP_SPECIAL_META_FIELDS, merge_fields=C.MERGE_STEP_SPECIAL_META_FIELDS) if valid_meta else {}
    f11 = proto_nonneg_int(mf.get(C.PB_STEP_MODEL_ENUM))
    if f11 > 0:
        non_planner_models[step_idx] = f11
    if status_val not in (C.STEP_STATUS_DONE, C.STEP_STATUS_SUPERSEDED, C.STEP_STATUS_CANCELLED):
        return
    ts_c = _extract_step_ts_multi(mf, valid_upper)
    if ts_c is not None:
        step_ts_by_idx[step_idx] = ts_c
    f9 = mf.get(C.PB_STEP_USAGE)
    u = parse_fields(f9, wanted=C.WANTED_GEN_USAGE_FIELDS) if isinstance(f9, bytes) and f9 else {}
    inp_c, out_c, cch_c = (
        proto_nonneg_int(u.get(C.PB_USAGE_INPUT_TOKENS)),
        proto_nonneg_int(u.get(C.PB_USAGE_OUTPUT_TOKENS)),
        proto_nonneg_int(u.get(C.PB_USAGE_CACHE_READ_TOKENS)),
    )
    tok_sum_c = inp_c + cch_c + out_c
    is_real = tok_sum_c >= C.MIN_COMPACTION_TOKENS
    if not is_real and status_val in (C.STEP_STATUS_DONE, C.STEP_STATUS_SUPERSEDED) and payload_prefix is not None:
        is_real = _is_real_db_compaction(None, payload_prefix)
    if not is_real:
        return
    db_compaction_steps.add(step_idx)
    if tok_sum_c > 0:
        enum_c = proto_nonneg_int(u.get(C.PB_USAGE_MODEL_ENUM)) or f11
        db_compaction_billed.append((step_idx, ts_c, normalize_model_name("", "", enum_c, default_unknown=C.CONTEXT_COMPACTION_MODEL), inp_c, cch_c, out_c))


def query_step_rows(cur: sqlite3.Cursor, *, after_idx: int | None = None) -> list[tuple[Any, ...]]:
    """Single-pass ordered query on `steps` via PRIMARY KEY (idx) with zero temp B-tree sort."""
    step_cols = {str(r[1]).lower() for r in cur.execute("PRAGMA table_info(steps)").fetchall() if len(r) > 1}
    has_payload, has_err = "step_payload" in step_cols, "error_details" in step_cols
    err_expr = (
        f"CASE WHEN step_type NOT IN ({C.STEP_TYPE_USER_INPUT}, {C.STEP_TYPE_PLANNER_RESPONSE}, {C.STEP_TYPE_CHECKPOINT}) "
        f"THEN (error_details IS NOT NULL AND length(error_details) > 0) ELSE 0 END"
        if has_err else "0"
    )
    meta_expr = "CASE WHEN metadata IS NOT NULL AND length(metadata) > 0 AND length(metadata) <= ? THEN metadata ELSE NULL END"
    payload_expr = f"CASE WHEN step_type = {C.STEP_TYPE_CHECKPOINT} THEN substr(step_payload, 1, ?) ELSE NULL END" if has_payload else "NULL"
    where_clause = " WHERE idx > ?" if after_idx is not None else ""
    params: list[Any] = [C.MAX_TOOL_META_BYTES]
    if has_payload:
        params.append(C.COMPACTION_PAYLOAD_SCAN_BYTES)
    if after_idx is not None:
        params.append(after_idx)
    return cur.execute(
        f"SELECT idx, step_type, status, {err_expr}, {meta_expr}, {payload_expr} FROM steps{where_clause} ORDER BY idx",
        tuple(params),
    ).fetchall()


def decode_step_rows(step_rows: list[tuple[Any, ...]], valid_upper: int) -> DecodedStepBatch:
    """Decode pre-fetched ordered `steps` rows in one pass into timestamps, compactions, browser, and tools."""
    step_ts_by_idx: dict[int, int] = {}
    done_step_ts_list: list[int | None] = []
    step_model_by_idx: dict[int, int] = {}
    non_planner_models: dict[int, int] = {}
    db_compaction_steps: set[int] = set()
    db_compaction_billed: list[tuple[int, int | None, str, int, int, int]] = []
    browser_billed: list[tuple[int, int | None, str, int, int, int]] = []
    tool_steps: list[tuple[int, int | None, int, str, float, int]] = []
    default_enum = user_msgs = 0
    max_step_idx, has_running = -1, False

    for step_idx, step_type, status, has_err, meta_blob, payload_prefix in step_rows:
        if isinstance(step_idx, int) and step_idx > max_step_idx:
            max_step_idx = step_idx
        if status not in C.TERMINAL_STEP_STATUSES:
            has_running = True
        has_blob = isinstance(meta_blob, (bytes, bytearray, memoryview)) and len(meta_blob) > 0
        valid_step_blob = has_blob and len(meta_blob) <= C.MAX_STEP_META_BYTES
        if step_type == C.STEP_TYPE_USER_INPUT:
            user_msgs += 1
            _decode_user_input_step(step_idx, meta_blob, valid_step_blob, valid_upper, step_ts_by_idx, non_planner_models)
        elif step_type == C.STEP_TYPE_PLANNER_RESPONSE:
            default_enum = _decode_planner_step(
                step_idx, status, meta_blob, valid_step_blob, valid_upper,
                step_ts_by_idx, step_model_by_idx, done_step_ts_list, default_enum,
            )
        elif step_type == C.STEP_TYPE_CHECKPOINT and isinstance(step_idx, int):
            _decode_checkpoint_step(
                step_idx, int(status or 0), meta_blob, payload_prefix, valid_upper,
                step_ts_by_idx, db_compaction_steps, db_compaction_billed, non_planner_models,
            )
        elif step_type == C.STEP_TYPE_BROWSER_SUBAGENT and isinstance(step_idx, int) and has_blob:
            _decode_browser_and_tool_step(
                step_idx, status, has_err, meta_blob, valid_upper, step_ts_by_idx, browser_billed, tool_steps, non_planner_models
            )
        elif isinstance(step_idx, int) and has_blob:
            _decode_generic_tool_step(step_idx, status, has_err, meta_blob, valid_step_blob, valid_upper, tool_steps, non_planner_models)

    return DecodedStepBatch(
        step_ts_by_idx, done_step_ts_list, step_model_by_idx, non_planner_models,
        db_compaction_steps, db_compaction_billed, browser_billed, tool_steps,
        default_enum, user_msgs, len(step_rows), max_step_idx, has_running,
    )


def _record_table_meta_stats(
    cur: sqlite3.Cursor, step_rows: list[tuple[Any, ...]], batch: DecodedStepBatch,
    gen_raw: list[tuple[Any, Any]], out: dict[str, Any],
) -> None:
    out["step_count"], out["max_step_idx"], out["has_running"] = batch.step_count, batch.max_step_idx, batch.has_running
    out["step_sig"] = [
        batch.step_count,
        sum(int(r[2] or 0) for r in step_rows),
        sum(int(r[1] or 0) for r in step_rows),
        sum(len(r[4]) for r in step_rows if isinstance(r[4], (bytes, bytearray, memoryview))),
    ]
    out["gen_idxs"] = [int(idx) for idx, _ in gen_raw if isinstance(idx, int)]
    out["gen_total_count"] = int(cur.execute("SELECT COUNT(*) FROM gen_metadata").fetchone()[0])
    out["gen_len_sum"] = int(cur.execute("SELECT COALESCE(SUM(length(data)), 0) FROM gen_metadata").fetchone()[0])
    out["first_gen_blob"] = gen_raw[0][1] if gen_raw else None
    out["last_gen_blob"] = gen_raw[-1][1] if gen_raw else None


def _apply_non_planner_model_fallback(
    batch: DecodedStepBatch, gen_rows: list[tuple[bytes]]
) -> tuple[dict[int, int], int]:
    step_model_by_idx, default_enum = batch.step_model_by_idx, batch.default_enum
    if gen_rows or step_model_by_idx or not batch.non_planner_models:
        return step_model_by_idx, default_enum
    for s_idx in sorted(batch.non_planner_models.keys()):
        enum_val = batch.non_planner_models[s_idx]
        step_model_by_idx[s_idx] = enum_val
        if default_enum == 0:
            default_enum = enum_val
    return step_model_by_idx, default_enum


def _query_native_tables_once(
    conn: sqlite3.Connection, valid_upper: int, *, meta_stats_out: dict[str, Any] | None = None
) -> NativeDbTables:
    with sqlite_ro_snapshot(conn) as cur:
        step_rows = query_step_rows(cur)
        batch = decode_step_rows(step_rows, valid_upper)
        gen_raw = cur.execute(
            "SELECT idx, data FROM gen_metadata WHERE data IS NOT NULL AND length(data) <= ? ORDER BY idx",
            (C.MAX_PROTO_BLOB_BYTES,),
        ).fetchall()
        gen_rows = [(blob,) for _idx, blob in gen_raw]
        step_model_by_idx, default_enum = _apply_non_planner_model_fallback(batch, gen_rows)
        if meta_stats_out is not None:
            _record_table_meta_stats(cur, step_rows, batch, gen_raw, meta_stats_out)
    return NativeDbTables(
        batch.step_ts_by_idx, batch.done_step_ts_list, step_model_by_idx, batch.db_compaction_steps,
        batch.db_compaction_billed, batch.browser_billed, default_enum, batch.user_msgs, gen_rows, batch.tool_steps,
    )


def _read_native_db_tables(
    db_path: Path, *, valid_upper: int,
    open_fn: Callable[..., sqlite3.Connection] = connect_sqlite_ro_with_retry,
    sleep_fn: Callable[[float], None] = time.sleep, meta_stats_out: dict[str, Any] | None = None,
) -> tuple[bool, NativeDbTables | None, Exception | None]:
    """Read `steps` (single pass) and `gen_metadata` with single-layer RO retry."""
    return run_sqlite_ro_with_retry(
        db_path, lambda conn: _query_native_tables_once(conn, valid_upper, meta_stats_out=meta_stats_out),
        open_fn=open_fn, sleep_fn=sleep_fn,
    )
