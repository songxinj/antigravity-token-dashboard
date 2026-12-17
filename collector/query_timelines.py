"""Timeline builders for intraday (today, rolling 24h), daily/weekly token trend, and sparklines."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from collector.query_common import (
    _build_week_keys,
    _day_num_to_iso,
    _diff_natural_days,
    _enumerate_natural_days,
    _format_short_md_hm,
    _get_monday_key,
    _js_round,
    _local_day_start_epoch,
    _local_next_day_start_epoch,
)
from collector.query_summaries import (  # noqa: F401
    _build_heatmap_summary,
    _build_models_summary,
    _build_speed_summary,
)


def _new_slot() -> list[Any]:
    # Compact positional slot: [input, cache_read, output, total, requests, root_set_or_count]
    return [0, 0, 0, 0, 0, set()]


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
    if span > 730:
        return sorted(daily_map.keys())
    return _enumerate_natural_days(min_hit_day, span)


def _build_today_timeline(
    hits: list[tuple[int, int, int, int, int, int, float | None]],
    today_str: str,
    req_count: int,
    now_ts: int,
    tz_offset: int,
    tz_info: ZoneInfo | None = None,
) -> dict[str, Any]:
    """Exact port of assets/app/timelines.js buildTodayTimeline (DST-safe with ZoneInfo)."""
    day_start = _local_day_start_epoch(today_str, tz_offset, tz_info)
    next_day_start = _local_next_day_start_epoch(today_str, tz_offset, tz_info)
    max_hit_ts = day_start
    for h in hits:
        if h[0] > max_hit_ts:
            max_hit_ts = h[0]

    end_sec = min(next_day_start - 1, max(day_start, now_ts, max_hit_ts))
    elapsed_min = max(1.0, (end_sec - day_start) / 60.0)
    bucket_min = (
        2 if elapsed_min <= 20
        else 5 if elapsed_min <= 60
        else 15 if elapsed_min <= 180
        else 30 if elapsed_min <= 360
        else 60
    )
    bucket_sec = bucket_min * 60
    max_slots = max(1, (next_day_start - 1 - day_start) // bucket_sec + 1)
    count = min(max_slots, max(4 if req_count > 0 else 1, (end_sec - day_start) // bucket_sec + 1))

    tz_off_sec = tz_offset * 60
    labels: list[str] = []
    slots: list[list[Any]] = []
    speeds: list[list[float]] = []
    for s in range(count):
        slot_ts = day_start + s * bucket_sec
        if tz_info is not None:
            dt = datetime.fromtimestamp(slot_ts, tz=tz_info)
            labels.append(f"{dt.hour:02d}:{dt.minute:02d}")
        else:
            rem = (slot_ts - tz_off_sec) % 86400
            labels.append(f"{rem // 3600:02d}:{(rem % 3600) // 60:02d}")
        slots.append(_new_slot())
        speeds.append([])

    for ts, root_idx, inp, cch, out, tot, spd in hits:
        idx = (ts - day_start) // bucket_sec
        if idx < 0:
            idx = 0
        elif idx >= count:
            idx = count - 1
        sl = slots[idx]
        sl[0] += inp
        sl[1] += cch
        sl[2] += out
        sl[3] += tot
        sl[4] += 1
        sl[5].add(root_idx)
        if spd is not None:
            speeds[idx].append(spd)

    return {
        "mode": "today",
        "bucket_min": bucket_min,
        "labels": labels,
        "tooltip_labels": labels,
        "slots": slots,
        "speeds": speeds,
        "active_slots": sum(1 for sl in slots if sl[4] > 0),
        "range_str": f"{labels[0]}–{labels[-1]}",
    }


def _build_rolling_24h_timeline(
    hits: list[tuple[int, int, int, int, int, int, float | None]],
    end_sec: int,
    tz_offset: int,
    tz_info: ZoneInfo | None = None,
    *,
    start_sec_override: int | None = None,
) -> dict[str, Any]:
    """Exact port of assets/app/timelines.js buildRolling24hTimeline (DST-safe clock-hour slots)."""
    safe_end = end_sec if end_sec > 0 else int(time.time())
    start_sec = start_sec_override if start_sec_override is not None else (safe_end - 86399)
    tz_off_sec = tz_offset * 60

    if tz_info is not None:
        start_dt = datetime.fromtimestamp(start_sec, tz=tz_info)
        end_dt = datetime.fromtimestamp(safe_end, tz=tz_info)
        start_hour_utc = int(start_dt.replace(minute=0, second=0, microsecond=0).timestamp())
        end_hour_utc = int(end_dt.replace(minute=0, second=0, microsecond=0).timestamp())
        start_min_str = f"{start_dt.minute:02d}"
        end_min_str = f"{end_dt.minute:02d}"
    else:
        start_local = start_sec - tz_off_sec
        end_local = safe_end - tz_off_sec
        start_hour_utc = (start_local // 3600) * 3600 + tz_off_sec
        end_hour_utc = (end_local // 3600) * 3600 + tz_off_sec
        start_min_str = f"{(start_local % 3600) // 60:02d}"
        end_min_str = f"{(end_local % 3600) // 60:02d}"

    slot_starts: list[int] = []
    axis_labels: list[str] = []
    tooltip_labels: list[str] = []
    slots: list[list[Any]] = []
    speeds: list[list[float]] = []

    for s in range(27):
        epoch = start_hour_utc + s * 3600
        if epoch > end_hour_utc and s > 0:
            break
        slot_starts.append(epoch)
        if tz_info is not None:
            dt = datetime.fromtimestamp(epoch, tz=tz_info)
            mmdd = f"{dt.month:02d}-{dt.day:02d}"
            hr = dt.hour
        else:
            loc = epoch - tz_off_sec
            mmdd = _day_num_to_iso(loc // 86400)[5:]
            hr = (loc // 3600) % 24
        hh = f"{hr:02d}"
        axis_labels.append(mmdd if (hr == 0 and s > 0) else f"{hh}:00")
        tooltip_labels.append(f"{mmdd} {hh}:00")
        slots.append(_new_slot())
        speeds.append([])
        if epoch >= end_hour_utc:
            break

    count = len(slots)
    if count > 0:
        if tz_info is not None:
            first_dt = datetime.fromtimestamp(slot_starts[0], tz=tz_info)
            first_mmdd, first_hh = f"{first_dt.month:02d}-{first_dt.day:02d}", f"{first_dt.hour:02d}"
            last_dt = datetime.fromtimestamp(slot_starts[-1], tz=tz_info)
            last_mmdd, last_hh = f"{last_dt.month:02d}-{last_dt.day:02d}", f"{last_dt.hour:02d}"
        else:
            first_loc = slot_starts[0] - tz_off_sec
            first_mmdd, first_hh = _day_num_to_iso(first_loc // 86400)[5:], f"{(first_loc // 3600) % 24:02d}"
            last_loc = slot_starts[-1] - tz_off_sec
            last_mmdd, last_hh = _day_num_to_iso(last_loc // 86400)[5:], f"{(last_loc // 3600) % 24:02d}"
        tooltip_labels[0] = f"{first_mmdd} {first_hh}:{start_min_str}–{first_hh}:59"
        tooltip_labels[-1] = f"{last_mmdd} {last_hh}:00–{last_hh}:{end_min_str}"

    if hits and count > 0:
        first_start = slot_starts[0]
        last_slot_idx = count - 1
        for ts, root_idx, inp, cch, out, tot, spd in hits:
            idx = (ts - first_start) // 3600
            if idx < 0:
                idx = 0
            elif idx > last_slot_idx:
                idx = last_slot_idx
            while idx < last_slot_idx and ts >= slot_starts[idx + 1]:
                idx += 1
            while idx > 0 and ts < slot_starts[idx]:
                idx -= 1
            sl = slots[idx]
            sl[0] += inp
            sl[1] += cch
            sl[2] += out
            sl[3] += tot
            sl[4] += 1
            sl[5].add(root_idx)
            if spd is not None:
                speeds[idx].append(spd)

    # Drop an empty 0-minute future/boundary tail slot (e.g. xx:59:xx rounded up to (xx+1):00:00).
    if count > 1 and safe_end == slot_starts[-1] and slots[-1][4] == 0:
        slot_starts.pop()
        axis_labels.pop()
        tooltip_labels.pop()
        slots.pop()
        speeds.pop()

    return {
        "mode": "rolling24h",
        "bucket_min": 60,
        "labels": axis_labels,
        "tooltip_labels": tooltip_labels,
        "slots": slots,
        "speeds": speeds,
        "active_slots": sum(1 for sl in slots if sl[4] > 0),
        "range_str": (
            f"{_format_short_md_hm(start_sec, tz_offset, tz_info)} ~ "
            f"{_format_short_md_hm(safe_end, tz_offset, tz_info)}"
        ),
    }


def _build_sparklines(
    intraday: dict[str, Any] | None,
    req_count: int,
    daily_keys: list[str],
    daily_map: dict[str, list[Any]],
) -> dict[str, Any]:
    labels: list[str] = []
    tooltip_labels: list[str] = []
    total: list[int] = []
    requests: list[int] = []
    convs: list[int] = []
    cache_rate: list[float | None] = []
    inp_arr: list[int] = []
    cch_arr: list[int] = []
    out_arr: list[int] = []
    avg_arr: list[int | None] = []

    def _push_slot(sl: list[Any] | None) -> None:
        if sl is None:
            total.append(0)
            inp_arr.append(0)
            cch_arr.append(0)
            out_arr.append(0)
            requests.append(0)
            convs.append(0)
            cache_rate.append(None)
            avg_arr.append(None)
            return
        s_inp, s_cch, s_out, s_tot, s_req, s_roots = sl
        denom = s_inp + s_cch
        total.append(s_tot)
        inp_arr.append(s_inp)
        cch_arr.append(s_cch)
        out_arr.append(s_out)
        requests.append(s_req)
        convs.append(s_roots if isinstance(s_roots, int) else len(s_roots))
        cache_rate.append(round((s_cch / denom) * 100.0, 1) if denom > 0 else None)
        avg_arr.append(_js_round(s_tot / s_req) if s_req > 0 else None)

    if intraday is not None and req_count > 0:
        labels = list(intraday["labels"])
        tooltip_labels = list(intraday["tooltip_labels"])
        for sl in intraday["slots"]:
            _push_slot(sl)
    elif intraday is None and daily_keys:
        labels = list(daily_keys)
        tooltip_labels = list(daily_keys)
        for dk in daily_keys:
            _push_slot(daily_map.get(dk))

    return {
        "labels": labels,
        "tooltip_labels": tooltip_labels,
        "total": total,
        "requests": requests,
        "convs": convs,
        "cache_rate": cache_rate,
        "input": inp_arr,
        "cache_read": cch_arr,
        "output": out_arr,
        "avg_per_req": avg_arr,
    }


def _build_token_trend(
    intraday: dict[str, Any] | None,
    req_count: int,
    single_day_date: str,
    daily_keys: list[str],
    daily_map: dict[str, list[Any]],
) -> dict[str, Any]:
    mode = "daily"
    step_min = 1440
    sub = "按本地自然日堆叠展示输入、缓存读取与输出"
    cum_sub = "按本地自然日累计 Token 曲线"
    labels: list[str] = []
    tooltip_labels: list[str] | None = None
    inp_arr: list[int] = []
    cch_arr: list[int] = []
    out_arr: list[int] = []
    cum_arr: list[int] = []

    if intraday is not None:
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
    elif daily_keys:
        axis_start, axis_end = daily_keys[0], daily_keys[-1]
        span_days = _diff_natural_days(axis_start, axis_end)
        cross_year = axis_start[:4] != axis_end[:4]
        if span_days > 120:
            mode = "weekly"
            step_min = 10080
            sub = f"跨度 {span_days} 天，自动按自然周聚合"
            cum_sub = f"跨度 {span_days} 天，按自然周累计 Token 曲线"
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
            running = 0
            for wk in _build_week_keys(axis_start, axis_end):
                wv = week_map.get(wk)
                wi, wc, wo = (wv[0], wv[1], wv[2]) if wv else (0, 0, 0)
                labels.append((wk if cross_year else wk[5:]) + " 周")
                inp_arr.append(wi)
                cch_arr.append(wc)
                out_arr.append(wo)
                running += wi + wc + wo
                cum_arr.append(running)
        else:
            sub = f"按本地自然日堆叠展示输入、缓存读取与输出（共 {len(daily_keys)} 天）"
            cum_sub = f"按本地自然日累计 Token 曲线（共 {len(daily_keys)} 天）"
            running = 0
            for dk in daily_keys:
                dv = daily_map.get(dk)
                di, dc, do = (dv[0], dv[1], dv[2]) if dv else (0, 0, 0)
                labels.append(dk if cross_year else dk[5:])
                inp_arr.append(di)
                cch_arr.append(dc)
                out_arr.append(do)
                running += di + dc + do
                cum_arr.append(running)

    return {
        "mode": mode,
        "step_min": step_min,
        "subtitle": sub,
        "cum_subtitle": cum_sub,
        "labels": labels,
        "tooltip_labels": tooltip_labels,
        "input": inp_arr,
        "cache_read": cch_arr,
        "output": out_arr,
        "cumulative": cum_arr,
    }
