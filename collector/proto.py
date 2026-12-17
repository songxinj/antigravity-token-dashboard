"""Zero-dependency single-pass Protobuf wire parser (strict truncation & signed int64 safe)."""

from __future__ import annotations

import math
from typing import Any

from collector.models import (
    PB_DUR_NANOS,
    PB_DUR_SECONDS,
    PB_TS_NANOS,
    PB_TS_SECONDS,
    WANTED_DURATION_FIELDS,
    WANTED_SINGLE_FIELD_1,
    is_valid_record_ts,
)

_UINT64_MASK = (1 << 64) - 1
_INT64_SIGN_BIT = 1 << 63
_UINT64_MOD = 1 << 64


def to_signed_int64(val: int) -> int:
    """Convert an unsigned 64-bit protobuf varint into a signed 64-bit integer."""
    masked = val & _UINT64_MASK
    if masked >= _INT64_SIGN_BIT:
        return masked - _UINT64_MOD
    return masked


def proto_nonneg_int(val: Any) -> int:
    """Decode a raw protobuf varint via signed int64 conversion and clamp negatives to 0."""
    if isinstance(val, bool) or not isinstance(val, int):
        return 0
    signed = to_signed_int64(val)
    return signed if signed > 0 else 0


def _read_varint_strict(
    buf: bytes | bytearray | memoryview,
    pos: int,
) -> tuple[int, int, bool]:
    """Decode an unsigned base-128 64-bit protobuf varint, returning (value, next_pos, ok).

    Rejects truncated inputs and overlong varints exceeding 10 bytes (`shift >= 70`).
    """
    val = 0
    shift = 0
    n = len(buf)
    if pos >= n:
        return 0, pos, False
    while pos < n:
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val & _UINT64_MASK, pos, True
        shift += 7
        if shift >= 70:
            return 0, n, False
    return 0, n, False


def read_varint(buf: bytes | bytearray | memoryview, pos: int) -> tuple[int, int]:
    """Decode an unsigned base-128 protobuf varint starting at pos."""
    val, next_pos, _ok = _read_varint_strict(buf, pos)
    return val, next_pos


def parse_fields(
    buf: bytes | bytearray | memoryview | None,
    *,
    wanted: frozenset[int] | None = None,
    merge_fields: frozenset[int] | None = None,
) -> dict[int, int | bytes]:
    """Parse protobuf wire fields into {field_num: value} with strict truncation checks.

    Fields listed in `merge_fields` (embedded `wt=2` submessages) follow Protobuf merge
    semantics by concatenating repeated wire chunks; scalar `string`/`bytes` fields keep
    last-value-wins semantics.
    """
    if not isinstance(buf, (bytes, bytearray, memoryview)) or not buf:
        return {}
    view = memoryview(buf)
    pos = 0
    n = len(view)
    out: dict[int, int | bytes] = {}
    while pos < n:
        tag, pos, ok = _read_varint_strict(view, pos)
        if not ok or tag == 0:
            break
        fn = tag >> 3
        wt = tag & 7
        if fn == 0:
            break
        if wt == 0:
            v, pos, ok = _read_varint_strict(view, pos)
            if not ok:
                break
            if wanted is None or fn in wanted:
                out[fn] = v
        elif wt == 2:
            ln, pos, ok = _read_varint_strict(view, pos)
            if not ok or ln < 0 or pos + ln > n:
                break
            if wanted is None or fn in wanted:
                chunk = bytes(view[pos : pos + ln])
                if merge_fields is not None and fn in merge_fields:
                    prev = out.get(fn)
                    if isinstance(prev, bytes):
                        out[fn] = prev + chunk
                    else:
                        out[fn] = chunk
                else:
                    out[fn] = chunk
            pos += ln
        elif wt == 1:
            if pos + 8 > n:
                break
            pos += 8
        elif wt == 5:
            if pos + 4 > n:
                break
            pos += 4
        else:
            break
    return out


def parse_fields_and_repeated_varints(
    buf: bytes | bytearray | memoryview | None,
    *,
    wanted: frozenset[int] | None = None,
    repeated_field: int = 2,
    merge_fields: frozenset[int] | None = None,
) -> tuple[dict[int, int | bytes], list[int]]:
    """Single-pass protobuf parser returning (wanted fields, repeated/packed varints)."""
    if not isinstance(buf, (bytes, bytearray, memoryview)) or not buf:
        return {}, []
    view = memoryview(buf)
    pos = 0
    n = len(view)
    out: dict[int, int | bytes] = {}
    repeated_vals: list[int] = []
    while pos < n:
        tag, pos, ok = _read_varint_strict(view, pos)
        if not ok or tag == 0:
            break
        fn = tag >> 3
        wt = tag & 7
        if fn == 0:
            break
        if wt == 0:
            v, pos, ok = _read_varint_strict(view, pos)
            if not ok:
                break
            if fn == repeated_field:
                repeated_vals.append(v)
            if wanted is None or fn in wanted:
                out[fn] = v
        elif wt == 2:
            ln, pos, ok = _read_varint_strict(view, pos)
            if not ok or ln < 0 or pos + ln > n:
                break
            if fn == repeated_field and ln > 0:
                sub = view[pos : pos + ln]
                sub_pos = 0
                sub_n = len(sub)
                while sub_pos < sub_n:
                    v, next_pos, sub_ok = _read_varint_strict(sub, sub_pos)
                    if not sub_ok or next_pos <= sub_pos:
                        break
                    repeated_vals.append(v)
                    sub_pos = next_pos
            if wanted is None or fn in wanted:
                chunk = bytes(view[pos : pos + ln])
                if merge_fields is not None and fn in merge_fields:
                    prev = out.get(fn)
                    if isinstance(prev, bytes):
                        out[fn] = prev + chunk
                    else:
                        out[fn] = chunk
                else:
                    out[fn] = chunk
            pos += ln
        elif wt == 1:
            if pos + 8 > n:
                break
            pos += 8
        elif wt == 5:
            if pos + 4 > n:
                break
            pos += 4
        else:
            break
    return out, repeated_vals


def extract_step_indices(buf: bytes | bytearray | memoryview | None) -> list[int]:
    """Extract all step indices from top-level field 2 (packed wt=2 and repeated wt=0)."""
    _, indices = parse_fields_and_repeated_varints(buf, wanted=frozenset(), repeated_field=2)
    return indices


def parse_timestamp_sec(buf: Any, *, max_ts: int | None = None) -> int | None:
    """Decode google.protobuf.Timestamp (field 1=signed int64 seconds) within shared valid bounds."""
    if not isinstance(buf, (bytes, bytearray, memoryview)) or not buf:
        return None
    raw_sec = parse_fields(buf, wanted=WANTED_SINGLE_FIELD_1).get(PB_TS_SECONDS)
    if not isinstance(raw_sec, int):
        return None
    sec = to_signed_int64(raw_sec)
    if is_valid_record_ts(sec, max_ts=max_ts):
        return sec
    return None


def parse_timestamp_float(buf: Any, *, max_ts: int | None = None) -> float | None:
    """Decode google.protobuf.Timestamp to float seconds (seconds + nanos / 1e9)."""
    if not isinstance(buf, (bytes, bytearray, memoryview)) or not buf:
        return None
    fields = parse_fields(buf, wanted=WANTED_DURATION_FIELDS)
    raw_sec = fields.get(PB_TS_SECONDS)
    if not isinstance(raw_sec, int):
        return None
    sec = to_signed_int64(raw_sec)
    if not is_valid_record_ts(sec, max_ts=max_ts):
        return None
    raw_nanos = fields.get(PB_TS_NANOS, 0)
    nanos = to_signed_int64(raw_nanos) if isinstance(raw_nanos, int) else 0
    if 0 <= nanos < 1_000_000_000:
        return sec + nanos / 1e9
    return float(sec)


def parse_duration_sec(buf: Any) -> float | None:
    """Decode google.protobuf.Duration (field 1=int64 seconds, field 2=int32 nanos)."""
    if not isinstance(buf, (bytes, bytearray, memoryview)) or not buf:
        return None
    fields = parse_fields(buf, wanted=WANTED_DURATION_FIELDS)
    raw_sec = fields.get(PB_DUR_SECONDS, 0)
    raw_nanos = fields.get(PB_DUR_NANOS, 0)
    if not isinstance(raw_sec, int) or not isinstance(raw_nanos, int):
        return None
    sec = to_signed_int64(raw_sec)
    nanos = to_signed_int64(raw_nanos)
    if sec < 0 or nanos < 0 or nanos >= 1_000_000_000:
        return None
    val = sec + nanos / 1e9
    return val if val > 0 and math.isfinite(val) else None


def decode_proto_str(val: Any) -> str:
    """Decode UTF-8 bytes from a protobuf length-delimited field."""
    if not isinstance(val, (bytes, bytearray, memoryview)):
        return ""
    return bytes(val).decode("utf-8", errors="replace").strip()
