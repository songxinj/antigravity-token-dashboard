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
    _day_num_to_iso,
    _diff_natural_days,
    _format_short_md_hm,
    _get_monday_key,
    _local_day_num,
)

_SPEED_BIN_EDGES: tuple[float, ...] = (10.0, 25.0, 50.0, 75.0, 100.0, 150.0, 200.0, 300.0)
_TTFT_BIN_EDGES: tuple[float, ...] = (1.0, 2.0, 5.0, 10.0, 20.0)


def _compute_histogram_bins(sorted_vals: list[float], edges: tuple[float, ...]) -> list[int]:
    """Compute fixed-edge histogram counts in O(log N) from an already-sorted list."""
    bins = [0] * (len(edges) + 1)
    if not sorted_vals:
        return bins
    prev_i = 0
    for bi, edge in enumerate(edges):
        idx = bisect_left(sorted_vals, edge, prev_i)
        bins[bi] = idx - prev_i
        prev_i = idx
    bins[len(edges)] = len(sorted_vals) - prev_i
    return bins


def _compute_speed_histogram(sorted_speeds: list[float]) -> list[int]:
    """Compute 9-bin speed histogram in O(log N) from an already-sorted list (exact IEEE-754 parity)."""
    return _compute_histogram_bins(sorted_speeds, _SPEED_BIN_EDGES)


def _compute_ttft_histogram(sorted_ttfts: list[float]) -> list[int]:
    """Compute 6-bin TTFT histogram (`<1s, 1-2s, 2-5s, 5-10s, 10-20s, 20s+`) in O(log N)."""
    return _compute_histogram_bins(sorted_ttfts, _TTFT_BIN_EDGES)


def _summarize_model_speed_ttft(
    spd_list: list[float],
    valid_out: int,
    valid_dur: float,
    ttft_list: list[float] | None,
) -> dict[str, Any]:
    spd_samples = len(spd_list)
    w_spd = p50_spd = p90_spd = None
    if spd_samples > 0:
        spd_list.sort()
        p50_spd = _calc_percentile(spd_list, 0.5)
        p90_spd = _calc_percentile(spd_list, 0.9)
        w_spd = (valid_out / valid_dur) if valid_dur > 0.0 else None
    ttft_samples = len(ttft_list) if ttft_list else 0
    p50_ttft = p90_ttft = avg_ttft = None
    if ttft_list:
        ttft_list.sort()
        p50_ttft = _calc_percentile(ttft_list, 0.5)
        p90_ttft = _calc_percentile(ttft_list, 0.9)
        avg_ttft = sum(ttft_list) / ttft_samples
    return {
        "speed_samples": spd_samples, "weighted_speed": w_spd, "p50_speed": p50_spd, "p90_speed": p90_spd,
        "ttft_samples": ttft_samples, "p50_ttft_s": p50_ttft, "p90_ttft_s": p90_ttft, "avg_ttft_s": avg_ttft,
    }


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
    m_ttfts: list[list[float]] | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m_idx, tot in enumerate(m_tot):
        reqs = m_reqs[m_idx]
        if tot <= 0 and reqs <= 0:
            continue
        inp, cch, o_tok = m_inp[m_idx], m_cch[m_idx], m_out[m_idx]
        non_out = inp + cch
        ttft_list = m_ttfts[m_idx] if (m_ttfts is not None and m_idx < len(m_ttfts)) else None
        out.append(
            {
                "model_idx": m_idx,
                "name": model_names[m_idx] if m_idx < len(model_names) else "unknown",
                "requests": reqs, "input": inp, "cache_read": cch, "output": o_tok, "total": tot,
                "cache_rate": (cch / non_out) if non_out > 0 else None,
                "avg_per_req": _js_round(tot / reqs) if reqs > 0 else 0,
                **_summarize_model_speed_ttft(m_speeds[m_idx], m_valid_out[m_idx], m_valid_dur[m_idx], ttft_list),
            }
        )
    out.sort(key=lambda x: (-x["total"], -x["requests"], x["model_idx"]))
    return out


def _build_heatmap_bands(hr_sums: list[int], heat_total: int) -> list[dict[str, Any]]:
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
    return bands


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
    wd_sums, hr_sums = [0] * 7, [0] * 24
    for w, row_h in enumerate(heat):
        for h, v in enumerate(row_h):
            heat_total += v
            wd_sums[w] += v
            hr_sums[h] += v
            if v > max_cell_val:
                max_cell_val, max_cell_wd, max_cell_hr = v, w, h

    reqs = req_matrix if req_matrix is not None else [[0] * 24 for _ in range(7)]
    busiest_wd = max(range(7), key=lambda wi: wd_sums[wi])
    peak_hr_sum = max(range(24), key=lambda hi: hr_sums[hi])
    cell_wd_label = WEEKDAY_LABELS[max_cell_wd] if heat_total > 0 else ""
    return {
        "matrix": heat, "req_matrix": reqs, "req_total": sum(sum(r) for r in reqs),
        "scope": scope, "active_days": active_days, "min_day": min_day, "max_day": max_day,
        "is_single_day": bool(is_single_day), "single_day_date": single_day_date if is_single_day else "",
        "max_val": max_cell_val, "total": heat_total, "peak_day": max_cell_wd, "peak_hour": peak_hr_sum,
        "peak_val": max_cell_val, "max_cell_day": max_cell_wd, "max_cell_hour": max_cell_hr,
        "max_cell_day_label": cell_wd_label, "busiest_day": busiest_wd,
        "busiest_day_total": wd_sums[busiest_wd], "peak_day_label": cell_wd_label,
        "busiest_day_label": WEEKDAY_LABELS[busiest_wd] if heat_total > 0 else "",
        "peak_hour_total": hr_sums[peak_hr_sum], "bands": _build_heatmap_bands(hr_sums, heat_total),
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


def _build_intraday_percentile_trend(
    intraday: dict[str, Any],
    single_day_date: str,
    valid_samples: int,
    *,
    bucket_key: str,
    unit: str,
) -> dict[str, Any]:
    mode = intraday["mode"]
    b_min = int(intraday["bucket_min"])
    if mode == "rolling24h":
        sub = f"近 24 小时按小时统计中位数与 P90（{intraday['range_str']}，{unit}）"
    elif mode == "today" and b_min < 60:
        sub = f"按每 {b_min} 分钟统计中位数与 P90（{single_day_date} {intraday['range_str']}，{unit}）"
    elif mode == "today":
        sub = f"按本地小时统计中位数与 P90（{single_day_date} {intraday['range_str']}，{unit}）"
    else:
        sub = f"按本地小时统计中位数与 P90（{single_day_date or '单日'}，{unit}）"

    labels: list[str] = []
    tip: list[str] | None = None
    p50_arr: list[float | None] = []
    p90_arr: list[float | None] = []
    if valid_samples > 0:
        labels = list(intraday["labels"])
        if intraday["tooltip_labels"] != intraday["labels"]:
            tip = list(intraday["tooltip_labels"])
        for bucket in intraday.get(bucket_key) or []:
            _push_speed_percentiles(bucket, p50_arr, p90_arr)
    return {"mode": mode, "subtitle": sub, "labels": labels, "tooltip_labels": tip, "p50": p50_arr, "p90": p90_arr}


def _build_multiday_percentile_trend(
    daily_keys: list[str],
    daily_map: dict[str, list[float]],
    valid_samples: int,
    default_mode: str,
    *,
    default_sub: str,
    unit: str,
) -> dict[str, Any]:
    mode = default_mode
    sub = default_sub
    labels: list[str] = []
    tip: list[str] | None = None
    p50_arr: list[float | None] = []
    p90_arr: list[float | None] = []
    if daily_keys and valid_samples > 0:
        axis_start, axis_end = daily_keys[0], daily_keys[-1]
        span_days = _diff_natural_days(axis_start, axis_end)
        cross_year = axis_start[:4] != axis_end[:4]
        if span_days > 60:
            mode = "weekly"
            sub = f"跨度 {span_days} 天 · 按自然周聚合中位数 / P90（{unit}）"
            wk_vals: dict[str, list[float]] = {}
            for dk, arr in daily_map.items():
                wk_vals.setdefault(_get_monday_key(dk), []).extend(arr)
            for wk in _build_week_keys(axis_start, axis_end):
                labels.append((wk if cross_year else wk[5:]) + " 周")
                _push_speed_percentiles(wk_vals.get(wk), p50_arr, p90_arr)
        else:
            mode = "daily"
            sub = f"按本地自然日统计中位数 / P90（共 {len(daily_keys)} 天，{unit}）"
            tip = list(daily_keys)
            for dk in daily_keys:
                labels.append(dk if cross_year else dk[5:])
                _push_speed_percentiles(daily_map.get(dk), p50_arr, p90_arr)
    return {
        "mode": mode,
        "subtitle": sub,
        "labels": labels,
        "tooltip_labels": tip,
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
        _build_intraday_percentile_trend(intraday, single_day_date, valid_samples, bucket_key="speeds", unit="tok/s")
        if intraday is not None
        else _build_multiday_percentile_trend(
            daily_keys, daily_speed_map, valid_samples, default_mode,
            default_sub="中位数与 P90 输出速度（tok/s）", unit="tok/s",
        )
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


def _build_ttft_summary(
    valid_ttfts: list[float],
    intraday: dict[str, Any] | None,
    daily_keys: list[str],
    daily_ttft_map: dict[str, list[float]],
    *,
    single_day_date: str = "",
    default_mode: str = "daily",
) -> dict[str, Any]:
    """Summarize TTFT percentiles, mean, 6-bin histogram, and P50/P90 trend mirroring `speed.trend`."""
    samples = sorted(valid_ttfts)
    n_samples = len(samples)
    valid_sum = float(sum(samples)) if n_samples > 0 else 0.0
    trend_obj = (
        _build_intraday_percentile_trend(intraday, single_day_date, n_samples, bucket_key="ttfts", unit="s")
        if intraday is not None
        else _build_multiday_percentile_trend(
            daily_keys, daily_ttft_map, n_samples, default_mode,
            default_sub="中位数与 P90 首 Token 延迟（s）", unit="s",
        )
    )
    return {
        "ttft_samples": n_samples,
        "ttft_p50_s": _calc_percentile(samples, 0.5),
        "ttft_p90_s": _calc_percentile(samples, 0.9),
        "ttft_avg_s": (valid_sum / n_samples) if n_samples > 0 else None,
        "ttft_valid_sum_s": valid_sum,
        "ttft_bins": _compute_ttft_histogram(samples),
        "ttft_trend": trend_obj,
    }


def _ttft_stats(rows: list[tuple[int, float]], tz: int, tz_info: Any) -> dict[str, Any]:
    """Use a fixed time axis across the observed span. Empty intervals are not zero latency."""
    samples = sorted(value for _, value in rows)
    labels: list[str] = []
    medians: list[float | None] = []
    if rows:
        first, last = rows[0][0], rows[-1][0]
        span = last - first
        if span <= 86400:
            step = 600 if span <= 6 * 3600 else 3600
            start = first - first % step
            labels = [_format_short_md_hm(ts, tz, tz_info) for ts in range(start, last + 1, step)]
            indices = ((ts - start) // step for ts, _ in rows)
        else:
            start = _local_day_num(first, tz, tz_info)
            end = _local_day_num(last, tz, tz_info)
            step = max(1, (end - start + 60) // 60)
            labels = [
                _day_num_to_iso(day) if step == 1 else
                f"{_day_num_to_iso(day)} – {_day_num_to_iso(min(day + step - 1, end))}"
                for day in range(start, end + 1, step)
            ]
            indices = ((_local_day_num(ts, tz, tz_info) - start) // step for ts, _ in rows)
        buckets: list[list[float]] = [[] for _ in labels]
        for idx, (_, value) in zip(indices, rows):
            buckets[idx].append(value)
        medians = [_calc_percentile(sorted(bucket), 0.5) for bucket in buckets]
    return {
        "ttft_samples": len(samples),
        "ttft_p50_s": _calc_percentile(samples, 0.5),
        "ttft_p90_s": _calc_percentile(samples, 0.9),
        "ttft_trend": {"labels": labels, "p50": medians},
    }
