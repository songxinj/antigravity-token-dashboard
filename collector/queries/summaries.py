"""Overview section summary builders: models, heatmap insights, and speed percentiles."""

from __future__ import annotations

from bisect import bisect_left
from typing import Any

from collector.queries.filters import (
    HEAT_PERIODS,
    WEEKDAY_LABELS,
    _calc_percentile,
    _js_round,
)
from collector.queries.time_math import (
    _build_week_keys,
    _diff_natural_days,
    _get_monday_key,
)

_SPEED_BIN_EDGES: tuple[float, ...] = (10.0, 25.0, 50.0, 75.0, 100.0, 150.0, 200.0, 300.0)


def _compute_speed_histogram(sorted_speeds: list[float]) -> list[int]:
    """Compute 9-bin speed histogram in O(log N) from an already-sorted list (exact IEEE-754 parity)."""
    bins = [0] * 9
    if not sorted_speeds:
        return bins
    prev_i = 0
    for bi, edge in enumerate(_SPEED_BIN_EDGES):
        idx = bisect_left(sorted_speeds, edge, prev_i)
        bins[bi] = idx - prev_i
        prev_i = idx
    bins[8] = len(sorted_speeds) - prev_i
    return bins


def _build_models_summary(
    model_names: list[str],
    m_reqs: list[int],
    m_inp: list[int],
    m_cch: list[int],
    m_out: list[int],
    m_tot: list[int],
    m_speeds: list[list[float]],
    m_valid_out: list[int],
    m_valid_dur: list[float],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m_idx, tot in enumerate(m_tot):
        reqs = m_reqs[m_idx]
        if tot <= 0 and reqs <= 0:
            continue
        inp, cch, o_tok = m_inp[m_idx], m_cch[m_idx], m_out[m_idx]
        non_out = inp + cch
        spd_list = m_speeds[m_idx]
        spd_samples = len(spd_list)
        w_spd = p50_spd = p90_spd = None
        if spd_samples > 0:
            spd_list.sort()
            p50_spd = _calc_percentile(spd_list, 0.5)
            p90_spd = _calc_percentile(spd_list, 0.9)
            dur_s = m_valid_dur[m_idx]
            w_spd = (m_valid_out[m_idx] / dur_s) if dur_s > 0.0 else None
        out.append(
            {
                "model_idx": m_idx,
                "name": model_names[m_idx] if m_idx < len(model_names) else "unknown",
                "requests": reqs,
                "input": inp,
                "cache_read": cch,
                "output": o_tok,
                "total": tot,
                "cache_rate": (cch / non_out) if non_out > 0 else None,
                "avg_per_req": _js_round(tot / reqs) if reqs > 0 else 0,
                "speed_samples": spd_samples,
                "weighted_speed": w_spd,
                "p50_speed": p50_spd,
                "p90_speed": p90_spd,
            }
        )
    out.sort(key=lambda x: (-x["total"], -x["requests"], x["model_idx"]))
    return out


def _build_heatmap_summary(
    heat: list[list[int]],
    req_matrix: list[list[int]] | None = None,
    *,
    scope: str = "follow",
    active_days: int = 0,
    min_day: str = "",
    max_day: str = "",
    is_single_day: bool = False,
    single_day_date: str = "",
) -> dict[str, Any]:
    heat_total = max_cell_val = max_cell_wd = max_cell_hr = 0
    wd_sums = [0] * 7
    hr_sums = [0] * 24
    for w, row_h in enumerate(heat):
        for h, v in enumerate(row_h):
            heat_total += v
            wd_sums[w] += v
            hr_sums[h] += v
            if v > max_cell_val:
                max_cell_val, max_cell_wd, max_cell_hr = v, w, h

    reqs = req_matrix if req_matrix is not None else [[0] * 24 for _ in range(7)]
    req_total = sum(sum(r) for r in reqs)
    busiest_wd = max(range(7), key=lambda wi: wd_sums[wi])
    peak_hr_sum = max(range(24), key=lambda hi: hr_sums[hi])

    best_band_idx, best_band_val = 0, -1
    bands: list[dict[str, Any]] = []
    for pi, (b_name, b_range, b_start, b_end) in enumerate(HEAT_PERIODS):
        b_sum = sum(hr_sums[b_start : b_end + 1])
        if b_sum > best_band_val:
            best_band_val, best_band_idx = b_sum, pi
        bands.append(
            {
                "name": b_name,
                "range": b_range,
                "total": b_sum,
                "share": (b_sum / heat_total) if heat_total > 0 else 0.0,
                "is_dominant": False,
            }
        )
    if heat_total > 0 and bands:
        bands[best_band_idx]["is_dominant"] = True

    cell_wd_label = WEEKDAY_LABELS[max_cell_wd] if heat_total > 0 else ""
    return {
        "matrix": heat,
        "req_matrix": reqs,
        "req_total": req_total,
        "scope": scope,
        "active_days": active_days,
        "min_day": min_day,
        "max_day": max_day,
        "is_single_day": bool(is_single_day),
        "single_day_date": single_day_date if is_single_day else "",
        "max_val": max_cell_val,
        "total": heat_total,
        "peak_day": max_cell_wd,
        "peak_hour": peak_hr_sum,
        "peak_val": max_cell_val,
        "max_cell_day": max_cell_wd,
        "max_cell_hour": max_cell_hr,
        "max_cell_day_label": cell_wd_label,
        "busiest_day": busiest_wd,
        "busiest_day_total": wd_sums[busiest_wd],
        "peak_day_label": cell_wd_label,
        "busiest_day_label": WEEKDAY_LABELS[busiest_wd] if heat_total > 0 else "",
        "peak_hour_total": hr_sums[peak_hr_sum],
        "bands": bands,
    }


def _push_speed_percentiles(
    arr: list[float] | None,
    p50_arr: list[float | None],
    p90_arr: list[float | None],
) -> None:
    if not arr:
        p50_arr.append(None)
        p90_arr.append(None)
        return
    arr.sort()
    p50_arr.append(_calc_percentile(arr, 0.5))
    p90_arr.append(_calc_percentile(arr, 0.9))


def _build_intraday_speed_trend(
    intraday: dict[str, Any],
    single_day_date: str,
    valid_samples: int,
) -> dict[str, Any]:
    spd_mode = intraday["mode"]
    b_min = int(intraday["bucket_min"])
    if spd_mode == "rolling24h":
        spd_sub = f"近 24 小时按小时统计 P50 与 P90（{intraday['range_str']}，tok/s）"
    elif spd_mode == "today" and b_min < 60:
        spd_sub = f"按每 {b_min} 分钟统计 P50 与 P90（{single_day_date} {intraday['range_str']}，tok/s）"
    elif spd_mode == "today":
        spd_sub = f"按本地小时统计 P50 与 P90（{single_day_date} {intraday['range_str']}，tok/s）"
    else:
        spd_sub = f"按本地小时统计 P50 与 P90（{single_day_date or '单日'}，tok/s）"

    spd_labels: list[str] = []
    spd_tip: list[str] | None = None
    p50_arr: list[float | None] = []
    p90_arr: list[float | None] = []
    if valid_samples > 0:
        spd_labels = list(intraday["labels"])
        if intraday["tooltip_labels"] != intraday["labels"]:
            spd_tip = list(intraday["tooltip_labels"])
        for sp_bucket in intraday["speeds"]:
            _push_speed_percentiles(sp_bucket, p50_arr, p90_arr)
    return {"mode": spd_mode, "subtitle": spd_sub, "labels": spd_labels, "tooltip_labels": spd_tip, "p50": p50_arr, "p90": p90_arr}


def _build_multiday_speed_trend(
    daily_keys: list[str],
    daily_speed_map: dict[str, list[float]],
    valid_samples: int,
    default_mode: str,
) -> dict[str, Any]:
    spd_mode = default_mode
    spd_sub = "P50 与 P90 输出速度（tok/s）"
    spd_labels: list[str] = []
    p50_arr: list[float | None] = []
    p90_arr: list[float | None] = []
    if daily_keys and valid_samples > 0:
        axis_start, axis_end = daily_keys[0], daily_keys[-1]
        span_days = _diff_natural_days(axis_start, axis_end)
        cross_year = axis_start[:4] != axis_end[:4]
        if span_days > 60:
            spd_mode = "weekly"
            spd_sub = f"跨度 {span_days} 天 · 按自然周聚合 P50 / P90（tok/s）"
            wk_speeds: dict[str, list[float]] = {}
            for dk, s_arr in daily_speed_map.items():
                wk_speeds.setdefault(_get_monday_key(dk), []).extend(s_arr)
            for wk in _build_week_keys(axis_start, axis_end):
                spd_labels.append((wk if cross_year else wk[5:]) + " 周")
                _push_speed_percentiles(wk_speeds.get(wk), p50_arr, p90_arr)
        else:
            spd_mode = "daily"
            spd_sub = f"按本地自然日统计 P50 / P90（共 {len(daily_keys)} 天，tok/s）"
            for dk in daily_keys:
                spd_labels.append(dk if cross_year else dk[5:])
                _push_speed_percentiles(daily_speed_map.get(dk), p50_arr, p90_arr)
    return {
        "mode": spd_mode,
        "subtitle": spd_sub,
        "labels": spd_labels,
        "tooltip_labels": None,
        "p50": p50_arr,
        "p90": p90_arr,
    }


def _build_speed_summary(
    req_count: int,
    valid_speeds: list[float],
    valid_out_sum: int,
    valid_dur_sum: float,
    speed_bins: list[int] | None,
    intraday: dict[str, Any] | None,
    single_day_date: str,
    daily_keys: list[str],
    daily_speed_map: dict[str, list[float]],
    default_mode: str,
) -> dict[str, Any]:
    valid_samples = len(valid_speeds)
    valid_speeds.sort()
    histogram = speed_bins if speed_bins is not None else _compute_speed_histogram(valid_speeds)
    trend_obj = (
        _build_intraday_speed_trend(intraday, single_day_date, valid_samples)
        if intraday is not None
        else _build_multiday_speed_trend(daily_keys, daily_speed_map, valid_samples, default_mode)
    )

    return {
        "valid_samples": valid_samples,
        "total_requests": req_count,
        "coverage": ((valid_samples / req_count) * 100.0) if req_count > 0 else 0.0,
        "valid_output": valid_out_sum,
        "total_dur_s": valid_dur_sum,
        "weighted_speed": (valid_out_sum / valid_dur_sum) if valid_dur_sum > 0.0 else None,
        "p50_speed": _calc_percentile(valid_speeds, 0.5),
        "p90_speed": _calc_percentile(valid_speeds, 0.9),
        "avg_dur_s": (valid_dur_sum / valid_samples) if valid_samples > 0 else None,
        "histogram": histogram,
        "trend": trend_obj,
    }
