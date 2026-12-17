"""DST-safe IANA timezone calendar math, SQL UTC offset builder, and PoP time bounds."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo

MIN_QUERY_TS = 0
MAX_QUERY_TS = 4_102_444_800  # 2100-01-01T00:00:00Z
_EPOCH_ORDINAL = date(1970, 1, 1).toordinal()  # 719163


@dataclass(frozen=True)
class _TimeBounds:
    start_ts: int | None
    end_ts: int | None
    is_rolling_24h: bool
    rolling_end_sec: int
    start_day: str
    end_day: str


@dataclass(frozen=True)
class _PrevBounds:
    start_ts: int
    end_ts: int
    label: str
    period_desc: str


@lru_cache(maxsize=64)
def _load_zoneinfo_cached(tz_name: str) -> ZoneInfo:
    return ZoneInfo(tz_name)


def _get_zoneinfo(tz_name: str) -> ZoneInfo | None:
    if not tz_name:
        return None
    return _load_zoneinfo_cached(tz_name)


def _zoneinfo_tz_offset(tz_info: ZoneInfo, ts: int) -> int:
    """Return JS-compatible getTimezoneOffset() minutes (UTC - local) at `ts`."""
    off = datetime.fromtimestamp(ts, tz=tz_info).utcoffset()
    return -int(off.total_seconds() // 60) if off is not None else 0


def _default_tz_offset(now_ts: int) -> int:
    """Return JS-compatible getTimezoneOffset() minutes (UTC - local, e.g. -480 for UTC+8)."""
    safe_ts = max(MIN_QUERY_TS, min(MAX_QUERY_TS, int(now_ts)))
    off = datetime.fromtimestamp(safe_ts, tz=timezone.utc).astimezone().utcoffset()
    return -int(off.total_seconds() // 60) if off is not None else 0


def _day_num_to_iso(day_num: int) -> str:
    return date.fromordinal(_EPOCH_ORDINAL + day_num).isoformat()


def _local_day_num(ts: int, tz_offset: int, tz_info: ZoneInfo | None = None) -> int:
    if tz_info is not None:
        return datetime.fromtimestamp(ts, tz=tz_info).date().toordinal() - _EPOCH_ORDINAL
    return (ts - tz_offset * 60) // 86400


def _local_day_str(ts: int, tz_offset: int, tz_info: ZoneInfo | None = None) -> str:
    if tz_info is not None:
        return datetime.fromtimestamp(ts, tz=tz_info).date().isoformat()
    return _day_num_to_iso((ts - tz_offset * 60) // 86400)


def _local_day_start_epoch(day_str: str, tz_offset: int, tz_info: ZoneInfo | None = None) -> int:
    d = date.fromisoformat(day_str)
    if tz_info is not None:
        return int(datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=tz_info).timestamp())
    return (d.toordinal() - _EPOCH_ORDINAL) * 86400 + tz_offset * 60


def _local_next_day_start_epoch(day_str: str, tz_offset: int, tz_info: ZoneInfo | None = None) -> int:
    if tz_info is not None:
        return _local_day_start_epoch(_shift_day_str(day_str, 1), tz_offset, tz_info)
    return _local_day_start_epoch(day_str, tz_offset) + 86400


def _local_wall_epoch(
    day_str: str,
    hh: int,
    mm: int,
    ss: int,
    tz_offset: int,
    tz_info: ZoneInfo | None = None,
) -> int:
    if tz_info is not None:
        d = date.fromisoformat(day_str)
        return int(datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=tz_info).timestamp())
    return _local_day_start_epoch(day_str, tz_offset) + hh * 3600 + mm * 60 + ss


def _local_hms(ts: int, tz_offset: int, tz_info: ZoneInfo | None = None) -> tuple[int, int, int]:
    if tz_info is not None:
        dt = datetime.fromtimestamp(ts, tz=tz_info)
        return dt.hour, dt.minute, dt.second
    rem = (ts - tz_offset * 60) % 86400
    return rem // 3600, (rem % 3600) // 60, rem % 60


def _format_short_md_hm(ts: int, tz_offset: int, tz_info: ZoneInfo | None = None) -> str:
    if tz_info is not None:
        dt = datetime.fromtimestamp(ts, tz=tz_info)
        return f"{dt.month:02d}-{dt.day:02d} {dt.hour:02d}:{dt.minute:02d}"
    local_s = ts - tz_offset * 60
    d = date.fromordinal(_EPOCH_ORDINAL + (local_s // 86400))
    rem = local_s % 86400
    return f"{d.month:02d}-{d.day:02d} {rem // 3600:02d}:{(rem % 3600) // 60:02d}"


def _format_epoch_local(
    ts: int,
    tz_offset: int,
    *,
    with_seconds: bool = False,
    tz_info: ZoneInfo | None = None,
) -> str:
    if ts <= 0:
        return "-"
    if tz_info is not None:
        dt = datetime.fromtimestamp(ts, tz=tz_info)
        base = f"{dt.year:04d}-{dt.month:02d}-{dt.day:02d} {dt.hour:02d}:{dt.minute:02d}"
        return f"{base}:{dt.second:02d}" if with_seconds else base
    local_s = ts - tz_offset * 60
    d = date.fromordinal(_EPOCH_ORDINAL + (local_s // 86400))
    rem = local_s % 86400
    hh = rem // 3600
    mm = (rem % 3600) // 60
    base = f"{d.year:04d}-{d.month:02d}-{d.day:02d} {hh:02d}:{mm:02d}"
    return f"{base}:{rem % 60:02d}" if with_seconds else base


def _diff_natural_days(start_day: str, end_day: str) -> int:
    return (date.fromisoformat(end_day) - date.fromisoformat(start_day)).days + 1


def _shift_day_str(day_str: str, delta_days: int) -> str:
    return (date.fromisoformat(day_str) + timedelta(days=delta_days)).isoformat()


def _get_monday_key(day_str: str) -> str:
    d = date.fromisoformat(day_str)
    return (d - timedelta(days=d.weekday())).isoformat()


def _enumerate_natural_days(start_day: str, span: int) -> list[str]:
    start_ord = date.fromisoformat(start_day).toordinal()
    return [date.fromordinal(start_ord + i).isoformat() for i in range(span)]


def _build_week_keys(axis_start: str, axis_end: str) -> list[str]:
    first_ord = date.fromisoformat(_get_monday_key(axis_start)).toordinal()
    last_ord = date.fromisoformat(_get_monday_key(axis_end)).toordinal()
    return [date.fromordinal(o).isoformat() for o in range(first_ord, last_ord + 1, 7)]


def _zoneinfo_utc_offset_sec(tz_info: ZoneInfo, ts: int) -> int:
    off = datetime.fromtimestamp(ts, tz=tz_info).utcoffset()
    return int(off.total_seconds()) if off is not None else 0


def _build_local_offset_sql(
    tz_offset: int,
    tz_info: ZoneInfo | None,
    min_ts: int | None,
    max_ts: int | None,
    *,
    col: str = "ts",
) -> tuple[str, list[int]]:
    """Return a DST-exact SQL expression (and bind params) yielding UTC offset seconds for `col`.

    For fixed-offset zones or ranges with no DST transition, returns a single bound constant `?`.
    For DST-crossing ranges, returns a piecewise-constant `CASE WHEN ts < ? THEN ? ... ELSE ? END`
    matching `datetime.fromtimestamp(ts, tz=tz_info).utcoffset()` to the exact second with zero UDFs.
    """
    if tz_info is None:
        return "?", [-tz_offset * 60]

    if min_ts is None or max_ts is None:
        ref_ts = max(MIN_QUERY_TS, min(MAX_QUERY_TS, int(time.time())))
        return "?", [_zoneinfo_utc_offset_sec(tz_info, ref_ts)]

    lo = max(MIN_QUERY_TS, min(MAX_QUERY_TS, int(min_ts)))
    hi = max(lo, min(MAX_QUERY_TS, int(max_ts)))

    first_off = _zoneinfo_utc_offset_sec(tz_info, lo)
    if lo == hi:
        return "?", [first_off]

    step = 7 * 86400
    transitions: list[tuple[int, int]] = []
    cur_t = lo
    cur_off = first_off

    while cur_t < hi:
        nxt_t = min(hi, cur_t + step)
        nxt_off = _zoneinfo_utc_offset_sec(tz_info, nxt_t)
        if nxt_off == cur_off:
            cur_t = nxt_t
            continue
        seg_a = cur_t
        seg_off = cur_off
        while seg_a < nxt_t:
            a, b = seg_a, nxt_t
            while b - a > 1:
                mid = (a + b) // 2
                if _zoneinfo_utc_offset_sec(tz_info, mid) == seg_off:
                    a = mid
                else:
                    b = mid
            trans_off = _zoneinfo_utc_offset_sec(tz_info, b)
            transitions.append((b, trans_off))
            seg_a = b
            seg_off = trans_off
            if seg_off == nxt_off:
                break
        cur_t = nxt_t
        cur_off = nxt_off

    if not transitions:
        return "?", [first_off]

    parts: list[str] = ["(CASE"]
    bind: list[int] = []
    prev_off = first_off
    for trans_ts, new_off in transitions:
        parts.append(f"WHEN {col} < ? THEN ?")
        bind.append(trans_ts)
        bind.append(prev_off)
        prev_off = new_off
    parts.append("ELSE ? END)")
    bind.append(prev_off)
    return " ".join(parts), bind


def _resolve_time_bounds(params: Any) -> _TimeBounds:
    tz = params.tz_offset
    tz_info = _get_zoneinfo(params.tz)
    now_ts = params.now_ts
    today_str = _local_day_str(now_ts, tz, tz_info)

    if params.preset == "all" and params.start is None and params.end is None:
        return _TimeBounds(None, None, False, 0, "", "")

    if params.preset == "24h":
        if params.start is not None and params.end is not None:
            return _TimeBounds(params.start, params.end, True, params.end - 1, "", "")
        return _TimeBounds(now_ts - 86399, now_ts + 1, True, now_ts, "", "")

    if params.start is not None or params.end is not None:
        s_day = _local_day_str(params.start, tz, tz_info) if params.start is not None else ""
        e_day = _local_day_str(params.end - 1, tz, tz_info) if params.end is not None else ""
        return _TimeBounds(params.start, params.end, False, 0, s_day, e_day)

    preset_spans = {
        "today": (0, 0),
        "yesterday": (-1, -1),
        "3d": (-2, 0),
        "7d": (-6, 0),
        "30d": (-29, 0),
        "90d": (-89, 0),
    }
    if params.preset in preset_spans:
        d_start, d_end = preset_spans[params.preset]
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


def _resolve_prev_bounds(
    params: Any,
    bounds: _TimeBounds,
    min_ts: int | None,
) -> _PrevBounds | None:
    """Exact parity with assets/app/timelines.js getPreviousTimeBounds (D4, #108, DST-safe)."""
    if params.preset == "all":
        return None
    tz = params.tz_offset
    tz_info = _get_zoneinfo(params.tz)
    now_ts = params.now_ts
    data_min_day_start = (
        _local_day_start_epoch(_local_day_str(min_ts, tz, tz_info), tz, tz_info)
        if min_ts is not None
        else None
    )

    if bounds.is_rolling_24h:
        if bounds.start_ts is not None and bounds.end_ts is not None:
            cur_start = bounds.start_ts
            span_sec = bounds.end_ts - bounds.start_ts
        else:
            end_sec = bounds.rolling_end_sec if bounds.rolling_end_sec > 0 else now_ts
            cur_start = end_sec - 86399
            span_sec = 86400
        prev_start = cur_start - span_sec
        prev_end = cur_start
        if data_min_day_start is not None and prev_start < data_min_day_start:
            return None
        return _PrevBounds(
            start_ts=prev_start,
            end_ts=prev_end,
            label="较前 24h",
            period_desc=(
                f"{_format_short_md_hm(prev_start, tz, tz_info)} ~ "
                f"{_format_short_md_hm(prev_end - 1, tz, tz_info)}"
            ),
        )

    s_day, e_day = bounds.start_day, bounds.end_day
    if not s_day or not e_day:
        return None
    span_days = _diff_natural_days(s_day, e_day)
    if span_days < 1 or span_days > 3660:
        return None

    prev_start_day = _shift_day_str(s_day, -span_days)
    prev_end_day = _shift_day_str(s_day, -1)
    prev_start_ts = _local_day_start_epoch(prev_start_day, tz, tz_info)
    full_end = _local_day_start_epoch(s_day, tz, tz_info)
    if data_min_day_start is not None and prev_start_ts < data_min_day_start:
        return None

    today_str = _local_day_str(now_ts, tz, tz_info)
    # Only truncate previous period when the queried window actually ends today (fixes stale cross-midnight today tab).
    if e_day == today_str:
        now_hh, now_mm, now_ss = _local_hms(now_ts, tz, tz_info)
        aligned_end = _local_wall_epoch(prev_end_day, now_hh, now_mm, now_ss, tz, tz_info) + 1
        prev_end_excl = max(prev_start_ts, min(full_end, aligned_end))
        hhmm = f"{now_hh:02d}:{now_mm:02d}"
        sync_label = "较昨日同期" if span_days == 1 else f"较前 {span_days} 天同期"
        sync_range = (
            f"{prev_start_day} 00:00–{hhmm}"
            if prev_start_day == prev_end_day
            else f"{prev_start_day} ~ {prev_end_day} {hhmm}"
        )
        return _PrevBounds(prev_start_ts, prev_end_excl, sync_label, sync_range)

    label = (
        "较前日"
        if params.preset == "yesterday"
        else ("较前 1 日" if span_days == 1 else f"较前 {span_days} 天")
    )
    period_desc = prev_start_day if prev_start_day == prev_end_day else f"{prev_start_day} ~ {prev_end_day}"
    return _PrevBounds(prev_start_ts, full_end, label, period_desc)
