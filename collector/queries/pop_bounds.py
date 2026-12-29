"""Time-window resolution and Period-over-Period (PoP) bounds for calendar, sub-day, and open ranges."""

from __future__ import annotations

from typing import Any
from zoneinfo import ZoneInfo

from collector.queries.time_math import (
    _PrevBounds,
    _TimeBounds,
    _diff_natural_days,
    _format_short_md_hm,
    _get_zoneinfo,
    _local_day_start_epoch,
    _local_day_str,
    _local_hms,
    _local_next_day_start_epoch,
    _local_wall_epoch,
    _shift_day_str,
)

_PRESET_SPANS: dict[str, tuple[int, int]] = {
    "today": (0, 0),
    "yesterday": (-1, -1),
    "3d": (-2, 0),
    "7d": (-6, 0),
    "30d": (-29, 0),
    "90d": (-89, 0),
}
_MAX_POP_SPAN_DAYS = 3660
_MAX_POP_SPAN_SEC = _MAX_POP_SPAN_DAYS * 86400
_MAX_ROLLING_24H_SPAN_SEC = 26 * 3600


def _resolve_time_bounds(params: Any) -> _TimeBounds:
    tz = params.tz_offset
    tz_info = _get_zoneinfo(params.tz)
    now_ts = params.now_ts
    today_str = _local_day_str(now_ts, tz, tz_info)

    if params.preset == "all" and params.start is None and params.end is None:
        return _TimeBounds(None, None, False, 0, "", "")

    if params.preset == "24h":
        if params.start is not None and params.end is not None:
            if params.end - params.start <= _MAX_ROLLING_24H_SPAN_SEC:
                return _TimeBounds(params.start, params.end, True, params.end - 1, "", "")
            s_day = _local_day_str(params.start, tz, tz_info)
            e_day = _local_day_str(params.end - 1, tz, tz_info)
            return _TimeBounds(params.start, params.end, False, 0, s_day, e_day)
        return _TimeBounds(now_ts - 86399, now_ts + 1, True, now_ts, "", "")

    if params.start is not None or params.end is not None:
        s_day = _local_day_str(params.start, tz, tz_info) if params.start is not None else ""
        e_day = _local_day_str(params.end - 1, tz, tz_info) if params.end is not None else ""
        return _TimeBounds(params.start, params.end, False, 0, s_day, e_day)

    if params.preset in _PRESET_SPANS:
        d_start, d_end = _PRESET_SPANS[params.preset]
        s_day = _shift_day_str(today_str, d_start)
        e_day = _shift_day_str(today_str, d_end)
        return _TimeBounds(
            _local_day_start_epoch(s_day, tz, tz_info),
            _local_next_day_start_epoch(e_day, tz, tz_info),
            False,
            0,
            s_day,
            e_day,
        )

    return _TimeBounds(None, None, False, 0, "", "")


def _build_subday_prev_bounds(
    cur_start: int,
    cur_end: int,
    *,
    label: str,
    tz: int,
    tz_info: ZoneInfo | None,
    data_min_day_start: int | None,
) -> _PrevBounds | None:
    span_sec = cur_end - cur_start
    if span_sec <= 0 or span_sec > _MAX_POP_SPAN_SEC:
        return None
    prev_start = cur_start - span_sec
    prev_end = cur_start
    if data_min_day_start is not None and prev_start < data_min_day_start:
        return None
    return _PrevBounds(
        start_ts=prev_start,
        end_ts=prev_end,
        label=label,
        period_desc=(
            f"{_format_short_md_hm(prev_start, tz, tz_info)} ~ "
            f"{_format_short_md_hm(prev_end - 1, tz, tz_info)}"
        ),
    )


def _build_calendar_day_prev_bounds(
    params: Any,
    s_day: str,
    e_day: str,
    *,
    now_ts: int,
    tz: int,
    tz_info: ZoneInfo | None,
    data_min_day_start: int | None,
) -> _PrevBounds | None:
    span_days = _diff_natural_days(s_day, e_day)
    if span_days < 1 or span_days > _MAX_POP_SPAN_DAYS:
        return None

    prev_start_day = _shift_day_str(s_day, -span_days)
    prev_end_day = _shift_day_str(s_day, -1)
    prev_start_ts = _local_day_start_epoch(prev_start_day, tz, tz_info)
    full_end = _local_day_start_epoch(s_day, tz, tz_info)
    if data_min_day_start is not None and prev_start_ts < data_min_day_start:
        return None

    today_str = _local_day_str(now_ts, tz, tz_info)
    if s_day <= today_str <= e_day:
        now_hh, now_mm, now_ss = _local_hms(now_ts, tz, tz_info)
        elapsed_days = _diff_natural_days(s_day, today_str) - 1
        aligned_day = prev_end_day if e_day == today_str else _shift_day_str(prev_start_day, elapsed_days)
        aligned_end = _local_wall_epoch(aligned_day, now_hh, now_mm, now_ss, tz, tz_info) + 1
        prev_end_excl = max(prev_start_ts, min(full_end, aligned_end))
        hhmm = f"{now_hh:02d}:{now_mm:02d}"
        sync_label = "较昨日同期" if span_days == 1 else f"较前 {span_days} 天同期"
        sync_range = (
            f"{prev_start_day} 00:00–{hhmm}"
            if prev_start_day == aligned_day
            else f"{prev_start_day} ~ {aligned_day} {hhmm}"
        )
        return _PrevBounds(prev_start_ts, prev_end_excl, sync_label, sync_range)

    label = (
        "较前日"
        if params.preset == "yesterday"
        else ("较前 1 日" if span_days == 1 else f"较前 {span_days} 天")
    )
    period_desc = prev_start_day if prev_start_day == prev_end_day else f"{prev_start_day} ~ {prev_end_day}"
    return _PrevBounds(prev_start_ts, full_end, label, period_desc)


def _resolve_open_start_prev_bounds(
    params: Any,
    bounds: _TimeBounds,
    *,
    now_ts: int,
    tz: int,
    tz_info: ZoneInfo | None,
    data_min_day_start: int | None,
) -> _PrevBounds | None:
    if bounds.start_ts is None or bounds.start_ts > now_ts or not bounds.start_day:
        return None
    if bounds.start_ts == _local_day_start_epoch(bounds.start_day, tz, tz_info):
        today_str = _local_day_str(now_ts, tz, tz_info)
        return _build_calendar_day_prev_bounds(
            params, bounds.start_day, today_str, now_ts=now_ts, tz=tz, tz_info=tz_info,
            data_min_day_start=data_min_day_start,
        )
    return _build_subday_prev_bounds(
        bounds.start_ts, now_ts + 1, label="较前一时段", tz=tz, tz_info=tz_info, data_min_day_start=data_min_day_start
    )


def _resolve_prev_bounds(
    params: Any,
    bounds: _TimeBounds,
    min_ts: int | None,
) -> _PrevBounds | None:
    """Resolve Period-over-Period comparison window for calendar days, rolling 24h, and custom spans."""
    if params.preset == "all":
        return None
    tz, tz_info, now_ts = params.tz_offset, _get_zoneinfo(params.tz), params.now_ts
    data_min_day_start = (
        _local_day_start_epoch(_local_day_str(min_ts, tz, tz_info), tz, tz_info)
        if min_ts is not None
        else None
    )
    if bounds.is_rolling_24h:
        if bounds.start_ts is not None and bounds.end_ts is not None:
            cur_start, cur_end = bounds.start_ts, bounds.end_ts
        else:
            end_sec = bounds.rolling_end_sec if bounds.rolling_end_sec > 0 else now_ts
            cur_start, cur_end = end_sec - 86399, end_sec + 1
        return _build_subday_prev_bounds(
            cur_start, cur_end, label="较前 24h", tz=tz, tz_info=tz_info, data_min_day_start=data_min_day_start
        )
    if bounds.start_ts is not None and bounds.end_ts is None:
        return _resolve_open_start_prev_bounds(
            params, bounds, now_ts=now_ts, tz=tz, tz_info=tz_info, data_min_day_start=data_min_day_start
        )
    s_day, e_day = bounds.start_day, bounds.end_day
    if not s_day or not e_day:
        return None
    if bounds.start_ts is not None and bounds.end_ts is not None:
        is_whole_days = (
            bounds.start_ts == _local_day_start_epoch(s_day, tz, tz_info)
            and bounds.end_ts == _local_next_day_start_epoch(e_day, tz, tz_info)
        )
        if not is_whole_days:
            eff_end = (
                min(bounds.end_ts, now_ts + 1)
                if bounds.start_ts <= now_ts < bounds.end_ts - 1
                else bounds.end_ts
            )
            return _build_subday_prev_bounds(
                bounds.start_ts, eff_end, label="较前一时段", tz=tz, tz_info=tz_info, data_min_day_start=data_min_day_start
            )
    return _build_calendar_day_prev_bounds(
        params, s_day, e_day, now_ts=now_ts, tz=tz, tz_info=tz_info, data_min_day_start=data_min_day_start
    )
