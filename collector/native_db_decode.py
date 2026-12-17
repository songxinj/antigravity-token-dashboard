"""Protobuf gen_metadata decoding, timestamp alignment, and two-pass compaction dedup."""

from __future__ import annotations

import bisect
from typing import Any, NamedTuple

from collector.models import (
    KIND_REGULAR,
    MAX_CTX_LIMIT_TOKENS,
    MERGE_GEN_TOP_FIELDS,
    MERGE_GEN_W9_FIELDS,
    MERGE_GEN_WRAPPED_FIELDS,
    MIN_CTX_LIMIT_TOKENS,
    NATIVE_MAX_DUR_SEC,
    NATIVE_MIN_DUR_SEC,
    PB_CTX_INFO_LIMIT,
    PB_ERR_INFO_FLAG,
    PB_GEN_STEP_INDICES,
    PB_GEN_STREAM_ERROR,
    PB_GEN_WRAPPED,
    PB_USAGE_CACHE_READ_TOKENS,
    PB_USAGE_INPUT_TOKENS,
    PB_USAGE_MODEL_ENUM,
    PB_USAGE_OUTPUT_TOKENS,
    PB_W9_CONTEXT_INFO,
    PB_W9_TIMESTAMP,
    PB_WRAPPED_ERROR_INFO,
    PB_WRAPPED_MODEL_ENUM,
    PB_WRAPPED_MODEL_ID,
    PB_WRAPPED_MODEL_LABEL,
    PB_WRAPPED_STREAM_DUR,
    PB_WRAPPED_TIMING_CTX,
    PB_WRAPPED_TTFT,
    PB_WRAPPED_USAGE,
    WANTED_GEN_TOP_FIELDS,
    WANTED_GEN_USAGE_FIELDS,
    WANTED_GEN_W9_FIELDS,
    WANTED_GEN_WRAPPED_FIELDS,
    WANTED_SINGLE_FIELD_3,
    WANTED_SINGLE_FIELD_4,
    RawRecord,
    RawToolCall,
    is_valid_record_ts,
    max_valid_epoch_sec,
    normalize_model_name,
)
from collector.proto import (
    decode_proto_str,
    parse_duration_sec,
    parse_fields,
    parse_fields_and_repeated_varints,
    parse_timestamp_sec,
    proto_nonneg_int,
    to_signed_int64,
)

_COMPACTION_DEDUP_TS_WINDOW_SEC = 120


class NativeDbTables(NamedTuple):
    step_ts_by_idx: dict[int, int]
    done_step_ts_list: list[int | None]
    step_model_by_idx: dict[int, int]
    db_compaction_steps: set[int]
    db_compaction_billed: list[tuple[int, int | None, str, int, int, int]]
    browser_billed: list[tuple[int, int | None, str, int, int, int]]
    default_model_enum: int
    user_msgs: int
    gen_rows: list[tuple[bytes]]
    tool_steps: list[tuple[int, int | None, int, str, float, int]] = []


class _PendingGenRow(NamedTuple):
    ord_i: int
    step_indices: list[int]
    direct_ts: int | None
    model: str
    inp_t: int
    cch_t: int
    out_t: int
    dur_s: int | float
    row_ctx_limit: int


def _pick_nearest_step_ts_by_idx(
    step_idx: int,
    sorted_step_idxs: list[int],
    sorted_step_ts: list[tuple[int, int]],
) -> int | None:
    """Binary-search the closest step timestamp to `step_idx` (tie-breaks to preceding step)."""
    if not sorted_step_idxs:
        return None
    pos = bisect.bisect_left(sorted_step_idxs, step_idx)
    if pos < len(sorted_step_idxs) and sorted_step_idxs[pos] == step_idx:
        return sorted_step_ts[pos][1]
    left_item = sorted_step_ts[pos - 1] if pos > 0 else None
    right_item = sorted_step_ts[pos] if pos < len(sorted_step_ts) else None
    if left_item is None:
        return right_item[1] if right_item is not None else None
    if right_item is None:
        return left_item[1]
    return left_item[1] if (step_idx - left_item[0]) <= (right_item[0] - step_idx) else right_item[1]


def _pick_nearest_step_ts(
    ord_i: int,
    done_step_ts_list: list[int | None],
    step_ts_by_idx: dict[int, int],
    *,
    step_idx: int | None = None,
    total_ords: int | None = None,
    max_valid_ts: int | None = None,
) -> int | None:
    """Find the nearest valid timestamp using step_idx first, else proportional ordinal alignment."""
    valid_upper = max_valid_epoch_sec() if max_valid_ts is None else max_valid_ts

    if step_idx is not None and step_ts_by_idx:
        exact = step_ts_by_idx.get(step_idx)
        if exact is not None and is_valid_record_ts(exact, max_ts=valid_upper):
            return exact
        sorted_items = sorted(
            (k, v) for k, v in step_ts_by_idx.items() if is_valid_record_ts(v, max_ts=valid_upper)
        )
        if sorted_items:
            return _pick_nearest_step_ts_by_idx(step_idx, [k for k, _ in sorted_items], sorted_items)

    if done_step_ts_list:
        n_done = len(done_step_ts_list)
        if total_ords is not None and total_ords > 0 and total_ords != n_done:
            center = 0 if total_ords == 1 else round(ord_i * (n_done - 1) / (total_ords - 1))
        else:
            center = ord_i
        center = max(0, min(center, n_done - 1))

        cand0 = done_step_ts_list[center]
        if cand0 is not None and is_valid_record_ts(cand0, max_ts=valid_upper):
            return cand0
        for offset in range(1, n_done + 1):
            for idx in (center - offset, center + offset):
                if 0 <= idx < n_done:
                    cand = done_step_ts_list[idx]
                    if cand is not None and is_valid_record_ts(cand, max_ts=valid_upper):
                        return cand

    if step_ts_by_idx:
        valid_vals = [v for v in step_ts_by_idx.values() if is_valid_record_ts(v, max_ts=valid_upper)]
        if valid_vals:
            return max(valid_vals)
    return None


def _decode_gen_metadata_rows(
    tables: NativeDbTables,
    *,
    sorted_step_idxs: list[int],
    sorted_step_ts: list[tuple[int, int]],
    valid_upper: int,
    fallback_resolver: Any,
    gen_turns_out: list[tuple[list[int], str, int, int, int]] | None = None,
) -> tuple[list[tuple[int, int, RawRecord]], int]:
    """Decode `gen_metadata` protobuf blobs with aligned timestamp fallbacks."""
    pending: list[_PendingGenRow] = []
    latest_ctx_limit = 0
    total_gen = len(tables.gen_rows)

    for ord_i, (blob,) in enumerate(tables.gen_rows):
        if not isinstance(blob, (bytes, bytearray, memoryview)):
            continue
        top_fields, raw_step_indices = parse_fields_and_repeated_varints(
            blob,
            wanted=WANTED_GEN_TOP_FIELDS,
            repeated_field=PB_GEN_STEP_INDICES,
            merge_fields=MERGE_GEN_TOP_FIELDS,
        )
        wrapped = top_fields.get(PB_GEN_WRAPPED)
        if not isinstance(wrapped, bytes):
            continue
        w = parse_fields(wrapped, wanted=WANTED_GEN_WRAPPED_FIELDS, merge_fields=MERGE_GEN_WRAPPED_FIELDS)
        ub = w.get(PB_WRAPPED_USAGE)
        if not isinstance(ub, bytes):
            continue
        u = parse_fields(ub, wanted=WANTED_GEN_USAGE_FIELDS)

        model_enum = proto_nonneg_int(u.get(PB_USAGE_MODEL_ENUM)) or proto_nonneg_int(
            w.get(PB_WRAPPED_MODEL_ENUM)
        )
        inp_t = proto_nonneg_int(u.get(PB_USAGE_INPUT_TOKENS))
        out_t = proto_nonneg_int(u.get(PB_USAGE_OUTPUT_TOKENS))
        cch_t = proto_nonneg_int(u.get(PB_USAGE_CACHE_READ_TOKENS))
        if inp_t == 0 and cch_t == 0 and out_t == 0:
            continue

        step_indices = [si for raw_si in raw_step_indices if (si := to_signed_int64(raw_si)) >= 0]
        model = normalize_model_name(
            decode_proto_str(w.get(PB_WRAPPED_MODEL_ID)),
            decode_proto_str(w.get(PB_WRAPPED_MODEL_LABEL)),
            model_enum,
        )

        emb_ts: int | None = None
        row_ctx_limit = 0
        tb = w.get(PB_WRAPPED_TIMING_CTX)
        if isinstance(tb, bytes):
            t_fields = parse_fields(tb, wanted=WANTED_GEN_W9_FIELDS, merge_fields=MERGE_GEN_W9_FIELDS)
            t4 = t_fields.get(PB_W9_TIMESTAMP)
            if isinstance(t4, bytes):
                emb_ts = parse_timestamp_sec(t4, max_ts=valid_upper)
            t10 = t_fields.get(PB_W9_CONTEXT_INFO)
            if isinstance(t10, bytes):
                raw_lim = parse_fields(t10, wanted=WANTED_SINGLE_FIELD_4).get(PB_CTX_INFO_LIMIT)
                if isinstance(raw_lim, int):
                    lim = to_signed_int64(raw_lim)
                    if MIN_CTX_LIMIT_TOKENS <= lim <= MAX_CTX_LIMIT_TOKENS:
                        row_ctx_limit = lim

        direct_ts: int | None = emb_ts
        if direct_ts is None:
            for s_idx in step_indices:
                cand_ts = tables.step_ts_by_idx.get(s_idx)
                if cand_ts is not None and is_valid_record_ts(cand_ts, max_ts=valid_upper):
                    direct_ts = cand_ts
                    break
        if direct_ts is None and step_indices and sorted_step_idxs:
            direct_ts = _pick_nearest_step_ts_by_idx(min(step_indices), sorted_step_idxs, sorted_step_ts)

        has_stream_error = bool(top_fields.get(PB_GEN_STREAM_ERROR))
        if not has_stream_error:
            f17_blob = w.get(PB_WRAPPED_ERROR_INFO)
            if isinstance(f17_blob, bytes) and f17_blob:
                if bool(parse_fields(f17_blob, wanted=WANTED_SINGLE_FIELD_3).get(PB_ERR_INFO_FLAG)):
                    has_stream_error = True

        if has_stream_error:
            dur_s: int | float = 0
        else:
            tot_d = (parse_duration_sec(w.get(PB_WRAPPED_TTFT)) or 0.0) + (
                parse_duration_sec(w.get(PB_WRAPPED_STREAM_DUR)) or 0.0
            )
            dur_s = round(tot_d, 2) if (out_t > 0 and NATIVE_MIN_DUR_SEC <= tot_d <= NATIVE_MAX_DUR_SEC) else 0

        pending.append(
            _PendingGenRow(ord_i, step_indices, direct_ts, model, inp_t, cch_t, out_t, dur_s, row_ctx_limit)
        )

    n_pending = len(pending)
    exact_len_match = total_gen == len(tables.done_step_ts_list)
    ordered_records: list[tuple[int, int, RawRecord]] = []

    for pos, row in enumerate(pending):
        ts = row.direct_ts
        if ts is None and exact_len_match and row.ord_i < len(tables.done_step_ts_list):
            cand = tables.done_step_ts_list[row.ord_i]
            if cand is not None and is_valid_record_ts(cand, max_ts=valid_upper):
                ts = cand
        if ts is None and not exact_len_match:
            for offset in range(1, n_pending):
                left, right = pos - offset, pos + offset
                if left >= 0 and pending[left].direct_ts is not None:
                    ts = pending[left].direct_ts
                    break
                if right < n_pending and pending[right].direct_ts is not None:
                    ts = pending[right].direct_ts
                    break
        if ts is None:
            ts = fallback_resolver(row.ord_i, step_idx=None, total_ords=total_gen)
        if ts is None or not is_valid_record_ts(ts, max_ts=valid_upper):
            continue
        if row.row_ctx_limit > 0:
            latest_ctx_limit = row.row_ctx_limit
        step_sort_key = min(row.step_indices) if row.step_indices else row.ord_i
        ordered_records.append(
            (step_sort_key, len(ordered_records), RawRecord(ts, row.model, row.inp_t, row.cch_t, row.out_t, row.dur_s, KIND_REGULAR))
        )
        if gen_turns_out is not None and row.step_indices:
            gen_turns_out.append((row.step_indices, row.model, row.inp_t, row.cch_t, row.out_t))

    return ordered_records, latest_ctx_limit


def _split_int_evenly(total: int, count: int) -> list[int]:
    """Split a non-negative integer across `count` buckets while conserving the exact sum."""
    if count <= 0:
        return []
    if total <= 0:
        return [0] * count
    base, rem = divmod(total, count)
    return [base + (1 if i < rem else 0) for i in range(count)]


def _build_native_tool_calls(
    tables: NativeDbTables,
    gen_turns: list[tuple[list[int], str, int, int, int]],
    *,
    fallback_resolver: Any,
    valid_upper: int,
) -> list[RawToolCall]:
    """Align extracted tool steps with their triggering gen_metadata turn tokens and browser billing."""
    if not tables.tool_steps:
        return []

    tool_step_set = {item[0] for item in tables.tool_steps}
    turn_attr: dict[int, list[Any]] = {}

    for step_indices, gen_model, inp_t, cch_t, out_t in gen_turns:
        matched = [si for si in step_indices if si in tool_step_set]
        if not matched:
            continue
        k = len(matched)
        inps = _split_int_evenly(inp_t, k)
        cchs = _split_int_evenly(cch_t, k)
        outs = _split_int_evenly(out_t, k)
        for i, si in enumerate(matched):
            prev = turn_attr.get(si)
            if prev is None:
                turn_attr[si] = [gen_model, inps[i], cchs[i], outs[i]]
            else:
                prev[1] += inps[i]
                prev[2] += cchs[i]
                prev[3] += outs[i]

    browser_by_step: dict[int, tuple[str, int, int, int]] = {}
    for b_idx, _ts_b, b_model, b_inp, b_cch, b_out in tables.browser_billed:
        browser_by_step[b_idx] = (b_model, b_inp, b_cch, b_out)

    out_items: list[tuple[int, int, RawToolCall]] = []
    for step_idx, ts_raw, model_enum, tool_name, dur_s, status_code in tables.tool_steps:
        ts_val = ts_raw if (ts_raw is not None and is_valid_record_ts(ts_raw, max_ts=valid_upper)) else None
        if ts_val is None:
            ts_val = fallback_resolver(0, step_idx=step_idx)
        if ts_val is None or not is_valid_record_ts(ts_val, max_ts=valid_upper):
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
            inp_t += b_info[1]
            cch_t += b_info[2]
            out_t += b_info[3]

        out_items.append(
            (
                ts_val,
                step_idx,
                RawToolCall(ts_val, model_name, tool_name, dur_s, status_code, inp_t, cch_t, out_t),
            )
        )

    out_items.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in out_items]


def _merge_db_and_transcript_compactions(
    db_compaction_records_by_step: dict[int, RawRecord],
    ckpt_records_with_step: list[tuple[int | None, RawRecord]],
    db_compaction_steps: set[int],
    tr_compaction_counts_by_step: dict[int, int],
    tr_compaction_no_step_count: int,
) -> tuple[list[tuple[int, RawRecord]], int]:
    """Two-pass exact-then-proximity compaction dedup preventing rewind swallow & step-less dup."""
    deduped = [False] * len(ckpt_records_with_step)
    matched_db_steps: set[int] = set()
    matched_no_step_count = 0

    def _same_tokens(a: RawRecord, b: RawRecord) -> bool:
        return a.inp == b.inp and a.cache_read == b.cache_read and a.out == b.out

    # Pass 1a: exact token match on identical step_key.
    for i, (step_key, tr_rec) in enumerate(ckpt_records_with_step):
        if step_key is not None and step_key in db_compaction_records_by_step:
            if step_key not in matched_db_steps and _same_tokens(tr_rec, db_compaction_records_by_step[step_key]):
                matched_db_steps.add(step_key)
                deduped[i] = True

    # Pass 1b: exact token match for step-less transcript checkpoints within proximity window.
    for i, (step_key, tr_rec) in enumerate(ckpt_records_with_step):
        if deduped[i] or step_key is not None:
            continue
        best_step: int | None = None
        best_diff: int | None = None
        for db_step, db_rec in db_compaction_records_by_step.items():
            if db_step in matched_db_steps or not _same_tokens(tr_rec, db_rec):
                continue
            diff = abs(tr_rec.ts - db_rec.ts)
            if diff <= _COMPACTION_DEDUP_TS_WINDOW_SEC and (best_diff is None or diff < best_diff):
                best_diff, best_step = diff, db_step
        if best_step is not None:
            matched_db_steps.add(best_step)
            deduped[i] = True
            matched_no_step_count += 1

    # Pass 2: timestamp proximity match ONLY for still-unmatched DB steps (closest entry wins).
    for db_step, db_rec in db_compaction_records_by_step.items():
        if db_step in matched_db_steps:
            continue
        best_idx: int | None = None
        best_diff = None
        for i, (step_key, tr_rec) in enumerate(ckpt_records_with_step):
            if deduped[i] or step_key != db_step:
                continue
            diff = abs(tr_rec.ts - db_rec.ts)
            if diff <= _COMPACTION_DEDUP_TS_WINDOW_SEC and (best_diff is None or diff < best_diff):
                best_diff, best_idx = diff, i
        if best_idx is not None:
            matched_db_steps.add(db_step)
            deduped[best_idx] = True

    extra_records = [
        (step_key if step_key is not None else 1_000_000_000, tr_rec)
        for i, (step_key, tr_rec) in enumerate(ckpt_records_with_step)
        if not deduped[i]
    ]
    all_steps = db_compaction_steps | set(tr_compaction_counts_by_step.keys())
    compactions = max(0, tr_compaction_no_step_count - matched_no_step_count)
    for s_idx in all_steps:
        compactions += max(1 if s_idx in db_compaction_steps else 0, tr_compaction_counts_by_step.get(s_idx, 0))
    return extra_records, compactions
