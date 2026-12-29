"""Row-level incremental SQLite extraction for large active native conversation DBs."""

from __future__ import annotations

import functools
import hashlib
import inspect
import os
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from collector.core.constants import (
    KIND_BROWSER_SUBAGENT, KIND_COMPACTION, KIND_REGULAR, MAX_PROTO_BLOB_BYTES, MAX_TOOL_META_BYTES,
)
from collector.core.records import ExtractedConversation, NativeDbExtraction, RawRecord, RawToolCall, is_valid_record_ts
from collector.core.sqlite_io import (
    connect_sqlite_ro_with_retry,
    run_sqlite_ro_with_retry,
    sqlite_ro_snapshot,
)
from collector.ingest.compactions import _merge_db_and_transcript_compactions
from collector.ingest.native_decode import (
    NativeDbTables, _decode_single_gen_blob, _pick_nearest_step_ts_by_idx, _update_model_ctx_limit,
)
from collector.ingest.native_steps import DecodedStepBatch, decode_step_rows, query_step_rows
from collector.ingest.native_tools import _build_native_tool_calls

MIN_INCREMENTAL_DB_BYTES = 4 * 1024 * 1024
MIN_INCREMENTAL_STEPS = 200
_TAIL_STEP_TS_KEEP = 8


def _blob_hash(blob: Any) -> str:
    if not isinstance(blob, (bytes, bytearray, memoryview)):
        return ""
    return hashlib.blake2b(bytes(blob), digest_size=8).hexdigest()


def _inspect_accepts_kwarg(fn: Callable[..., Any], kwarg: str) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    return any(
        param.kind == inspect.Parameter.VAR_KEYWORD or param.name == kwarg
        for param in sig.parameters.values()
    )


@functools.lru_cache(maxsize=64)
def _fn_accepts_kwarg_cached(fn: Callable[..., Any], kwarg: str) -> bool:
    return _inspect_accepts_kwarg(fn, kwarg)


def _fn_accepts_kwarg(fn: Callable[..., Any], kwarg: str) -> bool:
    try:
        return _fn_accepts_kwarg_cached(fn, kwarg)
    except TypeError:
        return _inspect_accepts_kwarg(fn, kwarg)


def build_db_inc_checkpoint(
    db_path: Path, meta_stats: dict[str, Any], *, used_meta_ts: bool, all_gen_direct_ts: bool,
    has_any_reported: bool, latest_ctx_limit: int, model_ctx_limits: dict[str, int],
    tables: NativeDbTables, db_comp_by_step: dict[int, RawRecord],
    raw_records: list[RawRecord], raw_tools: list[RawToolCall], tr_inc: dict[str, Any] | None,
    max_gen_ref_step: int = -1,
) -> dict[str, Any] | None:
    """Build compact incremental checkpoint; unqualified small DBs still keep `tr_inc` if present."""
    state: dict[str, Any] = {"v": 1}
    if tr_inc is not None:
        state["tr_inc"] = tr_inc
    try:
        db_size = int(os.stat(db_path).st_size)
    except OSError:
        db_size = 0

    gen_idxs: list[int] = meta_stats.get("gen_idxs") or []
    max_step_idx = int(meta_stats.get("max_step_idx", -1))
    qualifies = (
        db_size >= MIN_INCREMENTAL_DB_BYTES and int(meta_stats.get("step_count") or 0) >= MIN_INCREMENTAL_STEPS
        and not used_meta_ts and not bool(meta_stats.get("has_running"))
        and all_gen_direct_ts and bool(gen_idxs) and any(r.kind == KIND_REGULAR for r in raw_records)
        and max_gen_ref_step <= max_step_idx
    )
    if not qualifies:
        return state if len(state) > 1 else None

    state["db_inc"] = {
        "db_path": os.path.normcase(str(db_path)),
        "last_step_idx": int(meta_stats["max_step_idx"]),
        "last_gen_idx": gen_idxs[-1],
        "first_gen_idx": gen_idxs[0],
        "step_sig": list(meta_stats["step_sig"]),
        "gen_sig": [
            int(meta_stats["gen_total_count"]), int(meta_stats["gen_len_sum"]),
            _blob_hash(meta_stats.get("first_gen_blob")), _blob_hash(meta_stats.get("last_gen_blob")),
        ],
        "user_msgs": tables.user_msgs,
        "default_enum": tables.default_model_enum,
        "latest_ctx_limit": latest_ctx_limit,
        "has_any_reported": has_any_reported,
        "model_ctx_limits": dict(model_ctx_limits),
        "db_compaction_steps": sorted(tables.db_compaction_steps),
        "db_comp_by_step": [[i, r.ts, r.model, r.inp, r.cache_read, r.out] for i, r in sorted(db_comp_by_step.items())],
        "tail_step_ts": [[k, v] for k, v in sorted(tables.step_ts_by_idx.items())[-_TAIL_STEP_TS_KEEP:]],
        "base_records_count": len(raw_records),
        "base_tools_count": len(raw_tools),
    }
    return state


def _check_prefix_sigs(cur: sqlite3.Cursor, db_inc: dict[str, Any]) -> tuple[list[int], Any] | None:
    """Verify prefix steps/gen invariants in SQL; return None on any rewind or in-place UPDATE."""
    last_step_idx, last_gen_idx, first_gen_idx = int(db_inc["last_step_idx"]), int(db_inc["last_gen_idx"]), int(db_inc["first_gen_idx"])
    max_step = int(cur.execute("SELECT COALESCE(MAX(idx), -1) FROM steps").fetchone()[0])
    max_gen = int(cur.execute("SELECT COALESCE(MAX(idx), -1) FROM gen_metadata").fetchone()[0])
    # Guard against in-place UPDATE (no new rows appended); force full re-read.
    if max_step <= last_step_idx and max_gen <= last_gen_idx:
        return None

    p_step = cur.execute(
        "SELECT COUNT(*), COALESCE(SUM(status),0), COALESCE(SUM(step_type),0), "
        "COALESCE(SUM(CASE WHEN metadata IS NOT NULL AND length(metadata) <= ? THEN length(metadata) ELSE 0 END), 0) "
        "FROM steps WHERE idx <= ?",
        (MAX_TOOL_META_BYTES, last_step_idx),
    ).fetchone()
    prefix_step = [int(x) for x in p_step]
    if prefix_step != db_inc["step_sig"]:
        return None

    p_gen = cur.execute("SELECT COUNT(*), COALESCE(SUM(length(data)), 0) FROM gen_metadata WHERE idx <= ?", (last_gen_idx,)).fetchone()
    first_row = cur.execute("SELECT data FROM gen_metadata WHERE idx = ?", (first_gen_idx,)).fetchone()
    last_row = cur.execute("SELECT data FROM gen_metadata WHERE idx = ?", (last_gen_idx,)).fetchone()
    cur_gen_sig = [int(p_gen[0]), int(p_gen[1]), _blob_hash(first_row[0] if first_row else None), _blob_hash(last_row[0] if last_row else None)]
    if cur_gen_sig != db_inc["gen_sig"]:
        return None
    return prefix_step, (last_row[0] if last_row else None)


def _verify_and_fetch_delta(conn: sqlite3.Connection, db_inc: dict[str, Any], valid_upper: int) -> dict[str, Any] | None:
    with sqlite_ro_snapshot(conn) as cur:
        checked = _check_prefix_sigs(cur, db_inc)
        if checked is None:
            return None
        prefix_step, prev_last_blob = checked
        last_step_idx, last_gen_idx = int(db_inc["last_step_idx"]), int(db_inc["last_gen_idx"])

        delta_step_rows = query_step_rows(cur, after_idx=last_step_idx)
        delta_batch = decode_step_rows(delta_step_rows, valid_upper)
        if delta_batch.has_running:
            return None
        delta_gen = cur.execute(
            "SELECT idx, data FROM gen_metadata WHERE idx > ? AND data IS NOT NULL AND length(data) <= ? ORDER BY idx",
            (last_gen_idx, MAX_PROTO_BLOB_BYTES),
        ).fetchall()
        gen_cnt = int(cur.execute("SELECT COUNT(*) FROM gen_metadata").fetchone()[0])
        gen_len = int(cur.execute("SELECT COALESCE(SUM(length(data)), 0) FROM gen_metadata").fetchone()[0])
    return {
        "batch": delta_batch,
        "gen": [(int(i), b) for i, b in delta_gen if isinstance(i, int)],
        "last_step": max(last_step_idx, delta_batch.max_step_idx),
        "last_gen": max(last_gen_idx, int(delta_gen[-1][0]) if delta_gen else last_gen_idx),
        "step_sig": [
            prefix_step[0] + delta_batch.step_count,
            prefix_step[1] + sum(int(r[2] or 0) for r in delta_step_rows),
            prefix_step[2] + sum(int(r[1] or 0) for r in delta_step_rows),
            prefix_step[3] + sum(len(r[4]) for r in delta_step_rows if isinstance(r[4], (bytes, bytearray, memoryview))),
        ],
        "gen_cnt": gen_cnt,
        "gen_len": gen_len,
        "last_blob": delta_gen[-1][1] if delta_gen else prev_last_blob,
    }


def _decode_delta_gen_records(
    delta_gen: list[tuple[int, bytes]],
    delta_tables: NativeDbTables,
    sorted_idxs: list[int],
    sorted_ts: list[tuple[int, int]],
    db_inc: dict[str, Any],
    cur_max_step: int,
    valid_upper: int,
) -> tuple[list[tuple[int, int, RawRecord]], list[tuple[list[int], str, int, int, int]], int, dict[str, int]] | None:
    last_step_idx = int(db_inc["last_step_idx"])
    limit_by_model = dict(db_inc["model_ctx_limits"])
    latest_ctx, has_any_rep = int(db_inc["latest_ctx_limit"]), bool(db_inc["has_any_reported"])
    ordered_new: list[tuple[int, int, RawRecord]] = []
    gen_turns: list[tuple[list[int], str, int, int, int]] = []
    for ord_i, (_gidx, blob) in enumerate(delta_gen):
        row = _decode_single_gen_blob(ord_i, blob, delta_tables, sorted_idxs, sorted_ts, valid_upper)
        if row is None:
            continue
        out_of_range = any(si <= last_step_idx or si > cur_max_step for si in row.step_indices)
        if row.direct_ts is None or (not has_any_rep and row.row_ctx_limit > 0) or out_of_range:
            return None
        latest_ctx = _update_model_ctx_limit(row, limit_by_model, latest_ctx, has_any_rep)
        step_key = min(row.step_indices) if row.step_indices else (last_step_idx + 1 + ord_i)
        ordered_new.append((step_key, len(ordered_new), RawRecord(row.direct_ts, row.model, row.inp_t, row.cch_t, row.out_t, row.dur_s, KIND_REGULAR, row.ttft_s)))
        if row.step_indices:
            gen_turns.append((row.step_indices, row.model, row.inp_t, row.cch_t, row.out_t))
    return ordered_new, gen_turns, latest_ctx, limit_by_model


def _decode_delta_payload(
    delta_batch: DecodedStepBatch, delta_gen: list[tuple[int, bytes]], db_inc: dict[str, Any], valid_upper: int
) -> tuple[list[RawRecord], list[RawToolCall], int, dict[str, int]] | None:
    """Decode newly appended gen/browser/tool rows; return None if any cross-prefix dependency occurs."""
    if delta_batch.db_compaction_billed:
        return None  # Re-run full dedup cleanly whenever a new DB compaction appears.
    last_step_idx = int(db_inc["last_step_idx"])
    merged_ts_map: dict[int, int] = {int(k): int(v) for k, v in db_inc["tail_step_ts"]}
    merged_ts_map.update(delta_batch.step_ts_by_idx)
    sorted_ts = sorted((k, v) for k, v in merged_ts_map.items() if is_valid_record_ts(v, max_ts=valid_upper))
    sorted_idxs = [k for k, _ in sorted_ts]
    delta_tables = NativeDbTables(
        merged_ts_map, [], delta_batch.step_model_by_idx, delta_batch.db_compaction_steps,
        [], delta_batch.browser_billed, int(db_inc["default_enum"]) or delta_batch.default_enum,
        delta_batch.user_msgs, [(b,) for _, b in delta_gen], delta_batch.tool_steps,
    )
    gen_res = _decode_delta_gen_records(
        delta_gen, delta_tables, sorted_idxs, sorted_ts, db_inc, max(last_step_idx, delta_batch.max_step_idx), valid_upper
    )
    if gen_res is None:
        return None
    ordered_new, gen_turns, latest_ctx, limit_by_model = gen_res

    def _fb_ts(_ord: int, *, step_idx: int | None = None, total_ords: int | None = None) -> int | None:
        del total_ords
        return _pick_nearest_step_ts_by_idx(step_idx, sorted_idxs, sorted_ts) if step_idx is not None else None

    for s_idx, ts_b, model_b, inp_b, cch_b, out_b in delta_batch.browser_billed:
        rts = ts_b if ts_b is not None else _fb_ts(0, step_idx=s_idx)
        if rts is None:
            return None
        ordered_new.append((s_idx, len(ordered_new), RawRecord(rts, model_b, inp_b, cch_b, out_b, 0, KIND_BROWSER_SUBAGENT)))

    ordered_new.sort(key=lambda item: (item[2].ts, item[0], item[1]))
    new_tools = _build_native_tool_calls(
        delta_tables, gen_turns, fallback_resolver=_fb_ts, valid_upper=valid_upper, strict_ts=True
    )
    if new_tools is None:
        return None
    return [item[2] for item in ordered_new], new_tools, latest_ctx, limit_by_model


def _build_next_inc_extraction(
    prev_extracted: ExtractedConversation, db_inc: dict[str, Any], fetched: dict[str, Any],
    new_recs: list[RawRecord], new_tools: list[RawToolCall], latest_ctx: int, limit_by_model: dict[str, int],
    all_db_comp_steps: set[int], compactions: int, first_user: str | None, clean_len: int,
    tr_ok: bool, new_tr_inc: dict[str, Any] | None,
) -> NativeDbExtraction:
    delta_batch: DecodedStepBatch = fetched["batch"]
    # Preserve causal order within identical timestamps: prefix batch (0) strictly precedes appended delta (1).
    rec_items = [
        (r.ts, 0, i, r) for i, r in enumerate(prev_extracted.raw_records)
    ] + [
        (r.ts, 1, i, r) for i, r in enumerate(new_recs)
    ]
    rec_items.sort(key=lambda item: (item[0], item[1], item[2]))
    merged_records = [item[3] for item in rec_items]
    tool_items = [
        (tc.ts, 0, i, tc) for i, tc in enumerate(prev_extracted.raw_tools)
    ] + [
        (tc.ts, 1, i, tc) for i, tc in enumerate(new_tools)
    ]
    tool_items.sort(key=lambda item: (item[0], item[1], item[2]))
    merged_tools = [item[3] for item in tool_items]
    merged_ts_tail = sorted(({int(k): int(v) for k, v in db_inc["tail_step_ts"]} | delta_batch.step_ts_by_idx).items())[-_TAIL_STEP_TS_KEEP:]
    next_db_inc = dict(db_inc)
    next_db_inc.update({
        "last_step_idx": fetched["last_step"], "last_gen_idx": fetched["last_gen"],
        "step_sig": fetched["step_sig"],
        "gen_sig": [fetched["gen_cnt"], fetched["gen_len"], db_inc["gen_sig"][2], _blob_hash(fetched["last_blob"])],
        "user_msgs": int(db_inc["user_msgs"]) + delta_batch.user_msgs,
        "default_enum": int(db_inc["default_enum"]) or delta_batch.default_enum,
        "latest_ctx_limit": latest_ctx, "model_ctx_limits": limit_by_model,
        "db_compaction_steps": sorted(all_db_comp_steps), "tail_step_ts": [[k, v] for k, v in merged_ts_tail],
        "base_records_count": len(merged_records), "base_tools_count": len(merged_tools),
    })
    next_inc: dict[str, Any] = {"v": 1, "db_inc": next_db_inc}
    if new_tr_inc is not None and tr_ok:
        next_inc["tr_inc"] = new_tr_inc
    return NativeDbExtraction(
        True, merged_records, next_db_inc["user_msgs"],
        first_user if first_user is not None else prev_extracted.first_user_content,
        {}, next_db_inc["default_enum"], False, latest_ctx, compactions, merged_tools,
        transcript_ok=tr_ok, model_ctx_limits=limit_by_model, first_user_clean_len=clean_len, inc_state=next_inc,
    )


def _extract_compatible_db_inc(
    db_path: Path, prev_extracted: ExtractedConversation | None, prev_inc_state: dict[str, Any] | None
) -> dict[str, Any] | None:
    if prev_extracted is None or prev_extracted.source_kind != "native_db":
        return None
    if not isinstance(prev_inc_state, dict) or prev_inc_state.get("v") != 1:
        return None
    db_inc = prev_inc_state.get("db_inc")
    if not isinstance(db_inc, dict) or db_inc.get("db_path") != os.path.normcase(str(db_path)):
        return None
    if len(prev_extracted.raw_records) != db_inc.get("base_records_count") or len(prev_extracted.raw_tools) != db_inc.get("base_tools_count"):
        return None
    return db_inc


def try_collect_native_db_incremental(
    db_path: Path, transcript_path: Path | None, *, prev_extracted: ExtractedConversation | None,
    prev_inc_state: dict[str, Any] | None, need_first_user: bool, valid_upper: int,
    open_fn: Callable[..., sqlite3.Connection] = connect_sqlite_ro_with_retry, scan_ckpt_fn: Callable[..., Any],
) -> NativeDbExtraction | None:
    """Attempt strictly-guarded row-level incremental DB extraction; return None on any invariant break."""
    db_inc = _extract_compatible_db_inc(db_path, prev_extracted, prev_inc_state)
    if db_inc is None or prev_extracted is None or prev_inc_state is None:
        return None
    ok, fetched, _exc = run_sqlite_ro_with_retry(
        db_path, lambda conn: _verify_and_fetch_delta(conn, db_inc, valid_upper), open_fn=open_fn
    )
    if not ok or fetched is None:
        return None
    decoded = _decode_delta_payload(fetched["batch"], fetched["gen"], db_inc, valid_upper)
    if decoded is None:
        return None
    new_recs, new_tools, latest_ctx, limit_by_model = decoded

    clean_len_box: list[int] = []
    tr_inc_box: list[dict[str, Any] | None] = []
    if not _fn_accepts_kwarg(scan_ckpt_fn, "prev_tr_inc"):
        return None
    ckpt_with_step, first_user, tr_comp_by_step, tr_comp_no_step, tr_ok = scan_ckpt_fn(
        transcript_path, need_first_user=need_first_user, max_valid_ts=valid_upper, clean_len_out=clean_len_box,
        prev_tr_inc=prev_inc_state.get("tr_inc"), prev_first_user=prev_extracted.first_user_content,
        prev_clean_len=prev_extracted.first_user_clean_len, tr_inc_out=tr_inc_box,
    )

    prev_db_comp = {int(x[0]): RawRecord(int(x[1]), str(x[2]), int(x[3]), int(x[4]), int(x[5]), 0, KIND_COMPACTION) for x in db_inc["db_comp_by_step"]}
    all_db_comp_steps = set(int(x) for x in db_inc["db_compaction_steps"]) | fetched["batch"].db_compaction_steps
    extra_ckpts, compactions = _merge_db_and_transcript_compactions(
        prev_db_comp, ckpt_with_step, all_db_comp_steps, tr_comp_by_step, tr_comp_no_step
    )
    prev_comp_recs = sorted(r for r in prev_extracted.raw_records if r.kind == KIND_COMPACTION)
    cur_comp_recs = sorted([*prev_db_comp.values(), *(r for _, r in extra_ckpts)])
    if cur_comp_recs != prev_comp_recs:
        return None
    return _build_next_inc_extraction(
        prev_extracted, db_inc, fetched, new_recs, new_tools, latest_ctx, limit_by_model, all_db_comp_steps,
        compactions, first_user, clean_len_box[0] if clean_len_box else prev_extracted.first_user_clean_len,
        tr_ok, tr_inc_box[0] if tr_inc_box else None,
    )
