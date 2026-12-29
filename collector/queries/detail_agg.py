"""Record aggregation, subagent rollup, and context metrics helpers for conversation detail."""

from __future__ import annotations

from typing import Any
from zoneinfo import ZoneInfo

from collector.queries.filters import _calc_percentile
from collector.queries.time_math import _format_short_md_hm

_CONV_DETAIL_COLS: tuple[str, ...] = (
    "idx", "id", "title", "workspace", "workspace_path", "parent", "agent",
    "user_msgs", "first_ts", "last_ts", "ctx_limit", "compactions",
    "is_subagent", "root_idx", "root_id", "depth", "descendant_count",
    "cur_ctx", "peak_ctx", "just_compacted", "compaction_tokens", "sub_max_peak_ctx",
    "orphan", "parent_idx", "has_regular", "all_peak_ctx", "total_user_msgs",
)
_DESC_DETAIL_COLS: tuple[str, ...] = (
    "idx", "id", "title", "agent", "depth", "cur_ctx", "peak_ctx", "ctx_limit",
    "compactions", "just_compacted", "compaction_tokens", "has_regular", "all_peak_ctx", "last_ts",
)
_CONV_DETAIL_SQL = ", ".join(_CONV_DETAIL_COLS)
_DESC_DETAIL_SQL = ", ".join(_DESC_DETAIL_COLS)
_DC = {col: i for i, col in enumerate(_DESC_DETAIL_COLS)}


def _ctx_pct(cur_ctx: int, ctx_limit: int, just_compacted: bool, has_regular: bool) -> float | None:
    if just_compacted or not has_regular or ctx_limit <= 0:
        return None
    return (cur_ctx / ctx_limit) * 100.0


def _max_ctx_pct(peak_ctx: int, all_peak_ctx: int, ctx_limit: int) -> float | None:
    if ctx_limit <= 0:
        return None
    pk = max(peak_ctx, all_peak_ctx)
    return (pk / ctx_limit) * 100.0 if pk > 0 else None


def _resolve_max_ctx_pct(
    stored_pct: float | None,
    peak_ctx: int,
    all_peak_ctx: int,
    ctx_limit: int,
) -> float | None:
    if stored_pct is not None:
        if stored_pct < 0.0:
            return None
        return stored_pct if stored_pct > 0.0 else None
    return _max_ctx_pct(peak_ctx, all_peak_ctx, ctx_limit)


def _summarize_ttft_list(vals: list[float] | None) -> dict[str, Any]:
    if not vals:
        return {"ttft_samples": 0, "p50_ttft_s": None, "p90_ttft_s": None, "avg_ttft_s": None}
    ordered = sorted(vals)
    n = len(ordered)
    return {
        "ttft_samples": n,
        "p50_ttft_s": _calc_percentile(ordered, 0.5),
        "p90_ttft_s": _calc_percentile(ordered, 0.9),
        "avg_ttft_s": sum(ordered) / n,
    }


def _pick_subagent_main_model(models_map: dict[int, Any]) -> int:
    best_idx = -1
    best_key: tuple[int, int, int] | None = None
    for m_k, raw_v in models_map.items():
        tot, reqs = raw_v if isinstance(raw_v, (list, tuple)) else (int(raw_v), 0)
        key = (tot, reqs, -m_k)
        if best_key is None or key > best_key:
            best_key, best_idx = key, m_k
    return best_idx


def _build_detail_subagents(
    desc_rows: list[tuple[Any, ...]],
    per_sub: dict[int, dict[str, Any]],
    model_names: dict[int, str],
    total_tok: int,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for dr in desc_rows:
        s_idx = dr[_DC["idx"]]
        sb = per_sub.get(s_idx)
        if sb is None:
            continue
        best_m_idx = _pick_subagent_main_model(sb["models"])
        s_cur, s_peak, s_lim = int(dr[_DC["cur_ctx"]]), int(dr[_DC["peak_ctx"]]), int(dr[_DC["ctx_limit"]])
        s_comp, s_just, s_comp_tok = int(dr[_DC["compactions"]]), bool(dr[_DC["just_compacted"]]), int(dr[_DC["compaction_tokens"]])
        s_hreg, s_all_peak = bool(dr[_DC["has_regular"]]), int(dr[_DC["all_peak_ctx"]])
        s_stored_pct = float(dr[len(_DESC_DETAIL_COLS)]) if len(dr) > len(_DESC_DETAIL_COLS) and dr[len(_DESC_DETAIL_COLS)] is not None else None
        out.append(
            {
                "conv_idx": s_idx, "id": dr[_DC["id"]], "title": dr[_DC["title"]] or "(未命名子代理)",
                "agent": dr[_DC["agent"]] or "", "depth": dr[_DC["depth"]],
                "main_model_idx": best_m_idx,
                "main_model": model_names.get(best_m_idx, "unknown") if best_m_idx >= 0 else "unknown",
                "requests": sb["requests"], "input": sb["input"], "cache_read": sb["cache_read"],
                "output": sb["output"], "total": sb["total"],
                "share": (sb["total"] / total_tok) if total_tok > 0 else 0.0,
                "cur_ctx": s_cur, "peak_ctx": s_peak, "all_peak_ctx": s_all_peak,
                "has_regular": s_hreg, "ctx_limit": s_lim,
                "ctx_pct": _ctx_pct(s_cur, s_lim, s_just, s_hreg),
                "max_ctx_pct": _resolve_max_ctx_pct(s_stored_pct, s_peak, s_all_peak, s_lim),
                "compactions": s_comp, "compaction_tokens": s_comp_tok,
                "just_compacted": s_just, "last_ts": sb["last_ts"],
                **_summarize_ttft_list(sb.get("ttfts")),
            }
        )
    out.sort(key=lambda s: (-s["total"], s["conv_idx"]))
    return out


def _accumulate_sub_and_model(
    per_sub: dict[int, dict[str, Any]],
    per_model: dict[int, list[Any]],
    *,
    rc_idx: int,
    c_idx: int,
    effective_rollup: bool,
    ts: int,
    m_idx: int,
    inp: int,
    cch: int,
    out: int,
    tot: int,
    ttft_val: float | None = None,
) -> None:
    if rc_idx != c_idx and effective_rollup:
        sb = per_sub.get(rc_idx)
        if sb is None:
            sb = {"requests": 0, "input": 0, "cache_read": 0, "output": 0, "total": 0, "last_ts": ts, "models": {}, "ttfts": []}
            per_sub[rc_idx] = sb
        sb["requests"] += 1
        sb["input"] += inp
        sb["cache_read"] += cch
        sb["output"] += out
        sb["total"] += tot
        sb["last_ts"] = max(sb["last_ts"], ts)
        mv = sb["models"].get(m_idx)
        sb["models"][m_idx] = [tot, 1] if mv is None else [mv[0] + tot, mv[1] + 1]
        if ttft_val is not None:
            sb["ttfts"].append(ttft_val)

    pm = per_model.get(m_idx)
    if pm is None:
        per_model[m_idx] = [1, inp, cch, out, tot, [ttft_val] if ttft_val is not None else []]
    else:
        pm[0] += 1
        pm[1] += inp
        pm[2] += cch
        pm[3] += out
        pm[4] += tot
        if ttft_val is not None:
            pm[5].append(ttft_val)


def _finalize_detail_stats(
    totals: tuple[int, int, int, int, int, int, int, int, int, int, float],
    speeds_list: list[float],
    ttfts_list: list[float] | None = None,
) -> dict[str, Any]:
    total_reqs, main_reqs, total_inp, total_cch, total_out, total_tok, main_tot, rec_min_ts, rec_max_ts, valid_out_sum, valid_dur_sum = totals
    non_out = total_inp + total_cch
    speeds_list.sort()
    return {
        "requests": total_reqs, "main_requests": main_reqs, "sub_requests": total_reqs - main_reqs,
        "input": total_inp, "cache_read": total_cch, "output": total_out, "total": total_tok,
        "main_total": main_tot, "sub_total": total_tok - main_tot,
        "cache_rate": (total_cch / non_out) if non_out > 0 else 0.0,
        "weighted_speed": (valid_out_sum / valid_dur_sum) if valid_dur_sum > 0.0 else None,
        "p50_speed": _calc_percentile(speeds_list, 0.5), "speed_samples": len(speeds_list),
        **_summarize_ttft_list(ttfts_list),
        "first_ts": rec_min_ts, "last_ts": rec_max_ts,
    }


def _extract_detail_ttft(dur: float, out: int, raw_ttft: Any) -> float | None:
    if dur > 0.0 and out > 0 and raw_ttft is not None and raw_ttft > 0.0 and raw_ttft <= dur + 0.005:
        return float(raw_ttft)
    return None


def _aggregate_detail_records(
    rec_rows: list[tuple[Any, ...]],
    c_idx: int,
    effective_rollup: bool,
    has_subs: bool,
    tz: int,
    tz_info: ZoneInfo | None = None,
) -> tuple[dict[str, Any], dict[int, list[Any]], dict[int, dict[str, Any]], dict[str, Any]]:
    total_reqs = main_reqs = total_inp = total_cch = total_out = total_tok = main_tot = valid_out_sum = rec_min_ts = rec_max_ts = 0
    valid_dur_sum = 0.0
    speeds_list: list[float] = []
    ttfts_list: list[float] = []
    per_model: dict[int, list[Any]] = {}
    per_sub: dict[int, dict[str, Any]] = {}
    tl_labels, tl_tokens, tl_speeds, tl_durs, tl_kinds, tl_ttfts = [], [], [], [], [], []

    for j, row in enumerate(rec_rows):
        _, ts, rc_idx, m_idx, inp, cch, out, dur, kind = row[:9]
        tot = inp + cch + out
        total_reqs, total_inp, total_cch, total_out, total_tok = total_reqs + 1, total_inp + inp, total_cch + cch, total_out + out, total_tok + tot
        rec_min_ts = ts if (rec_min_ts == 0 or ts < rec_min_ts) else rec_min_ts
        rec_max_ts = max(rec_max_ts, ts)
        if rc_idx == c_idx:
            main_reqs, main_tot = main_reqs + 1, main_tot + tot
        ttft_val = _extract_detail_ttft(dur, out, row[9] if len(row) > 9 else None)
        if ttft_val is not None:
            ttfts_list.append(ttft_val)
        _accumulate_sub_and_model(
            per_sub, per_model, rc_idx=rc_idx, c_idx=c_idx, effective_rollup=effective_rollup,
            ts=ts, m_idx=m_idx, inp=inp, cch=cch, out=out, tot=tot, ttft_val=ttft_val,
        )
        tl_labels.append(f"#{j + 1} {_format_short_md_hm(ts, tz, tz_info)}" + (" · 子代理" if (has_subs and rc_idx != c_idx) else ""))
        tl_tokens.append(tot)
        tl_kinds.append(kind)
        tl_ttfts.append(ttft_val)
        spd = (out / dur) if dur > 0.0 else None
        tl_speeds.append(spd)
        tl_durs.append(dur if spd is not None else 0.0)
        if spd is not None:
            speeds_list.append(spd)
            valid_out_sum, valid_dur_sum = valid_out_sum + out, valid_dur_sum + dur

    totals = (total_reqs, main_reqs, total_inp, total_cch, total_out, total_tok, main_tot, rec_min_ts, rec_max_ts, valid_out_sum, valid_dur_sum)
    stats = _finalize_detail_stats(totals, speeds_list, ttfts_list)
    timeline = {"count": len(tl_tokens), "labels": tl_labels, "tokens": tl_tokens, "speeds": tl_speeds, "durations": tl_durs, "kinds": tl_kinds, "ttfts": tl_ttfts}
    return stats, per_model, per_sub, timeline


def _build_context_block(
    cv: dict[str, Any],
    desc_rows: list[tuple[Any, ...]],
    has_subs: bool,
) -> dict[str, Any]:
    sub_comp = sum(dr[_DC["compactions"]] for dr in desc_rows) if has_subs else 0
    sub_comp_tok = sum(dr[_DC["compaction_tokens"]] for dr in desc_rows) if has_subs else 0
    sub_max_ctx_pct: float | None = None
    if has_subs:
        for dr in desc_rows:
            s_pct = _ctx_pct(int(dr[_DC["cur_ctx"]]), int(dr[_DC["ctx_limit"]]), bool(dr[_DC["just_compacted"]]), bool(dr[_DC["has_regular"]]))
            if s_pct is not None and (sub_max_ctx_pct is None or s_pct > sub_max_ctx_pct):
                sub_max_ctx_pct = s_pct

    c_cur, c_peak, c_all_peak = int(cv["cur_ctx"]), int(cv["peak_ctx"]), int(cv["all_peak_ctx"])
    c_lim, c_just, c_hreg = int(cv["ctx_limit"]), bool(cv["just_compacted"]), bool(cv["has_regular"])
    return {
        "cur_ctx": c_cur, "peak_ctx": c_peak, "all_peak_ctx": c_all_peak,
        "has_regular": c_hreg, "ctx_limit": c_lim,
        "ctx_pct": _ctx_pct(c_cur, c_lim, c_just, c_hreg),
        "max_ctx_pct": _resolve_max_ctx_pct(cv["max_ctx_pct"], c_peak, c_all_peak, c_lim),
        "just_compacted": c_just, "main_compactions": cv["compactions"],
        "sub_compactions": sub_comp, "total_compactions": cv["compactions"] + sub_comp,
        "compaction_tokens": cv["compaction_tokens"] + sub_comp_tok,
        "sub_max_peak_ctx": cv["sub_max_peak_ctx"] if has_subs else 0,
        "sub_max_ctx_pct": sub_max_ctx_pct,
    }
