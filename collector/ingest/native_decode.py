"""Protobuf `gen_metadata` decoding, timestamp alignment, and per-model context-window tracking."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, NamedTuple

from collector.core import constants as C
from collector.core.model_norm import infer_model_ctx_limit, normalize_model_name
from collector.core.proto import (
    decode_proto_str,
    parse_duration_sec,
    parse_fields,
    parse_fields_and_repeated_varints,
    parse_timestamp_sec,
    proto_nonneg_int,
    to_signed_int64,
)
from collector.core.records import RawRecord, is_valid_record_ts
from collector.ingest.native_ts_align import (
    _pick_nearest_step_ts,
    _pick_nearest_step_ts_by_idx,
    _precompute_nearest_direct_ts,
    _search_done_step_ts,
)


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
    # Immutable default prevents cross-instance mutation leaks when callers omit tool_steps.
    tool_steps: Sequence[tuple[int, int | None, int, str, float, int]] = ()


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
    ttft_s: float = 0.0


def _extract_timing_and_ctx(tb: Any, valid_upper: int) -> tuple[int | None, int]:
    """Extract embedded timestamp and bounded context-window limit from wrapped field 9."""
    if not isinstance(tb, (bytes, bytearray, memoryview)) or not tb:
        return None, 0
    t_fields = parse_fields(tb, wanted=C.WANTED_GEN_W9_FIELDS, merge_fields=C.MERGE_GEN_W9_FIELDS)
    t4 = t_fields.get(C.PB_W9_TIMESTAMP)
    emb_ts = parse_timestamp_sec(t4, max_ts=valid_upper) if isinstance(t4, bytes) else None
    t10 = t_fields.get(C.PB_W9_CONTEXT_INFO)
    if not isinstance(t10, bytes):
        return emb_ts, 0
    raw_lim = parse_fields(t10, wanted=C.WANTED_SINGLE_FIELD_4).get(C.PB_CTX_INFO_LIMIT)
    if isinstance(raw_lim, bool) or not isinstance(raw_lim, int):
        return emb_ts, 0
    lim = to_signed_int64(raw_lim)
    return emb_ts, (lim if C.MIN_CTX_LIMIT_TOKENS <= lim <= C.MAX_CTX_LIMIT_TOKENS else 0)


def _compute_gen_duration_sec(
    top_fields: dict[int, int | bytes],
    w: dict[int, int | bytes],
    out_t: int,
) -> int | float:
    """Compute bounded response duration (TTFT + stream), returning 0 on error or zero output."""
    has_err = bool(top_fields.get(C.PB_GEN_STREAM_ERROR))
    if not has_err:
        f17 = w.get(C.PB_WRAPPED_ERROR_INFO)
        if isinstance(f17, bytes) and f17:
            has_err = bool(parse_fields(f17, wanted=C.WANTED_SINGLE_FIELD_3).get(C.PB_ERR_INFO_FLAG))
    if has_err or out_t <= 0:
        return 0
    tot_d = (parse_duration_sec(w.get(C.PB_WRAPPED_TTFT)) or 0.0) + (
        parse_duration_sec(w.get(C.PB_WRAPPED_STREAM_DUR)) or 0.0
    )
    return round(tot_d, 2) if C.NATIVE_MIN_DUR_SEC <= tot_d <= C.NATIVE_MAX_DUR_SEC else 0


def _resolve_direct_step_ts(
    emb_ts: int | None,
    step_indices: list[int],
    tables: NativeDbTables,
    sorted_step_idxs: list[int],
    sorted_step_ts: list[tuple[int, int]],
    valid_upper: int,
) -> int | None:
    if emb_ts is not None:
        return emb_ts
    for s_idx in step_indices:
        cand_ts = tables.step_ts_by_idx.get(s_idx)
        if cand_ts is not None and is_valid_record_ts(cand_ts, max_ts=valid_upper):
            return cand_ts
    if step_indices and sorted_step_idxs:
        return _pick_nearest_step_ts_by_idx(min(step_indices), sorted_step_idxs, sorted_step_ts)
    return None


def _decode_single_gen_blob(
    ord_i: int,
    blob: Any,
    tables: NativeDbTables,
    sorted_step_idxs: list[int],
    sorted_step_ts: list[tuple[int, int]],
    valid_upper: int,
) -> _PendingGenRow | None:
    if not isinstance(blob, (bytes, bytearray, memoryview)) or not blob:
        return None
    top_fields, raw_steps = parse_fields_and_repeated_varints(
        blob, wanted=C.WANTED_GEN_TOP_FIELDS, repeated_field=C.PB_GEN_STEP_INDICES, merge_fields=C.MERGE_GEN_TOP_FIELDS
    )
    wrapped = top_fields.get(C.PB_GEN_WRAPPED)
    if not isinstance(wrapped, bytes):
        return None
    w = parse_fields(wrapped, wanted=C.WANTED_GEN_WRAPPED_FIELDS, merge_fields=C.MERGE_GEN_WRAPPED_FIELDS)
    ub = w.get(C.PB_WRAPPED_USAGE)
    if not isinstance(ub, bytes):
        return None
    u = parse_fields(ub, wanted=C.WANTED_GEN_USAGE_FIELDS)

    inp_t = proto_nonneg_int(u.get(C.PB_USAGE_INPUT_TOKENS))
    out_t = proto_nonneg_int(u.get(C.PB_USAGE_OUTPUT_TOKENS))
    cch_t = proto_nonneg_int(u.get(C.PB_USAGE_CACHE_READ_TOKENS))
    if inp_t == 0 and cch_t == 0 and out_t == 0:
        return None

    model_enum = proto_nonneg_int(u.get(C.PB_USAGE_MODEL_ENUM)) or proto_nonneg_int(w.get(C.PB_WRAPPED_MODEL_ENUM))
    step_indices = [si for raw_si in raw_steps if (si := to_signed_int64(raw_si)) >= 0]
    model = normalize_model_name(
        decode_proto_str(w.get(C.PB_WRAPPED_MODEL_ID)),
        decode_proto_str(w.get(C.PB_WRAPPED_MODEL_LABEL)),
        model_enum,
    )
    emb_ts, row_ctx_limit = _extract_timing_and_ctx(w.get(C.PB_WRAPPED_TIMING_CTX), valid_upper)
    direct_ts = _resolve_direct_step_ts(emb_ts, step_indices, tables, sorted_step_idxs, sorted_step_ts, valid_upper)
    dur_s = _compute_gen_duration_sec(top_fields, w, out_t)
    ttft_s = parse_duration_sec(w.get(C.PB_WRAPPED_TTFT)) if dur_s > 0 else None
    return _PendingGenRow(ord_i, step_indices, direct_ts, model, inp_t, cch_t, out_t, dur_s, row_ctx_limit, ttft_s or 0.0)


def _resolve_pending_row_ts(
    pos: int,
    row: _PendingGenRow,
    pending: list[_PendingGenRow],
    tables: NativeDbTables,
    *,
    exact_len_match: bool,
    total_gen: int,
    valid_upper: int,
    fallback_resolver: Any,
    nearest_direct_ts: Sequence[int | None] | None = None,
) -> int | None:
    if row.direct_ts is not None:
        return row.direct_ts
    if exact_len_match and row.ord_i < len(tables.done_step_ts_list):
        cand = tables.done_step_ts_list[row.ord_i]
        if cand is not None and is_valid_record_ts(cand, max_ts=valid_upper):
            return cand
    # Prefer O(1) precomputed nearest neighbor when available; fall back to local scan for direct callers.
    if nearest_direct_ts is not None:
        neighbor_ts = nearest_direct_ts[pos]
        if neighbor_ts is not None:
            return neighbor_ts
        return fallback_resolver(row.ord_i, step_idx=None, total_ords=total_gen)
    n_pending = len(pending)
    for offset in range(1, n_pending):
        left, right = pos - offset, pos + offset
        if left >= 0 and pending[left].direct_ts is not None:
            return pending[left].direct_ts
        if right < n_pending and pending[right].direct_ts is not None:
            return pending[right].direct_ts
    return fallback_resolver(row.ord_i, step_idx=None, total_ords=total_gen)


def _update_model_ctx_limit(
    row: _PendingGenRow,
    limit_by_model: dict[str, int],
    latest_ctx_limit: int,
    has_any_reported: bool,
) -> int:
    """Resolve effective context limit per model turn, avoiding cross-model window pollution."""
    if not has_any_reported:
        return 0
    if row.row_ctx_limit > 0:
        limit_by_model[row.model] = row.row_ctx_limit
        return row.row_ctx_limit
    if row.model in limit_by_model:
        return limit_by_model[row.model]

    inferred = infer_model_ctx_limit(row.model)
    prompt_ctx = row.inp_t + row.cch_t
    eff = max(inferred, prompt_ctx) if inferred > 0 else max(latest_ctx_limit, prompt_ctx)
    if eff > 0:
        limit_by_model[row.model] = eff
    return eff if eff > 0 else latest_ctx_limit


def _decode_gen_metadata_rows_with_limits(
    tables: NativeDbTables,
    *,
    sorted_step_idxs: list[int],
    sorted_step_ts: list[tuple[int, int]],
    valid_upper: int,
    fallback_resolver: Any,
    gen_turns_out: list[tuple[list[int], str, int, int, int]] | None = None,
) -> tuple[list[tuple[int, int, RawRecord]], int, dict[str, int]]:
    """Decode `gen_metadata` rows into ordered records, latest ctx_limit, and per-model limits."""
    pending: list[_PendingGenRow] = []
    total_gen = len(tables.gen_rows)
    for ord_i, (blob,) in enumerate(tables.gen_rows):
        decoded = _decode_single_gen_blob(
            ord_i, blob, tables, sorted_step_idxs, sorted_step_ts, valid_upper
        )
        if decoded is not None:
            pending.append(decoded)

    has_any_reported = any(r.row_ctx_limit > 0 for r in pending)
    exact_len_match = total_gen == len(tables.done_step_ts_list)
    nearest_direct_ts = _precompute_nearest_direct_ts([r.direct_ts for r in pending])
    ordered_records: list[tuple[int, int, RawRecord]] = []
    limit_by_model: dict[str, int] = {}
    latest_ctx_limit = 0

    for pos, row in enumerate(pending):
        ts = _resolve_pending_row_ts(
            pos, row, pending, tables,
            exact_len_match=exact_len_match, total_gen=total_gen, valid_upper=valid_upper,
            fallback_resolver=fallback_resolver, nearest_direct_ts=nearest_direct_ts,
        )
        if ts is None or not is_valid_record_ts(ts, max_ts=valid_upper):
            continue
        latest_ctx_limit = _update_model_ctx_limit(row, limit_by_model, latest_ctx_limit, has_any_reported)
        step_sort_key = min(row.step_indices) if row.step_indices else row.ord_i
        rec = RawRecord(ts, row.model, row.inp_t, row.cch_t, row.out_t, row.dur_s, C.KIND_REGULAR, row.ttft_s)
        ordered_records.append((step_sort_key, len(ordered_records), rec))
        if gen_turns_out is not None and row.step_indices:
            gen_turns_out.append((row.step_indices, row.model, row.inp_t, row.cch_t, row.out_t))

    return ordered_records, latest_ctx_limit, limit_by_model


def _decode_gen_metadata_rows(
    tables: NativeDbTables,
    *,
    sorted_step_idxs: list[int],
    sorted_step_ts: list[tuple[int, int]],
    valid_upper: int,
    fallback_resolver: Any,
    gen_turns_out: list[tuple[list[int], str, int, int, int]] | None = None,
) -> tuple[list[tuple[int, int, RawRecord]], int]:
    """Compatibility 2-tuple wrapper returning `(ordered_records, latest_ctx_limit)`."""
    ordered, latest_lim, _by_model = _decode_gen_metadata_rows_with_limits(
        tables,
        sorted_step_idxs=sorted_step_idxs,
        sorted_step_ts=sorted_step_ts,
        valid_upper=valid_upper,
        fallback_resolver=fallback_resolver,
        gen_turns_out=gen_turns_out,
    )
    return ordered, latest_lim


__all__ = [
    "NativeDbTables",
    "_PendingGenRow",
    "_compute_gen_duration_sec",
    "_decode_gen_metadata_rows",
    "_decode_gen_metadata_rows_with_limits",
    "_decode_single_gen_blob",
    "_extract_timing_and_ctx",
    "_pick_nearest_step_ts",
    "_pick_nearest_step_ts_by_idx",
    "_precompute_nearest_direct_ts",
    "_resolve_pending_row_ts",
    "_search_done_step_ts",
    "_update_model_ctx_limit",
]
