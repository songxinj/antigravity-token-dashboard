"""Daily/weekly timeline axis builders, KPI sparklines, and stacked/cumulative token trends."""

from __future__ import annotations

from typing import Any

from collector.queries.filters import _calc_percentile, _js_round
from collector.queries.intraday_timelines import (
    _build_rolling_24h_timeline,
    _build_today_timeline,
    _new_slot,
)
from collector.queries.time_math import (
    _build_week_keys,
    _diff_natural_days,
    _enumerate_natural_days,
    _get_monday_key,
)


def _build_daily_timeline_keys(
    daily_map: dict[str, list[Any]],
    min_hit_day: str,
    max_hit_day: str,
    start_day: str,
    end_day: str,
) -> list[str]:
    """Exact port of assets/app/timelines.js buildDailyTimeline."""
    if not min_hit_day or not max_hit_day:
        return []
    eff_start, eff_end = start_day, end_day
    if eff_start and eff_end and eff_start > eff_end:
        eff_start, eff_end = eff_end, eff_start

    range_start, range_end = "", ""
    if eff_start and eff_end:
        range_start = eff_start if eff_start < min_hit_day else min_hit_day
        range_end = eff_end if eff_end > max_hit_day else max_hit_day
    elif eff_start:
        range_start = eff_start if eff_start <= max_hit_day else min_hit_day
        range_end = max_hit_day
    elif eff_end:
        range_start = min_hit_day
        range_end = eff_end if eff_end >= min_hit_day else max_hit_day

    if range_start and range_end:
        filter_span = _diff_natural_days(range_start, range_end)
        if 1 <= filter_span <= 730:
            return _enumerate_natural_days(range_start, filter_span)

    span = _diff_natural_days(min_hit_day, max_hit_day)
    return sorted(daily_map.keys()) if span > 730 else _enumerate_natural_days(min_hit_day, span)


def _append_sparkline_slot(cols: dict[str, list[Any]], sl: list[Any] | None) -> None:
    if sl is None:
        for k in ("total", "input", "cache_read", "output", "requests", "convs"):
            cols[k].append(0)
        cols["cache_rate"].append(None)
        cols["avg_per_req"].append(None)
        return
    s_inp, s_cch, s_out, s_tot, s_req, s_roots = sl
    denom = s_inp + s_cch
    cols["total"].append(s_tot)
    cols["input"].append(s_inp)
    cols["cache_read"].append(s_cch)
    cols["output"].append(s_out)
    cols["requests"].append(s_req)
    cols["convs"].append(s_roots if isinstance(s_roots, int) else len(s_roots))
    cols["cache_rate"].append(round((s_cch / denom) * 100.0, 1) if denom > 0 else None)
    cols["avg_per_req"].append(_js_round(s_tot / s_req) if s_req > 0 else None)


def _bucket_median(vals: list[float] | None) -> float | None:
    if not vals:
        return None
    vals.sort()
    return _calc_percentile(vals, 0.5)


def _build_sparklines(
    intraday: dict[str, Any] | None,
    req_count: int,
    daily_keys: list[str],
    daily_map: dict[str, list[Any]],
    daily_speed_map: dict[str, list[float]] | None = None,
    daily_ttft_map: dict[str, list[float]] | None = None,
) -> dict[str, Any]:
    cols: dict[str, list[Any]] = {
        "labels": [], "tooltip_labels": [], "total": [], "requests": [], "convs": [],
        "cache_rate": [], "input": [], "cache_read": [], "output": [], "avg_per_req": [],
        "speed": [], "ttft": [],
    }
    if intraday is not None and req_count > 0:
        cols["labels"] = list(intraday["labels"])
        cols["tooltip_labels"] = list(intraday["tooltip_labels"])
        spd_buckets = intraday.get("speeds") or []
        ttft_buckets = intraday.get("ttfts") or []
        for idx, sl in enumerate(intraday["slots"]):
            _append_sparkline_slot(cols, sl)
            cols["speed"].append(_bucket_median(spd_buckets[idx]) if idx < len(spd_buckets) else None)
            cols["ttft"].append(_bucket_median(ttft_buckets[idx]) if idx < len(ttft_buckets) else None)
    elif intraday is None and daily_keys:
        cols["labels"] = list(daily_keys)
        cols["tooltip_labels"] = list(daily_keys)
        sp_map = daily_speed_map or {}
        tf_map = daily_ttft_map or {}
        for dk in daily_keys:
            _append_sparkline_slot(cols, daily_map.get(dk))
            cols["speed"].append(_bucket_median(sp_map.get(dk)))
            cols["ttft"].append(_bucket_median(tf_map.get(dk)))
    return cols


def _build_intraday_token_trend(
    intraday: dict[str, Any],
    req_count: int,
    single_day_date: str,
) -> dict[str, Any]:
    mode = intraday["mode"]
    step_min = int(intraday["bucket_min"])
    if mode == "rolling24h":
        sub = f"近 24 小时按小时堆叠展示（{intraday['range_str']}）"
        cum_sub = f"近 24 小时累计 Token 曲线（{intraday['range_str']}）"
    elif mode == "today" and step_min < 60:
        sub = f"按每 {step_min} 分钟堆叠展示输入、缓存读取与输出（{single_day_date} {intraday['range_str']}）"
        cum_sub = f"按每 {step_min} 分钟累计 Token 曲线（{single_day_date} {intraday['range_str']}）"
    elif mode == "today":
        sub = f"按本地小时堆叠展示输入、缓存读取与输出（{single_day_date} {intraday['range_str']}）"
        cum_sub = f"按本地小时累计 Token 曲线（{single_day_date} {intraday['range_str']}）"
    else:
        lbl_day = single_day_date or "单日"
        sub = f"按本地小时堆叠展示输入、缓存读取与输出（{lbl_day}）"
        cum_sub = f"按本地小时累计 Token 曲线（{lbl_day}）"

    labels: list[str] = []
    tooltip_labels: list[str] | None = None
    inp_arr: list[int] = []
    cch_arr: list[int] = []
    out_arr: list[int] = []
    cum_arr: list[int] = []
    if req_count > 0:
        labels = list(intraday["labels"])
        if intraday["tooltip_labels"] != intraday["labels"]:
            tooltip_labels = list(intraday["tooltip_labels"])
        running = 0
        for sl in intraday["slots"]:
            inp_arr.append(sl[0])
            cch_arr.append(sl[1])
            out_arr.append(sl[2])
            running += sl[3]
            cum_arr.append(running)
    return {
        "mode": mode, "step_min": step_min, "subtitle": sub, "cum_subtitle": cum_sub,
        "labels": labels, "tooltip_labels": tooltip_labels, "input": inp_arr,
        "cache_read": cch_arr, "output": out_arr, "cumulative": cum_arr,
    }


def _aggregate_weekly_token_map(daily_map: dict[str, list[Any]]) -> dict[str, list[int]]:
    week_map: dict[str, list[int]] = {}
    for dk, dv in daily_map.items():
        wk = _get_monday_key(dk)
        cur = week_map.get(wk)
        if cur is None:
            week_map[wk] = [dv[0], dv[1], dv[2]]
        else:
            cur[0] += dv[0]
            cur[1] += dv[1]
            cur[2] += dv[2]
    return week_map


def _fill_multiday_token_series(
    keys: list[str],
    series_map: dict[str, list[Any]],
    *,
    cross_year: bool,
    suffix: str,
) -> tuple[list[str], list[int], list[int], list[int], list[int]]:
    labels, inp_arr, cch_arr, out_arr, cum_arr = [], [], [], [], []
    running = 0
    for k in keys:
        vals = series_map.get(k)
        di, dc, do = (vals[0], vals[1], vals[2]) if vals else (0, 0, 0)
        labels.append((k if cross_year else k[5:]) + suffix)
        inp_arr.append(di)
        cch_arr.append(dc)
        out_arr.append(do)
        running += di + dc + do
        cum_arr.append(running)
    return labels, inp_arr, cch_arr, out_arr, cum_arr


def _build_token_trend(
    intraday: dict[str, Any] | None,
    req_count: int,
    single_day_date: str,
    daily_keys: list[str],
    daily_map: dict[str, list[Any]],
) -> dict[str, Any]:
    if intraday is not None:
        return _build_intraday_token_trend(intraday, req_count, single_day_date)

    mode, step_min = "daily", 1440
    sub = "按本地自然日堆叠展示输入、缓存读取与输出"
    cum_sub = "按本地自然日累计 Token 曲线"
    labels: list[str] = []
    inp_arr: list[int] = []
    cch_arr: list[int] = []
    out_arr: list[int] = []
    cum_arr: list[int] = []

    if daily_keys:
        axis_start, axis_end = daily_keys[0], daily_keys[-1]
        span_days = _diff_natural_days(axis_start, axis_end)
        cross_year = axis_start[:4] != axis_end[:4]
        if span_days > 120:
            mode, step_min = "weekly", 10080
            sub = f"跨度 {span_days} 天，自动按自然周聚合"
            cum_sub = f"跨度 {span_days} 天，按自然周累计 Token 曲线"
            labels, inp_arr, cch_arr, out_arr, cum_arr = _fill_multiday_token_series(
                _build_week_keys(axis_start, axis_end), _aggregate_weekly_token_map(daily_map),
                cross_year=cross_year, suffix=" 周",
            )
        else:
            sub = f"按本地自然日堆叠展示输入、缓存读取与输出（共 {len(daily_keys)} 天）"
            cum_sub = f"按本地自然日累计 Token 曲线（共 {len(daily_keys)} 天）"
            labels, inp_arr, cch_arr, out_arr, cum_arr = _fill_multiday_token_series(
                daily_keys, daily_map, cross_year=cross_year, suffix="",
            )

    return {
        "mode": mode, "step_min": step_min, "subtitle": sub, "cum_subtitle": cum_sub,
        "labels": labels, "tooltip_labels": None, "input": inp_arr,
        "cache_read": cch_arr, "output": out_arr, "cumulative": cum_arr,
    }


__all__ = [
    "_build_daily_timeline_keys",
    "_build_rolling_24h_timeline",
    "_build_sparklines",
    "_build_today_timeline",
    "_build_token_trend",
    "_new_slot",
]
