"""DST-safe IANA timezone calendar math and piecewise SQL UTC offset builder."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MIN_QUERY_TS = 0
MAX_QUERY_TS = 4_102_444_800  # 2100-01-01T00:00:00Z
_EPOCH_ORDINAL = date(1970, 1, 1).toordinal()
_UTC_TZ_NAMES = frozenset({"UTC", "Etc/UTC", "Etc/GMT", "GMT"})

_IANA_TZ_ALIASES: dict[str, str] = {
    "Europe/Kyiv": "Europe/Kiev",
    "Europe/Kiev": "Europe/Kyiv",
    "Asia/Kolkata": "Asia/Calcutta",
    "Asia/Calcutta": "Asia/Kolkata",
    "Asia/Ho_Chi_Minh": "Asia/Saigon",
    "Asia/Saigon": "Asia/Ho_Chi_Minh",
    "Asia/Kathmandu": "Asia/Katmandu",
    "Asia/Katmandu": "Asia/Kathmandu",
    "Asia/Yangon": "Asia/Rangoon",
    "Asia/Rangoon": "Asia/Yangon",
    "America/Nuuk": "America/Godthab",
    "America/Godthab": "America/Nuuk",
    "Pacific/Kanton": "Pacific/Enderbury",
    "Pacific/Enderbury": "Pacific/Kanton",
}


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
def _load_zoneinfo_cached(tz_name: str) -> tzinfo:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        alt = _IANA_TZ_ALIASES.get(tz_name)
        if alt:
            try:
                return ZoneInfo(alt)
            except ZoneInfoNotFoundError:
                pass
        if tz_name in _UTC_TZ_NAMES:
            return timezone.utc
        raise


def _get_zoneinfo(tz_name: str, *, load_tz_fn: Any = None) -> tzinfo | None:
    if not tz_name:
        return None
    return (load_tz_fn or _load_zoneinfo_cached)(tz_name)


def _zoneinfo_tz_offset(tz_info: tzinfo, ts: int) -> int:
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


def _shift_day_str(day_str: str, delta_days: int) -> str:
    return (date.fromisoformat(day_str) + timedelta(days=delta_days)).isoformat()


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
    base = f"{d.year:04d}-{d.month:02d}-{d.day:02d} {rem // 3600:02d}:{(rem % 3600) // 60:02d}"
    return f"{base}:{rem % 60:02d}" if with_seconds else base


def _diff_natural_days(start_day: str, end_day: str) -> int:
    return (date.fromisoformat(end_day) - date.fromisoformat(start_day)).days + 1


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


def _bisect_single_transition(tz_info: ZoneInfo, lo: int, hi: int, lo_off: int) -> tuple[int, int]:
    a, b = lo, hi
    while b - a > 1:
        mid = (a + b) // 2
        if _zoneinfo_utc_offset_sec(tz_info, mid) == lo_off:
            a = mid
        else:
            b = mid
    return b, _zoneinfo_utc_offset_sec(tz_info, b)


def _find_dst_transitions(tz_info: ZoneInfo, lo: int, hi: int, first_off: int) -> list[tuple[int, int]]:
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
        seg_a, seg_off = cur_t, cur_off
        while seg_a < nxt_t and seg_off != nxt_off:
            trans_ts, trans_off = _bisect_single_transition(tz_info, seg_a, nxt_t, seg_off)
            transitions.append((trans_ts, trans_off))
            seg_a, seg_off = trans_ts, trans_off
        cur_t, cur_off = nxt_t, nxt_off
    return transitions


def _build_local_offset_sql(
    tz_offset: int,
    tz_info: ZoneInfo | None,
    min_ts: int | None,
    max_ts: int | None,
    *,
    col: str = "ts",
) -> tuple[str, list[int]]:
    """Return a DST-exact SQL expression (and bind params) yielding UTC offset seconds for `col`."""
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

    transitions = _find_dst_transitions(tz_info, lo, hi, first_off)
    if not transitions:
        return "?", [first_off]

    parts: list[str] = ["(CASE"]
    bind: list[int] = []
    prev_off = first_off
    for trans_ts, new_off in transitions:
        parts.append(f"WHEN {col} < ? THEN ?")
        bind.extend((trans_ts, prev_off))
        prev_off = new_off
    parts.append("ELSE ? END)")
    bind.append(prev_off)
    return " ".join(parts), bind
