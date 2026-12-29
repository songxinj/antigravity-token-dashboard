"""Native SQLite tool step parsing, turn token splitting, and O(N log N) fallback merging."""

from __future__ import annotations

import bisect
import sqlite3
from collections import defaultdict
from typing import Any

from collector.core import constants as C
from collector.core.model_norm import normalize_model_name
from collector.core.proto import (
    decode_proto_str,
    parse_fields,
    parse_timestamp_float,
    parse_timestamp_sec,
    proto_nonneg_int,
)
from collector.core.records import RawRecord, RawToolCall, is_valid_record_ts
from collector.ingest.native_decode import NativeDbTables

_FALLBACK_TOOL_MATCH_WINDOW_SEC = 3600


def _split_int_evenly(total: int, count: int) -> list[int]:
    """Split a non-negative integer across `count` buckets while conserving the exact sum."""
    if count <= 0:
        return []
    if total <= 0:
        return [0] * count
    base, rem = divmod(total, count)
    return [base + (1 if i < rem else 0) for i in range(count)]


def _classify_tool_status(status: Any, has_error: bool) -> int:
    if status == C.STEP_STATUS_CANCELLED:
        return C.TOOL_STATUS_CANCELLED
    if status == C.STEP_STATUS_ERROR or has_error:
        return C.TOOL_STATUS_ERROR
    if status == C.STEP_STATUS_DONE:
        return C.TOOL_STATUS_OK
    return C.TOOL_STATUS_OTHER


def parse_tool_from_meta_fields(
    step_idx: int,
    status_val: Any,
    has_err_val: Any,
    mf: dict[int, int | bytes],
    valid_upper: int,
) -> tuple[int, int | None, int, str, float, int] | None:
    """Build a parsed tool-step tuple from already-decoded protobuf `steps.metadata` fields."""
    f4 = mf.get(C.PB_STEP_TOOL_CALL)
    if not isinstance(f4, bytes) or not f4:
        return None
    tool_name = decode_proto_str(parse_fields(f4, wanted=C.WANTED_TOOL_CALL_FIELDS).get(C.PB_TOOL_CALL_NAME))
    if not tool_name:
        return None

    start_f = (
        parse_timestamp_float(mf.get(C.PB_STEP_STARTED_TS), max_ts=valid_upper)
        or parse_timestamp_float(mf.get(C.PB_STEP_ALT_STARTED_TS), max_ts=valid_upper)
        or parse_timestamp_float(mf.get(C.PB_STEP_CREATED_TS), max_ts=valid_upper)
    )
    end_f = parse_timestamp_float(mf.get(C.PB_STEP_ALT_TS_8), max_ts=valid_upper)
    dur_s = 0.0
    if start_f is not None and end_f is not None and 0.0 <= (end_f - start_f) <= C.TOOL_MAX_DUR_SEC:
        dur_s = round(end_f - start_f, 2)

    ts_val = (
        int(start_f)
        if start_f is not None
        else (
            parse_timestamp_sec(mf.get(C.PB_STEP_ALT_TS_32), max_ts=valid_upper)
            or (int(end_f) if end_f is not None else None)
        )
    )
    return (
        step_idx,
        ts_val,
        proto_nonneg_int(mf.get(C.PB_STEP_MODEL_ENUM)),
        tool_name,
        dur_s,
        _classify_tool_status(status_val, bool(has_err_val)),
    )


def _parse_single_tool_row(
    step_idx: Any, status_val: Any, has_err_val: Any, meta_blob: Any, valid_upper: int
) -> tuple[int, int | None, int, str, float, int] | None:
    if not isinstance(step_idx, int) or not isinstance(meta_blob, (bytes, bytearray, memoryview)):
        return None
    mf = parse_fields(meta_blob, wanted=C.WANTED_STEP_TOOL_META_FIELDS, merge_fields=C.MERGE_STEP_TOOL_META_FIELDS)
    return parse_tool_from_meta_fields(step_idx, status_val, has_err_val, mf, valid_upper)


def _extract_tool_steps(
    cur: sqlite3.Cursor, *, has_error_details: bool, valid_upper: int
) -> list[tuple[int, int | None, int, str, float, int]]:
    """Standalone tool-step extractor retained for compatibility facades and direct callers."""
    err_expr = "(error_details IS NOT NULL AND length(error_details) > 0)" if has_error_details else "0"
    rows = cur.execute(
        f"SELECT idx, status, {err_expr}, metadata FROM steps "
        f"WHERE step_type NOT IN ({C.STEP_TYPE_USER_INPUT}, {C.STEP_TYPE_PLANNER_RESPONSE}, {C.STEP_TYPE_CHECKPOINT}) "
        f"AND metadata IS NOT NULL AND length(metadata) > 0 AND length(metadata) <= ? ORDER BY idx",
        (C.MAX_TOOL_META_BYTES,),
    ).fetchall()
    out: list[tuple[int, int | None, int, str, float, int]] = []
    for step_idx, status_val, has_err_val, meta_blob in rows:
        parsed = _parse_single_tool_row(step_idx, status_val, has_err_val, meta_blob, valid_upper)
        if parsed is not None:
            out.append(parsed)
    return out


def _build_turn_token_attribution(
    tool_step_set: set[int], gen_turns: list[tuple[list[int], str, int, int, int]]
) -> dict[int, list[Any]]:
    turn_attr: dict[int, list[Any]] = {}
    for step_indices, gen_model, inp_t, cch_t, out_t in gen_turns:
        matched = [si for si in step_indices if si in tool_step_set]
        if not matched:
            continue
        k = len(matched)
        inps, cchs, outs = _split_int_evenly(inp_t, k), _split_int_evenly(cch_t, k), _split_int_evenly(out_t, k)
        for i, si in enumerate(matched):
            prev = turn_attr.get(si)
            if prev is None:
                turn_attr[si] = [gen_model, inps[i], cchs[i], outs[i]]
            else:
                prev[1] += inps[i]
                prev[2] += cchs[i]
                prev[3] += outs[i]
    return turn_attr


def _build_native_tool_calls(
    tables: NativeDbTables,
    gen_turns: list[tuple[list[int], str, int, int, int]],
    *,
    fallback_resolver: Any,
    valid_upper: int,
    strict_ts: bool = False,
) -> list[RawToolCall] | None:
    """Align extracted tool steps with triggering gen_metadata turn tokens and browser billing."""
    if not tables.tool_steps:
        return []
    turn_attr = _build_turn_token_attribution({item[0] for item in tables.tool_steps}, gen_turns)
    browser_by_step = {
        b_idx: (b_model, b_inp, b_cch, b_out)
        for b_idx, _ts_b, b_model, b_inp, b_cch, b_out in tables.browser_billed
    }
    out_items: list[tuple[int, int, RawToolCall]] = []
    for step_idx, ts_raw, model_enum, tool_name, dur_s, status_code in tables.tool_steps:
        ts_val = ts_raw if (ts_raw is not None and is_valid_record_ts(ts_raw, max_ts=valid_upper)) else None
        if ts_val is None:
            ts_val = fallback_resolver(0, step_idx=step_idx)
        if ts_val is None or not is_valid_record_ts(ts_val, max_ts=valid_upper):
            if strict_ts:
                return None
            continue
        attr = turn_attr.get(step_idx)
        if attr is not None:
            model_name, inp_t, cch_t, out_t = attr[0], attr[1], attr[2], attr[3]
        else:
            model_name = normalize_model_name("", "", model_enum or tables.default_model_enum)
            inp_t = cch_t = out_t = 0
        b_info = browser_by_step.get(step_idx)
        if b_info is not None:
            if attr is None and b_info[0]:
                model_name = b_info[0]
            inp_t, cch_t, out_t = inp_t + b_info[1], cch_t + b_info[2], out_t + b_info[3]
        out_items.append(
            (ts_val, step_idx, RawToolCall(ts_val, model_name, tool_name, dur_s, status_code, inp_t, cch_t, out_t))
        )
    out_items.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in out_items]


def _pick_regular_turn_index(dtc_ts: int, reg_ts: list[int], is_sorted: bool) -> int:
    if is_sorted:
        pos = bisect.bisect_right(reg_ts, dtc_ts) - 1
        return pos if pos >= 0 else 0
    best = -1
    best_ts = -1
    for r_i, ts in enumerate(reg_ts):
        if ts <= dtc_ts and ts >= best_ts:
            best = r_i
            best_ts = ts
    return best if best >= 0 else 0


def _attribute_db_tools_from_regular_turns(
    db_tools: list[RawToolCall], reg_turns: list[RawRecord]
) -> list[RawToolCall]:
    """Attribute regular transcript turn tokens/models onto 0-token DB tool steps in O(T log R)."""
    if not reg_turns:
        return list(db_tools)
    reg_ts = [rec.ts for rec in reg_turns]
    is_sorted = all(reg_ts[i] <= reg_ts[i + 1] for i in range(len(reg_ts) - 1))
    turn_buckets: dict[int, list[int]] = {}
    for ti, dtc in enumerate(db_tools):
        if dtc.inp + dtc.cache_read + dtc.out > 0:
            continue
        turn_buckets.setdefault(_pick_regular_turn_index(dtc.ts, reg_ts, is_sorted), []).append(ti)

    updated = list(db_tools)
    for r_i, tool_idxs in turn_buckets.items():
        rec = reg_turns[r_i]
        k = len(tool_idxs)
        inps, cchs, outs = _split_int_evenly(rec.inp, k), _split_int_evenly(rec.cache_read, k), _split_int_evenly(rec.out, k)
        for pos, ti in enumerate(tool_idxs):
            dtc = updated[ti]
            eff_model = rec.model if dtc.model in (C.UNKNOWN_MODEL, "", "unknown") else dtc.model
            updated[ti] = RawToolCall(dtc.ts, eff_model, dtc.tool, dtc.dur_s, dtc.status, inps[pos], cchs[pos], outs[pos])
    return updated


def _index_db_tools_by_name(
    db_tools: list[RawToolCall],
) -> tuple[dict[str, list[int]], dict[str, list[int] | None]]:
    by_tool: dict[str, list[int]] = defaultdict(list)
    for j, dtc in enumerate(db_tools):
        by_tool[dtc.tool].append(j)
    ts_map: dict[str, list[int] | None] = {}
    for tname, idxs in by_tool.items():
        ts_list = [db_tools[j].ts for j in idxs]
        ts_map[tname] = ts_list if all(ts_list[i] <= ts_list[i + 1] for i in range(len(ts_list) - 1)) else None
    return by_tool, ts_map


def _pick_closest_unused_db_tool(
    ftc_ts: int,
    bucket_idxs: list[int],
    bucket_ts: list[int] | None,
    db_tools: list[RawToolCall],
    used_db: list[bool],
) -> int | None:
    if not bucket_idxs:
        return None
    if bucket_ts is not None:
        lo = bisect.bisect_left(bucket_ts, ftc_ts - _FALLBACK_TOOL_MATCH_WINDOW_SEC)
        hi = bisect.bisect_right(bucket_ts, ftc_ts + _FALLBACK_TOOL_MATCH_WINDOW_SEC)
        scan = bucket_idxs[lo:hi]
    else:
        scan = bucket_idxs

    best_j: int | None = None
    best_diff: int | None = None
    for j in scan:
        if used_db[j]:
            continue
        diff = abs(db_tools[j].ts - ftc_ts)
        if diff <= _FALLBACK_TOOL_MATCH_WINDOW_SEC and (best_diff is None or diff < best_diff):
            best_diff, best_j = diff, j
    return best_j


def merge_fallback_tool_calls(
    db_tools: list[RawToolCall], fb_tools: list[RawToolCall], fb_records: list[RawRecord]
) -> list[RawToolCall]:
    """Merge DB tool durations/statuses with transcript token & model attribution on fallback."""
    if not db_tools:
        return list(fb_tools)
    reg_turns = [r for r in fb_records if r.kind == C.KIND_REGULAR]
    if not fb_tools:
        return _attribute_db_tools_from_regular_turns(db_tools, reg_turns)

    by_tool, ts_map = _index_db_tools_by_name(db_tools)
    used_db = [False] * len(db_tools)
    merged: list[tuple[int, int, RawToolCall]] = []
    default_reg_model = reg_turns[-1].model if reg_turns else ""

    for seq, ftc in enumerate(fb_tools):
        best_j = _pick_closest_unused_db_tool(ftc.ts, by_tool.get(ftc.tool, []), ts_map.get(ftc.tool), db_tools, used_db)
        if best_j is None:
            merged.append((ftc.ts, seq, ftc))
            continue
        used_db[best_j] = True
        dtc = db_tools[best_j]
        eff_model = ftc.model if ftc.model not in (C.UNKNOWN_MODEL, "", "unknown") else dtc.model
        merged.append((
            dtc.ts, seq,
            RawToolCall(dtc.ts, eff_model, ftc.tool, dtc.dur_s, dtc.status, ftc.inp + dtc.inp, ftc.cache_read + dtc.cache_read, ftc.out + dtc.out),
        ))

    base_seq = len(merged)
    for j, dtc in enumerate(db_tools):
        if used_db[j]:
            continue
        eff_model = default_reg_model if (dtc.model in (C.UNKNOWN_MODEL, "", "unknown") and default_reg_model) else dtc.model
        merged.append((dtc.ts, base_seq + j, RawToolCall(dtc.ts, eff_model, dtc.tool, dtc.dur_s, dtc.status, dtc.inp, dtc.cache_read, dtc.out)))

    merged.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in merged]
