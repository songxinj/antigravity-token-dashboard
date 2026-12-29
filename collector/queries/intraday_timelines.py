"""Intraday slot builders for `today` adaptive buckets and `rolling24h` clock-hour windows."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from collector.queries.time_math import (
    _day_num_to_iso,
    _format_short_md_hm,
    _local_day_start_epoch,
    _local_next_day_start_epoch,
)


def _new_slot() -> list[Any]:
    return [0, 0, 0, 0, 0, set()]


def _record_hit_in_slot(
    sl: list[Any],
    speeds_bucket: list[float],
    root_idx: int,
    inp: int,
    cch: int,
    out: int,
    tot: int,
    spd: float | None,
    ttfts_bucket: list[float] | None = None,
    ttft: float | None = None,
) -> None:
    sl[0] += inp
    sl[1] += cch
    sl[2] += out
    sl[3] += tot
    sl[4] += 1
    sl[5].add(root_idx)
    if spd is not None:
        speeds_bucket.append(spd)
    if ttft is not None and ttfts_bucket is not None:
        ttfts_bucket.append(ttft)


def _format_today_slot_labels(
    day_start: int,
    count: int,
    bucket_sec: int,
    tz_offset: int,
    tz_info: ZoneInfo | None,
) -> list[str]:
    tz_off_sec = tz_offset * 60
    labels: list[str] = []
    for s in range(count):
        slot_ts = day_start + s * bucket_sec
        if tz_info is not None:
            dt = datetime.fromtimestamp(slot_ts, tz=tz_info)
            labels.append(f"{dt.hour:02d}:{dt.minute:02d}")
        else:
            rem = (slot_ts - tz_off_sec) % 86400
            labels.append(f"{rem // 3600:02d}:{(rem % 3600) // 60:02d}")
    return labels


def _build_today_timeline(
    hits: list[tuple[Any, ...]],
    today_str: str,
    req_count: int,
    now_ts: int,
    tz_offset: int,
    tz_info: ZoneInfo | None = None,
) -> dict[str, Any]:
    """Exact port of assets/app/timelines.js buildTodayTimeline (DST-safe with ZoneInfo)."""
    day_start = _local_day_start_epoch(today_str, tz_offset, tz_info)
    next_day_start = _local_next_day_start_epoch(today_str, tz_offset, tz_info)
    max_hit_ts = max(max((h[0] for h in hits), default=day_start), day_start)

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

    labels = _format_today_slot_labels(day_start, count, bucket_sec, tz_offset, tz_info)
    slots = [_new_slot() for _ in range(count)]
    speeds: list[list[float]] = [[] for _ in range(count)]
    ttfts: list[list[float]] = [[] for _ in range(count)]
    for hit in hits:
        ts, root_idx, inp, cch, out, tot, spd = hit[:7]
        ttft = hit[7] if len(hit) > 7 else None
        idx = max(0, min(count - 1, (ts - day_start) // bucket_sec))
        _record_hit_in_slot(slots[idx], speeds[idx], root_idx, inp, cch, out, tot, spd, ttfts[idx], ttft)

    return {
        "mode": "today", "bucket_min": bucket_min, "labels": labels, "tooltip_labels": labels,
        "slots": slots, "speeds": speeds, "ttfts": ttfts,
        "active_slots": sum(1 for sl in slots if sl[4] > 0),
        "range_str": f"{labels[0]}–{labels[-1]}",
    }


def _slot_mmdd_hh(epoch: int, tz_off_sec: int, tz_info: ZoneInfo | None) -> tuple[str, int]:
    if tz_info is not None:
        dt = datetime.fromtimestamp(epoch, tz=tz_info)
        return f"{dt.month:02d}-{dt.day:02d}", dt.hour
    loc = epoch - tz_off_sec
    return _day_num_to_iso(loc // 86400)[5:], (loc // 3600) % 24


def _init_rolling_24h_slots(
    start_sec: int,
    safe_end: int,
    tz_off_sec: int,
    tz_info: ZoneInfo | None,
) -> tuple[list[int], list[str], list[str], list[list[Any]], list[list[float]]]:
    if tz_info is not None:
        start_dt = datetime.fromtimestamp(start_sec, tz=tz_info)
        end_dt = datetime.fromtimestamp(safe_end, tz=tz_info)
        start_hour_utc = int(start_dt.replace(minute=0, second=0, microsecond=0).timestamp())
        end_hour_utc = int(end_dt.replace(minute=0, second=0, microsecond=0).timestamp())
        start_min_str, end_min_str = f"{start_dt.minute:02d}", f"{end_dt.minute:02d}"
    else:
        start_local, end_local = start_sec - tz_off_sec, safe_end - tz_off_sec
        start_hour_utc = (start_local // 3600) * 3600 + tz_off_sec
        end_hour_utc = (end_local // 3600) * 3600 + tz_off_sec
        start_min_str, end_min_str = f"{(start_local % 3600) // 60:02d}", f"{(end_local % 3600) // 60:02d}"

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
        mmdd, hr = _slot_mmdd_hh(epoch, tz_off_sec, tz_info)
        hh = f"{hr:02d}"
        axis_labels.append(mmdd if (hr == 0 and s > 0) else f"{hh}:00")
        tooltip_labels.append(f"{mmdd} {hh}:00")
        slots.append(_new_slot())
        speeds.append([])
        if epoch >= end_hour_utc:
            break

    if slots:
        f_mmdd, f_hr = _slot_mmdd_hh(slot_starts[0], tz_off_sec, tz_info)
        l_mmdd, l_hr = _slot_mmdd_hh(slot_starts[-1], tz_off_sec, tz_info)
        f_hh, l_hh = f"{f_hr:02d}", f"{l_hr:02d}"
        tooltip_labels[0] = f"{f_mmdd} {f_hh}:{start_min_str}–{f_hh}:59"
        tooltip_labels[-1] = f"{l_mmdd} {l_hh}:00–{l_hh}:{end_min_str}"
    return slot_starts, axis_labels, tooltip_labels, slots, speeds


def _build_rolling_24h_timeline(
    hits: list[tuple[Any, ...]],
    end_sec: int,
    tz_offset: int,
    tz_info: ZoneInfo | None = None,
    *,
    start_sec_override: int | None = None,
) -> dict[str, Any]:
    """Exact port of assets/app/timelines.js buildRolling24hTimeline (DST-safe clock-hour slots)."""
    safe_end = end_sec if end_sec > 0 else int(time.time())
    start_sec = start_sec_override if start_sec_override is not None else (safe_end - 86399)
    slot_starts, axis_labels, tooltip_labels, slots, speeds = _init_rolling_24h_slots(
        start_sec, safe_end, tz_offset * 60, tz_info
    )
    count = len(slots)
    ttfts: list[list[float]] = [[] for _ in range(count)]
    if hits and count > 0:
        first_start, last_slot_idx = slot_starts[0], count - 1
        for hit in hits:
            ts, root_idx, inp, cch, out, tot, spd = hit[:7]
            ttft = hit[7] if len(hit) > 7 else None
            idx = max(0, min(last_slot_idx, (ts - first_start) // 3600))
            while idx < last_slot_idx and ts >= slot_starts[idx + 1]:
                idx += 1
            while idx > 0 and ts < slot_starts[idx]:
                idx -= 1
            _record_hit_in_slot(slots[idx], speeds[idx], root_idx, inp, cch, out, tot, spd, ttfts[idx], ttft)

    if count > 1 and safe_end == slot_starts[-1] and slots[-1][4] == 0:
        for seq in (slot_starts, axis_labels, tooltip_labels, slots, speeds, ttfts):
            seq.pop()

    return {
        "mode": "rolling24h", "bucket_min": 60, "labels": axis_labels, "tooltip_labels": tooltip_labels,
        "slots": slots, "speeds": speeds, "ttfts": ttfts,
        "active_slots": sum(1 for sl in slots if sl[4] > 0),
        "range_str": (
            f"{_format_short_md_hm(start_sec, tz_offset, tz_info)} ~ "
            f"{_format_short_md_hm(safe_end, tz_offset, tz_info)}"
        ),
    }
