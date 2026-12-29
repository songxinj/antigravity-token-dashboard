"""Single-pass SQLite record aggregation and per-model D1/D2/D7 context occupancy calculation."""

from __future__ import annotations

import math
from typing import Any, NamedTuple

from collector.core.constants import (
    KIND_BROWSER_SUBAGENT,
    KIND_COMPACTION,
    KIND_REGULAR,
    MIN_VALID_EPOCH_SEC,
)
from collector.core.model_norm import infer_model_ctx_limit
from collector.core.records import is_valid_record_ts, safe_nonneg_int

_MAX_SQLITE_INT64 = (1 << 63) - 1


class _RecordAggState(NamedTuple):
    record_rows: list[tuple[int, int, int, int, int, str, int, int, int, float, int, float]]
    model_total_tokens: list[int]
    model_total_reqs: list[int]
    ws_agg: dict[str, list[Any]]
    latest_reg_ts: list[int]
    latest_reg_seq: list[int]
    latest_reg_ctx: list[int]
    latest_reg_model: list[int]
    reg_peak_ctx: list[int]
    latest_comp_ts: list[int]
    latest_comp_seq: list[int]
    comp_peak_ctx: list[int]
    cc_rec_count: list[int]
    compaction_tokens: list[int]
    rec_first_ts: list[int]
    rec_last_ts: list[int]
    conv_model_peaks: list[dict[int, int]]
    min_ts: int | None
    max_ts: int | None


class _ConvContextState(NamedTuple):
    has_regular: list[int]
    just_compacted: list[int]
    cur_ctx: list[int]
    all_peak_ctx: list[int]
    peak_ctx: list[int]
    compactions: list[int]
    eff_ctx_limit: list[int]
    max_ctx_pct: list[float]


def _safe_sqlite_int(val: Any) -> int:
    n = safe_nonneg_int(val)
    return n if n <= _MAX_SQLITE_INT64 else _MAX_SQLITE_INT64


def _sanitize_duration(raw_dur: Any) -> float:
    try:
        val = float(raw_dur)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return val if (math.isfinite(val) and val > 0.0) else 0.0


def _parse_slow_record_fields(
    rec: Any,
    *,
    n_convs: int,
    n_models: int,
    cc_model_idx: int,
    valid_upper: int,
) -> tuple[int, int, int, int, int, int, float, int] | None:
    """Fallback parser for non-canonical record element types outside the int/float fast path."""
    try:
        ts_f = float(rec[0])
        c_idx, m_idx = int(rec[1]), int(rec[2])
    except (TypeError, ValueError, OverflowError):
        return None
    if not is_valid_record_ts(ts_f, max_ts=valid_upper):
        return None
    if c_idx < 0 or c_idx >= n_convs or m_idx < 0 or m_idx >= n_models:
        return None
    inp = _safe_sqlite_int(rec[3])
    cch = _safe_sqlite_int(rec[4])
    out = _safe_sqlite_int(rec[5])
    dur = _sanitize_duration(rec[6])
    if len(rec) >= 8 and rec[7] is not None:
        try:
            rk = int(rec[7])
        except (TypeError, ValueError, OverflowError):
            rk = KIND_REGULAR
        kind = rk if rk in (KIND_COMPACTION, KIND_BROWSER_SUBAGENT) else KIND_REGULAR
    else:
        kind = KIND_COMPACTION if (cc_model_idx >= 0 and m_idx == cc_model_idx) else KIND_REGULAR
    return int(ts_f), c_idx, m_idx, inp, cch, out, dur, kind


def _parse_record_entry(
    rec: Any,
    *,
    n_convs: int,
    n_models: int,
    cc_model_idx: int,
    valid_upper: int,
) -> tuple[int, int, int, int, int, int, float, int] | None:
    if not isinstance(rec, (list, tuple)) or len(rec) < 7:
        return None
    r0, r1, r2, v3, v4, v5, v6 = rec[0], rec[1], rec[2], rec[3], rec[4], rec[5], rec[6]
    rlen = len(rec)
    # Hot path: inline exact `type(...) is int/float` checks to avoid slow conversions on canonical records.
    if (
        type(r0) is int and type(r1) is int and type(r2) is int
        and type(v3) is int and type(v4) is int and type(v5) is int
        and type(v6) in (int, float) and (rlen < 8 or type(rec[7]) is int)
    ):
        if r0 < MIN_VALID_EPOCH_SEC or r0 > valid_upper or not (0 <= r1 < n_convs and 0 <= r2 < n_models):
            return None
        inp = v3 if 0 <= v3 <= _MAX_SQLITE_INT64 else _safe_sqlite_int(v3)
        cch = v4 if 0 <= v4 <= _MAX_SQLITE_INT64 else _safe_sqlite_int(v4)
        out = v5 if 0 <= v5 <= _MAX_SQLITE_INT64 else _safe_sqlite_int(v5)
        dur = (
            (float(v6) if 0 < v6 <= _MAX_SQLITE_INT64 else _sanitize_duration(v6))
            if type(v6) is int
            else (v6 if (math.isfinite(v6) and v6 > 0.0) else 0.0)
        )
        if rlen >= 8:
            rk = rec[7]
            kind = rk if (rk == KIND_COMPACTION or rk == KIND_BROWSER_SUBAGENT) else KIND_REGULAR
        else:
            kind = KIND_COMPACTION if (cc_model_idx >= 0 and r2 == cc_model_idx) else KIND_REGULAR
        return r0, r1, r2, inp, cch, out, dur, kind
    return _parse_slow_record_fields(
        rec, n_convs=n_convs, n_models=n_models, cc_model_idx=cc_model_idx, valid_upper=valid_upper
    )


def _init_record_agg_state(n_convs: int, n_models: int) -> _RecordAggState:
    return _RecordAggState(
        record_rows=[],
        model_total_tokens=[0] * n_models,
        model_total_reqs=[0] * n_models,
        ws_agg={},
        latest_reg_ts=[-1] * n_convs,
        latest_reg_seq=[-1] * n_convs,
        latest_reg_ctx=[0] * n_convs,
        latest_reg_model=[-1] * n_convs,
        reg_peak_ctx=[0] * n_convs,
        latest_comp_ts=[-1] * n_convs,
        latest_comp_seq=[-1] * n_convs,
        comp_peak_ctx=[0] * n_convs,
        cc_rec_count=[0] * n_convs,
        compaction_tokens=[0] * n_convs,
        rec_first_ts=[0] * n_convs,
        rec_last_ts=[0] * n_convs,
        conv_model_peaks=[{} for _ in range(n_convs)],
        min_ts=None,
        max_ts=None,
    )


def _update_conv_ctx_counters(
    state: _RecordAggState,
    c_idx: int,
    m_idx: int,
    ts: int,
    seq: int,
    prompt_ctx: int,
    tot: int,
    kind: int,
) -> None:
    if kind == KIND_COMPACTION:
        state.cc_rec_count[c_idx] += 1
        state.compaction_tokens[c_idx] += tot
        if prompt_ctx > state.comp_peak_ctx[c_idx]:
            state.comp_peak_ctx[c_idx] = prompt_ctx
        if ts > state.latest_comp_ts[c_idx] or (ts == state.latest_comp_ts[c_idx] and seq > state.latest_comp_seq[c_idx]):
            state.latest_comp_ts[c_idx] = ts
            state.latest_comp_seq[c_idx] = seq
        peak_key = state.latest_reg_model[c_idx] if state.latest_reg_model[c_idx] >= 0 else -1
        if prompt_ctx > state.conv_model_peaks[c_idx].get(peak_key, 0):
            state.conv_model_peaks[c_idx][peak_key] = prompt_ctx
        return
    if kind == KIND_BROWSER_SUBAGENT:
        return
    if prompt_ctx > state.reg_peak_ctx[c_idx]:
        state.reg_peak_ctx[c_idx] = prompt_ctx
    if prompt_ctx > state.conv_model_peaks[c_idx].get(m_idx, 0):
        state.conv_model_peaks[c_idx][m_idx] = prompt_ctx
    if ts > state.latest_reg_ts[c_idx] or (ts == state.latest_reg_ts[c_idx] and seq > state.latest_reg_seq[c_idx]):
        state.latest_reg_ts[c_idx] = ts
        state.latest_reg_seq[c_idx] = seq
        state.latest_reg_ctx[c_idx] = prompt_ctx
        state.latest_reg_model[c_idx] = m_idx


def _aggregate_records(
    records_raw: list[Any],
    *,
    n_convs: int,
    n_models: int,
    cc_model_idx: int,
    root_of: list[int],
    conv_ws: list[str],
    valid_upper: int,
) -> _RecordAggState:
    """Single-pass validation & aggregation of payload records into SQLite rows and context counters."""
    st = _init_record_agg_state(n_convs, n_models)
    min_ts: int | None = None
    max_ts: int | None = None
    append_rec = st.record_rows.append
    seq = 0
    for rec in records_raw:
        parsed = _parse_record_entry(
            rec, n_convs=n_convs, n_models=n_models, cc_model_idx=cc_model_idx, valid_upper=valid_upper
        )
        if parsed is None:
            continue
        ts, c_idx, m_idx, inp, cch, out, dur, kind = parsed
        ws = conv_ws[c_idx]
        tot = inp + cch + out
        ttft = _sanitize_duration(rec[8]) if len(rec) > 8 else 0.0
        append_rec((seq, ts, c_idx, root_of[c_idx], m_idx, ws, inp, cch, out, dur, kind, ttft))
        min_ts = ts if (min_ts is None or ts < min_ts) else min_ts
        max_ts = ts if (max_ts is None or ts > max_ts) else max_ts
        if st.rec_first_ts[c_idx] == 0 or ts < st.rec_first_ts[c_idx]:
            st.rec_first_ts[c_idx] = ts
        if ts > st.rec_last_ts[c_idx]:
            st.rec_last_ts[c_idx] = ts
        st.model_total_tokens[m_idx] += tot
        st.model_total_reqs[m_idx] += 1
        ws_entry = st.ws_agg.get(ws)
        if ws_entry is None:
            st.ws_agg[ws] = ["", 1, 0, tot]
        else:
            ws_entry[1] += 1
            ws_entry[3] += tot
        _update_conv_ctx_counters(st, c_idx, m_idx, ts, seq, inp + cch, tot, kind)
        seq += 1
    return st._replace(min_ts=min_ts, max_ts=max_ts)


def _resolve_conv_ctx_metrics(
    cv: dict[str, Any],
    models: list[str],
    latest_m_idx: int,
    model_peaks: dict[int, int],
    all_peak: int,
) -> tuple[int, float]:
    """Compute `(eff_ctx_limit, max_ctx_pct)` accounting for mid-conversation model switches."""
    base_limit = _safe_sqlite_int(cv.get("ctx_limit"))
    raw_map = cv.get("model_ctx_limits")
    explicit_map = raw_map if isinstance(raw_map, dict) and raw_map else None
    if base_limit <= 0 and explicit_map is None:
        return 0, -1.0

    ref_infer = infer_model_ctx_limit(models[latest_m_idx]) if 0 <= latest_m_idx < len(models) else 0

    def _limit_for_model(m_idx: int) -> int:
        if 0 <= m_idx < len(models):
            m_name = models[m_idx]
            if explicit_map is not None:
                mapped = _safe_sqlite_int(explicit_map.get(m_name))
                if mapped > 0:
                    return mapped
            m_infer = infer_model_ctx_limit(m_name)
            if base_limit > 0 and (m_idx == latest_m_idx or m_infer <= 0 or m_infer == ref_infer):
                return base_limit
            if m_infer > 0:
                return m_infer
        return base_limit

    eff_limit = _limit_for_model(latest_m_idx) if latest_m_idx >= 0 else base_limit
    if eff_limit <= 0:
        return 0, -1.0
    if all_peak <= 0:
        return eff_limit, 0.0
    if len(model_peaks) <= 1 and explicit_map is None:
        return eff_limit, (all_peak / eff_limit) * 100.0

    best_pct = 0.0
    for m_idx, pk in model_peaks.items():
        if pk <= 0:
            continue
        m_lim = max(_limit_for_model(m_idx), pk) if explicit_map is None and m_idx != latest_m_idx else _limit_for_model(m_idx)
        if m_lim > 0:
            best_pct = max(best_pct, (pk / m_lim) * 100.0)
    if best_pct <= 0.0 and all_peak > 0:
        best_pct = (all_peak / eff_limit) * 100.0
    return eff_limit, best_pct


def finalize_single_conv_ctx_metrics(
    *,
    ctx_limit: Any,
    raw_compactions: Any,
    model_ctx_limits: dict[str, int] | None,
    models: list[str],
    latest_reg_ts: int,
    latest_reg_seq: int,
    latest_reg_ctx: int,
    latest_reg_model: int,
    reg_peak_ctx: int,
    latest_comp_ts: int,
    latest_comp_seq: int,
    comp_peak_ctx: int,
    cc_rec_count: int,
    model_peaks: dict[int, int],
) -> tuple[int, int, int, int, int, int, int, float]:
    """Single canonical D1/D2/D7 context occupancy & compaction state machine shared by full & incremental paths."""
    h_reg = 1 if latest_reg_seq >= 0 else 0
    j_comp = 1 if (
        latest_comp_seq >= 0
        and (
            h_reg == 0
            or latest_comp_ts > latest_reg_ts
            or (latest_comp_ts == latest_reg_ts and latest_comp_seq > latest_reg_seq)
        )
    ) else 0
    cur_ctx = min(latest_reg_ctx, _MAX_SQLITE_INT64) if (j_comp == 0 and h_reg == 1) else 0
    all_peak = min(max(reg_peak_ctx, comp_peak_ctx), _MAX_SQLITE_INT64)
    peak_ctx = min(reg_peak_ctx, _MAX_SQLITE_INT64) if reg_peak_ctx > 0 else all_peak
    eff_comp = max(_safe_sqlite_int(raw_compactions), cc_rec_count)
    eff_lim, best_pct = _resolve_conv_ctx_metrics(
        {"ctx_limit": ctx_limit, "model_ctx_limits": model_ctx_limits},
        models, latest_reg_model, model_peaks, all_peak,
    )
    return h_reg, j_comp, cur_ctx, peak_ctx, all_peak, eff_comp, eff_lim, best_pct


def _compute_conv_context_stats(
    convs_raw: list[dict[str, Any]],
    rec_state: _RecordAggState,
    models: list[str] | None = None,
) -> _ConvContextState:
    """Compute D1/D2/D7 context occupancy, peaks, per-model max_ctx_pct, and compactions."""
    n_convs = len(convs_raw)
    model_names = models or []
    has_regular, just_compacted, cur_ctx = [0] * n_convs, [0] * n_convs, [0] * n_convs
    all_peak_ctx, peak_ctx, compactions = [0] * n_convs, [0] * n_convs, [0] * n_convs
    eff_ctx_limit, max_ctx_pct = [0] * n_convs, [-1.0] * n_convs

    for i, cv in enumerate(convs_raw):
        raw_map = cv.get("model_ctx_limits")
        h_reg, j_comp, c_ctx, pk_ctx, ap, e_comp, e_lim, b_pct = finalize_single_conv_ctx_metrics(
            ctx_limit=cv.get("ctx_limit"),
            raw_compactions=cv.get("compactions"),
            model_ctx_limits=raw_map if isinstance(raw_map, dict) else None,
            models=model_names,
            latest_reg_ts=rec_state.latest_reg_ts[i],
            latest_reg_seq=rec_state.latest_reg_seq[i],
            latest_reg_ctx=rec_state.latest_reg_ctx[i],
            latest_reg_model=rec_state.latest_reg_model[i],
            reg_peak_ctx=rec_state.reg_peak_ctx[i],
            latest_comp_ts=rec_state.latest_comp_ts[i],
            latest_comp_seq=rec_state.latest_comp_seq[i],
            comp_peak_ctx=rec_state.comp_peak_ctx[i],
            cc_rec_count=rec_state.cc_rec_count[i],
            model_peaks=rec_state.conv_model_peaks[i],
        )
        has_regular[i], just_compacted[i], cur_ctx[i] = h_reg, j_comp, c_ctx
        peak_ctx[i], all_peak_ctx[i], compactions[i] = pk_ctx, ap, e_comp
        eff_ctx_limit[i], max_ctx_pct[i] = e_lim, b_pct

    return _ConvContextState(
        has_regular=has_regular, just_compacted=just_compacted, cur_ctx=cur_ctx,
        all_peak_ctx=all_peak_ctx, peak_ctx=peak_ctx, compactions=compactions,
        eff_ctx_limit=eff_ctx_limit, max_ctx_pct=max_ctx_pct,
    )
