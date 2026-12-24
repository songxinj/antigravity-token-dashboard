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
    record_rows: list[tuple[int, int, int, int, int, str, int, int, int, float, int]]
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
    except (TypeError, ValueError):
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
    except (TypeError, ValueError):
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
        except (TypeError, ValueError):
            rk = KIND_REGULAR
        kind = rk if rk in (KIND_COMPACTION, KIND_BROWSER_SUBAGENT) else KIND_REGULAR
    else:
        kind = KIND_COMPACTION if (cc_model_idx >= 0 and m_idx == cc_model_idx) else KIND_REGULAR
    return int(ts_f), c_idx, m_idx, inp, cch, out, dur, kind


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
    min_valid_ts = MIN_VALID_EPOCH_SEC
    max_int64 = _MAX_SQLITE_INT64
    isfinite = math.isfinite

    model_total_tokens = [0] * n_models
    model_total_reqs = [0] * n_models
    ws_agg: dict[str, list[Any]] = {}

    latest_reg_ts = [-1] * n_convs
    latest_reg_seq = [-1] * n_convs
    latest_reg_ctx = [0] * n_convs
    latest_reg_model = [-1] * n_convs
    reg_peak_ctx = [0] * n_convs

    latest_comp_ts = [-1] * n_convs
    latest_comp_seq = [-1] * n_convs
    comp_peak_ctx = [0] * n_convs
    cc_rec_count = [0] * n_convs
    compaction_tokens = [0] * n_convs
    conv_model_peaks: list[dict[int, int]] = [{} for _ in range(n_convs)]

    rec_first_ts = [0] * n_convs
    rec_last_ts = [0] * n_convs
    min_ts: int | None = None
    max_ts: int | None = None

    record_rows: list[tuple[int, int, int, int, int, str, int, int, int, float, int]] = []
    append_rec = record_rows.append
    seq = 0

    # Hot path: inline exact `type(...) is int/float` checks to avoid ~150k helper calls per sync.
    for rec in records_raw:
        if not isinstance(rec, (list, tuple)) or len(rec) < 7:
            continue
        r0, r1, r2, v3, v4, v5, v6 = rec[0], rec[1], rec[2], rec[3], rec[4], rec[5], rec[6]
        rlen = len(rec)
        if (
            type(r0) is int
            and type(r1) is int
            and type(r2) is int
            and type(v3) is int
            and type(v4) is int
            and type(v5) is int
            and type(v6) in (int, float)
            and (rlen < 8 or type(rec[7]) is int)
        ):
            if r0 < min_valid_ts or r0 > valid_upper or r1 < 0 or r1 >= n_convs or r2 < 0 or r2 >= n_models:
                continue
            ts, c_idx, m_idx = r0, r1, r2
            inp = v3 if 0 <= v3 <= max_int64 else _safe_sqlite_int(v3)
            cch = v4 if 0 <= v4 <= max_int64 else _safe_sqlite_int(v4)
            out = v5 if 0 <= v5 <= max_int64 else _safe_sqlite_int(v5)
            dur = (float(v6) if v6 > 0 else 0.0) if type(v6) is int else (v6 if (isfinite(v6) and v6 > 0.0) else 0.0)
            if rlen >= 8:
                rk = rec[7]
                kind = rk if (rk == KIND_COMPACTION or rk == KIND_BROWSER_SUBAGENT) else KIND_REGULAR
            else:
                kind = KIND_COMPACTION if (cc_model_idx >= 0 and m_idx == cc_model_idx) else KIND_REGULAR
        else:
            parsed = _parse_slow_record_fields(
                rec, n_convs=n_convs, n_models=n_models, cc_model_idx=cc_model_idx, valid_upper=valid_upper
            )
            if parsed is None:
                continue
            ts, c_idx, m_idx, inp, cch, out, dur, kind = parsed

        ws = conv_ws[c_idx]
        tot = inp + cch + out
        append_rec((seq, ts, c_idx, root_of[c_idx], m_idx, ws, inp, cch, out, dur, kind))

        if min_ts is None or ts < min_ts:
            min_ts = ts
        if max_ts is None or ts > max_ts:
            max_ts = ts
        if rec_first_ts[c_idx] == 0 or ts < rec_first_ts[c_idx]:
            rec_first_ts[c_idx] = ts
        if ts > rec_last_ts[c_idx]:
            rec_last_ts[c_idx] = ts

        model_total_tokens[m_idx] += tot
        model_total_reqs[m_idx] += 1
        ws_entry = ws_agg.get(ws)
        if ws_entry is None:
            ws_agg[ws] = ["", 1, 0, tot]
        else:
            ws_entry[1] += 1
            ws_entry[3] += tot

        prompt_ctx = inp + cch
        if kind == KIND_COMPACTION:
            cc_rec_count[c_idx] += 1
            compaction_tokens[c_idx] += tot
            if prompt_ctx > comp_peak_ctx[c_idx]:
                comp_peak_ctx[c_idx] = prompt_ctx
            if ts > latest_comp_ts[c_idx] or (ts == latest_comp_ts[c_idx] and seq > latest_comp_seq[c_idx]):
                latest_comp_ts[c_idx] = ts
                latest_comp_seq[c_idx] = seq
            act_m = latest_reg_model[c_idx]
            peak_key = act_m if act_m >= 0 else -1
            if prompt_ctx > conv_model_peaks[c_idx].get(peak_key, 0):
                conv_model_peaks[c_idx][peak_key] = prompt_ctx
        elif kind != KIND_BROWSER_SUBAGENT:
            if prompt_ctx > reg_peak_ctx[c_idx]:
                reg_peak_ctx[c_idx] = prompt_ctx
            if prompt_ctx > conv_model_peaks[c_idx].get(m_idx, 0):
                conv_model_peaks[c_idx][m_idx] = prompt_ctx
            if ts > latest_reg_ts[c_idx] or (ts == latest_reg_ts[c_idx] and seq > latest_reg_seq[c_idx]):
                latest_reg_ts[c_idx] = ts
                latest_reg_seq[c_idx] = seq
                latest_reg_ctx[c_idx] = prompt_ctx
                latest_reg_model[c_idx] = m_idx
        seq += 1

    return _RecordAggState(
        record_rows=record_rows,
        model_total_tokens=model_total_tokens,
        model_total_reqs=model_total_reqs,
        ws_agg=ws_agg,
        latest_reg_ts=latest_reg_ts,
        latest_reg_seq=latest_reg_seq,
        latest_reg_ctx=latest_reg_ctx,
        latest_reg_model=latest_reg_model,
        reg_peak_ctx=reg_peak_ctx,
        latest_comp_ts=latest_comp_ts,
        latest_comp_seq=latest_comp_seq,
        comp_peak_ctx=comp_peak_ctx,
        cc_rec_count=cc_rec_count,
        compaction_tokens=compaction_tokens,
        rec_first_ts=rec_first_ts,
        rec_last_ts=rec_last_ts,
        conv_model_peaks=conv_model_peaks,
        min_ts=min_ts,
        max_ts=max_ts,
    )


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
            pct = (pk / m_lim) * 100.0
            if pct > best_pct:
                best_pct = pct
    if best_pct <= 0.0 and all_peak > 0:
        best_pct = (all_peak / eff_limit) * 100.0
    return eff_limit, best_pct


def _compute_conv_context_stats(
    convs_raw: list[dict[str, Any]],
    rec_state: _RecordAggState,
    models: list[str] | None = None,
) -> _ConvContextState:
    """Compute D1/D2/D7 context occupancy, peaks, per-model max_ctx_pct, and compactions."""
    n_convs = len(convs_raw)
    model_names = models or []
    has_regular = [0] * n_convs
    just_compacted = [0] * n_convs
    cur_ctx = [0] * n_convs
    all_peak_ctx = [0] * n_convs
    peak_ctx = [0] * n_convs
    compactions = [0] * n_convs
    eff_ctx_limit = [0] * n_convs
    max_ctx_pct = [-1.0] * n_convs

    for i, cv in enumerate(convs_raw):
        h_reg = 1 if rec_state.latest_reg_seq[i] >= 0 else 0
        has_regular[i] = h_reg
        j_comp = 1 if (
            rec_state.latest_comp_seq[i] >= 0
            and (
                h_reg == 0
                or rec_state.latest_comp_ts[i] > rec_state.latest_reg_ts[i]
                or (
                    rec_state.latest_comp_ts[i] == rec_state.latest_reg_ts[i]
                    and rec_state.latest_comp_seq[i] > rec_state.latest_reg_seq[i]
                )
            )
        ) else 0
        just_compacted[i] = j_comp
        cur_ctx[i] = min(rec_state.latest_reg_ctx[i], _MAX_SQLITE_INT64) if (j_comp == 0 and h_reg == 1) else 0
        ap = min(max(rec_state.reg_peak_ctx[i], rec_state.comp_peak_ctx[i]), _MAX_SQLITE_INT64)
        all_peak_ctx[i] = ap
        peak_ctx[i] = min(rec_state.reg_peak_ctx[i], _MAX_SQLITE_INT64) if rec_state.reg_peak_ctx[i] > 0 else ap
        raw_comp = _safe_sqlite_int(cv.get("compactions"))
        compactions[i] = max(raw_comp, rec_state.cc_rec_count[i])
        eff_lim, best_pct = _resolve_conv_ctx_metrics(
            cv, model_names, rec_state.latest_reg_model[i], rec_state.conv_model_peaks[i], ap
        )
        eff_ctx_limit[i] = eff_lim
        max_ctx_pct[i] = best_pct

    return _ConvContextState(
        has_regular=has_regular,
        just_compacted=just_compacted,
        cur_ctx=cur_ctx,
        all_peak_ctx=all_peak_ctx,
        peak_ctx=peak_ctx,
        compactions=compactions,
        eff_ctx_limit=eff_ctx_limit,
        max_ctx_pct=max_ctx_pct,
    )
