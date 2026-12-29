"""Per-conversation lightweight summary (`ConvSummary`) and incremental content digests."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, NamedTuple

from collector.core.constants import (
    KIND_BROWSER_SUBAGENT,
    KIND_COMPACTION,
    KIND_REGULAR,
    MIN_VALID_EPOCH_SEC,
)
from collector.core.records import ExtractedConversation, RawRecord, RawToolCall, is_valid_record_ts
from collector.ingest.cache_codec import _truncate_first_user_for_cache
from collector.storage.context_stats import (
    _MAX_SQLITE_INT64,
    _safe_sqlite_int,
    _sanitize_duration,
    finalize_single_conv_ctx_metrics,
)


class ConvSummary(NamedTuple):
    source_kind: str
    user_msgs: int
    first_user_content: str | None
    first_user_len: int
    first_user_checked: bool
    ctx_limit: int
    compactions: int
    model_ctx_limits: dict[str, int] | None
    rec_count: int
    tc_count: int
    first_ts: int
    last_ts: int
    has_regular: int
    just_compacted: int
    cur_ctx: int
    peak_ctx: int
    all_peak_ctx: int
    eff_compactions: int
    compaction_tokens: int
    eff_ctx_limit: int
    max_ctx_pct: float
    model_totals: dict[str, list[int]]
    extra_tool_models: tuple[str, ...]
    tool_totals: dict[str, list[Any]]
    speed_samples: int
    valid_out_sum: int
    valid_dur_sum: float
    content_hash: str


def _filter_and_sort_records(
    raw_records: list[RawRecord],
    valid_upper: int,
) -> list[tuple[int, str, int, int, int, float, int, float]]:
    out: list[tuple[int, int, str, int, int, int, float, int, float]] = []
    min_ts = MIN_VALID_EPOCH_SEC
    max_i64 = _MAX_SQLITE_INT64
    isfinite = math.isfinite
    for idx, rec in enumerate(raw_records):
        ts = rec.ts
        if type(ts) is int:
            if ts < min_ts or ts > valid_upper:
                continue
        elif not is_valid_record_ts(ts, max_ts=valid_upper):
            continue
        else:
            ts = int(ts)
        inp = rec.inp if (type(rec.inp) is int and 0 <= rec.inp <= max_i64) else _safe_sqlite_int(rec.inp)
        cch = rec.cache_read if (type(rec.cache_read) is int and 0 <= rec.cache_read <= max_i64) else _safe_sqlite_int(rec.cache_read)
        out_tok = rec.out if (type(rec.out) is int and 0 <= rec.out <= max_i64) else _safe_sqlite_int(rec.out)
        dv = rec.dur_s
        dur = (
            (float(dv) if 0 < dv <= max_i64 else _sanitize_duration(dv))
            if type(dv) is int
            else (dv if (type(dv) is float and isfinite(dv) and dv > 0.0) else _sanitize_duration(dv))
        )
        kind = rec.kind if rec.kind in (KIND_COMPACTION, KIND_BROWSER_SUBAGENT) else KIND_REGULAR
        out.append((ts, idx, rec.model, inp, cch, out_tok, dur, kind, _sanitize_duration(rec.ttft_s)))
    # Preserve exact (ts, seq_in_conv) causal order for D1/D2/D7 compaction context state.
    out.sort(key=lambda item: (item[0], item[1]))
    return [(t, m, i, c, o, d, k, ft) for (t, _, m, i, c, o, d, k, ft) in out]


def _filter_and_sort_tools(
    raw_tools: Any,
    valid_upper: int,
    rec_models: dict[str, list[int]],
) -> tuple[list[tuple[int, str, str, float, int, int, int, int]], dict[str, list[Any]], tuple[str, ...]]:
    if not raw_tools:
        return [], {}, ()
    min_ts = MIN_VALID_EPOCH_SEC
    max_i64 = _MAX_SQLITE_INT64
    items: list[tuple[int, int, str, str, float, int, int, int, int]] = []
    tool_totals: dict[str, list[Any]] = {}
    extra_models: list[str] = []
    extra_seen: set[str] = set()
    for idx, tc in enumerate(raw_tools):
        ts = tc.ts
        if type(ts) is int:
            if ts < min_ts or ts > valid_upper:
                continue
        elif not is_valid_record_ts(ts, max_ts=valid_upper):
            continue
        else:
            ts = int(ts)
        dur = _sanitize_duration(tc.dur_s)
        st = tc.status if (type(tc.status) is int and 0 <= tc.status <= 3) else 3
        inp = tc.inp if (type(tc.inp) is int and 0 <= tc.inp <= max_i64) else _safe_sqlite_int(tc.inp)
        cch = tc.cache_read if (type(tc.cache_read) is int and 0 <= tc.cache_read <= max_i64) else _safe_sqlite_int(tc.cache_read)
        out_tok = tc.out if (type(tc.out) is int and 0 <= tc.out <= max_i64) else _safe_sqlite_int(tc.out)
        items.append((ts, idx, tc.model, tc.tool, dur, st, inp, cch, out_tok))
        entry = tool_totals.get(tc.tool)
        tok = inp + cch + out_tok
        if entry is None:
            tool_totals[tc.tool] = [1, tok, dur]
        else:
            entry[0] += 1
            entry[1] += tok
            entry[2] += dur
        if tc.model not in rec_models and tc.model not in extra_seen:
            extra_seen.add(tc.model)
            extra_models.append(tc.model)
    items.sort(key=lambda it: (it[0], it[1]))
    sorted_tools = [(t, m, tn, d, s, i, c, o) for (t, _, m, tn, d, s, i, c, o) in items]
    return sorted_tools, tool_totals, tuple(extra_models)


def _update_single_ctx_counter(
    state: list[int],
    model_peaks: dict[int, int],
    *,
    seq: int,
    ts: int,
    m_i: int,
    p_ctx: int,
    tot: int,
    kind: int,
) -> None:
    # state = [l_reg_ts, l_reg_seq, l_reg_ctx, l_reg_model, reg_peak, l_comp_ts, l_comp_seq, comp_peak, cc_cnt, comp_tok]
    if kind == KIND_COMPACTION:
        state[8] += 1
        state[9] += tot
        state[7] = max(state[7], p_ctx)
        if ts > state[5] or (ts == state[5] and seq > state[6]):
            state[5], state[6] = ts, seq
        pk_key = state[3] if state[3] >= 0 else -1
        if p_ctx > model_peaks.get(pk_key, 0):
            model_peaks[pk_key] = p_ctx
        return
    if kind == KIND_BROWSER_SUBAGENT:
        return
    state[4] = max(state[4], p_ctx)
    if p_ctx > model_peaks.get(m_i, 0):
        model_peaks[m_i] = p_ctx
    if ts > state[0] or (ts == state[0] and seq > state[1]):
        state[0], state[1], state[2], state[3] = ts, seq, p_ctx, m_i


def _accumulate_context_counters(
    sorted_recs: list[tuple[int, str, int, int, int, float, int, float]],
) -> tuple[dict[str, list[int]], list[str], dict[int, int], tuple[int, int, int, int, int, int, int, int, int, int, int, int, float]]:
    model_totals: dict[str, list[int]] = {}
    local_models: list[str] = []
    local_m_idx: dict[str, int] = {}
    model_peaks: dict[int, int] = {}
    ctx_s = [-1, -1, 0, -1, 0, -1, -1, 0, 0, 0]
    spd_cnt = v_out = 0
    v_dur = 0.0
    for seq, (ts, model, inp, cch, out_tok, dur, kind, _ttft) in enumerate(sorted_recs):
        mt = model_totals.get(model)
        if mt is None:
            model_totals[model] = [inp, cch, out_tok, 1]
        else:
            mt[0] += inp
            mt[1] += cch
            mt[2] += out_tok
            mt[3] += 1
        m_i = local_m_idx.get(model)
        if m_i is None:
            m_i = len(local_models)
            local_m_idx[model] = m_i
            local_models.append(model)
        if dur > 0.0:
            spd_cnt += 1
            v_out += out_tok
            v_dur += dur
        _update_single_ctx_counter(
            ctx_s, model_peaks, seq=seq, ts=ts, m_i=m_i, p_ctx=inp + cch, tot=inp + cch + out_tok, kind=kind
        )
    raw = (ctx_s[0], ctx_s[1], ctx_s[2], ctx_s[3], ctx_s[4], ctx_s[5], ctx_s[6], ctx_s[7], ctx_s[8], ctx_s[9], spd_cnt, v_out, v_dur)
    return model_totals, local_models, model_peaks, raw


def _compute_record_context_metrics(
    sorted_recs: list[tuple[int, str, int, int, int, float, int, float]],
    ctx_limit: int,
    raw_compactions: int,
    model_ctx_limits: dict[str, int] | None,
) -> tuple[dict[str, list[int]], int, int, float, tuple[int, int, int, int, int, int, int, int, float]]:
    model_totals, local_models, model_peaks, raw = _accumulate_context_counters(sorted_recs)
    l_reg_ts, l_reg_seq, l_reg_ctx, l_reg_model, reg_peak, l_comp_ts, l_comp_seq, comp_peak, cc_cnt, comp_tok, spd_cnt, v_out, v_dur = raw
    h_reg, j_comp, cur_ctx, peak_ctx, all_peak, eff_comp, eff_lim, best_pct = finalize_single_conv_ctx_metrics(
        ctx_limit=ctx_limit,
        raw_compactions=raw_compactions,
        model_ctx_limits=model_ctx_limits,
        models=local_models,
        latest_reg_ts=l_reg_ts,
        latest_reg_seq=l_reg_seq,
        latest_reg_ctx=l_reg_ctx,
        latest_reg_model=l_reg_model,
        reg_peak_ctx=reg_peak,
        latest_comp_ts=l_comp_ts,
        latest_comp_seq=l_comp_seq,
        comp_peak_ctx=comp_peak,
        cc_rec_count=cc_cnt,
        model_peaks=model_peaks,
    )
    ctx_tuple = (h_reg, j_comp, cur_ctx, peak_ctx, all_peak, eff_comp, min(comp_tok, _MAX_SQLITE_INT64), eff_lim, best_pct)
    return model_totals, spd_cnt, v_out, v_dur, ctx_tuple


def _hash_conv_content(
    ext: ExtractedConversation,
    m_limits: dict[str, int] | None,
    trunc_first: str | None,
    eff_len: int,
    sorted_recs: list[tuple[int, str, int, int, int, float, int, float]],
    sorted_tools: list[tuple[int, str, str, float, int, int, int, int]],
) -> str:
    blob = json.dumps(
        [
            ext.user_msgs, ext.ctx_limit, ext.compactions,
            sorted(m_limits.items()) if m_limits else None,
            trunc_first, eff_len, sorted_recs, sorted_tools,
        ],
        ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:24]


def summarize_extracted_conv(ext: ExtractedConversation, valid_upper: int) -> ConvSummary:
    """Compute lightweight per-conversation summary & canonical content hash in one pass."""
    sorted_recs = _filter_and_sort_records(ext.raw_records, valid_upper)
    model_totals, spd_cnt, v_out, v_dur, ctx_t = _compute_record_context_metrics(
        sorted_recs, ext.ctx_limit, ext.compactions, ext.model_ctx_limits
    )
    sorted_tools, tool_totals, extra_tool_models = _filter_and_sort_tools(ext.raw_tools, valid_upper, model_totals)
    trunc_first, computed_len = _truncate_first_user_for_cache(ext.first_user_content)
    eff_len = max(computed_len, int(getattr(ext, "first_user_clean_len", 0) or 0))
    m_limits = dict(ext.model_ctx_limits) if ext.model_ctx_limits else None
    content_hash = _hash_conv_content(ext, m_limits, trunc_first, eff_len, sorted_recs, sorted_tools)
    return ConvSummary(
        ext.source_kind, ext.user_msgs, trunc_first, eff_len, ext.first_user_checked,
        ext.ctx_limit, ext.compactions, m_limits, len(sorted_recs), len(sorted_tools),
        sorted_recs[0][0] if sorted_recs else 0, sorted_recs[-1][0] if sorted_recs else 0,
        ctx_t[0], ctx_t[1], ctx_t[2], ctx_t[3], ctx_t[4], ctx_t[5], ctx_t[6], ctx_t[7], ctx_t[8],
        model_totals, extra_tool_models, tool_totals, spd_cnt, v_out, v_dur, content_hash,
    )


def encode_conv_summary(summary: ConvSummary) -> str:
    return json.dumps(list(summary), ensure_ascii=False, separators=(",", ":"))


def decode_conv_summary(raw: str) -> ConvSummary | None:
    try:
        arr = json.loads(raw)
        if not isinstance(arr, list) or len(arr) != len(ConvSummary._fields):
            return None
        arr[22] = tuple(arr[22]) if arr[22] else ()
        return ConvSummary(*arr)
    except (ValueError, TypeError):
        return None


def compute_incremental_data_version(
    conv_dicts: list[dict[str, Any]],
    summaries_by_id: dict[str, ConvSummary],
    root_str: str,
) -> str:
    """Compute fast deterministic 24-hex content digest over assembled headers + per-conv hashes."""
    rows: list[list[Any]] = []
    for cv in sorted(conv_dicts, key=lambda item: str(item.get("id") or "")):
        cid = str(cv.get("id") or "")
        sm = summaries_by_id.get(cid)
        rows.append([
            cid, cv.get("title", ""), cv.get("workspace", ""), cv.get("workspace_path", ""),
            cv.get("parent", ""), cv.get("agent", ""), cv.get("user_msgs", 0),
            cv.get("first_ts", 0), cv.get("last_ts", 0), cv.get("ctx_limit", 0),
            cv.get("compactions", 0), sm.content_hash if sm is not None else "",
        ])
    blob = json.dumps([root_str, rows], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:24]


def fallback_metadata_content_hash(metadata: dict[str, dict[str, Any]]) -> str:
    """Deterministic digest over merged conversation metadata when ingest helper is unavailable."""
    items = sorted(metadata.items())
    blob = json.dumps(items, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:24]
