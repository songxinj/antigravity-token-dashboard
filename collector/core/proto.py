"""Zero-dependency single-pass Protobuf wire parser (strict truncation & signed int64 safe)."""

from __future__ import annotations

import math
from typing import Any

from collector.core.constants import (
    PB_DUR_NANOS,
    PB_DUR_SECONDS,
    PB_TS_NANOS,
    PB_TS_SECONDS,
    WANTED_DURATION_FIELDS,
    WANTED_SINGLE_FIELD_1,
)
from collector.core.records import is_valid_record_ts

_UINT64_MASK = (1 << 64) - 1
_INT64_SIGN_BIT = 1 << 63
_UINT64_MOD = 1 << 64


def to_signed_int64(val: int) -> int:
    """Convert an unsigned 64-bit protobuf varint into a signed 64-bit integer."""
    masked = val & _UINT64_MASK
    return (masked - _UINT64_MOD) if masked >= _INT64_SIGN_BIT else masked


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

    Rejects truncated inputs, >10-byte varints, and 10th-byte uint64 overflows (`b > 0x01`).
    """
    val = 0
    shift = 0
    n = len(buf)
    if pos >= n:
        return 0, pos, False
    while pos < n:
        b = buf[pos]
        pos += 1
        if shift == 63 and b > 0x01:
            return 0, n, False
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


def _store_bytes_field(
    out: dict[int, int | bytes],
    fn: int,
    chunk: bytes,
    merge_fields: frozenset[int] | None,
) -> None:
    """Store or merge an embedded submessage chunk (`wt=2`) following Protobuf merge semantics."""
    if merge_fields is not None and fn in merge_fields:
        prev = out.get(fn)
        out[fn] = (prev + chunk) if isinstance(prev, bytes) else chunk
    else:
        out[fn] = chunk


def _as_raw_bytes(buf: bytes | bytearray | memoryview) -> bytes | bytearray:
    """Normalize memoryview to bytes once so inner hot loops slice directly without copying via memoryview."""
    return buf.tobytes() if isinstance(buf, memoryview) else buf


def _unpack_packed_varints(sub: bytes | bytearray | memoryview, target: list[int]) -> None:
    """Append packed varints from a length-delimited `wt=2` slice into `target`."""
    sub_pos = 0
    sub_n = len(sub)
    while sub_pos < sub_n:
        b = sub[sub_pos]
        if b < 0x80:
            target.append(b)
            sub_pos += 1
            continue
        v, next_pos, sub_ok = _read_varint_strict(sub, sub_pos)
        if not sub_ok or next_pos <= sub_pos:
            break
        target.append(v)
        sub_pos = next_pos


def parse_fields(
    buf: bytes | bytearray | memoryview | None,
    *,
    wanted: frozenset[int] | None = None,
    merge_fields: frozenset[int] | None = None,
) -> dict[int, int | bytes]:
    """Parse protobuf wire fields into {field_num: value} with strict truncation checks."""
    if not isinstance(buf, (bytes, bytearray, memoryview)) or not buf:
        return {}
    # Hot path: inline 1-byte tag/length checks on raw bytes to minimize call & slice overhead.
    raw = _as_raw_bytes(buf)
    pos, n = 0, len(raw)
    out: dict[int, int | bytes] = {}
    while pos < n:
        b = raw[pos]
        if b < 0x80:
            tag, pos = b, pos + 1
        else:
            tag, pos, ok = _read_varint_strict(raw, pos)
            if not ok:
                break
        fn, wt = tag >> 3, tag & 7
        if tag == 0 or fn == 0:
            break
        if wt == 0:
            v, pos, ok = (raw[pos], pos + 1, True) if (pos < n and raw[pos] < 0x80) else _read_varint_strict(raw, pos)
            if not ok:
                break
            if wanted is None or fn in wanted:
                out[fn] = v
        elif wt == 2:
            ln, pos, ok = (raw[pos], pos + 1, True) if (pos < n and raw[pos] < 0x80) else _read_varint_strict(raw, pos)
            if not ok or ln < 0 or pos + ln > n:
                break
            if wanted is None or fn in wanted:
                chunk = raw[pos : pos + ln]
                _store_bytes_field(out, fn, chunk if isinstance(chunk, bytes) else bytes(chunk), merge_fields)
            pos += ln
        elif wt in (1, 5):
            step = 8 if wt == 1 else 4
            if pos + step > n:
                break
            pos += step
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
    raw = _as_raw_bytes(buf)
    pos, n = 0, len(raw)
    out: dict[int, int | bytes] = {}
    repeated_vals: list[int] = []
    while pos < n:
        tag, pos, ok = (raw[pos], pos + 1, True) if raw[pos] < 0x80 else _read_varint_strict(raw, pos)
        fn, wt = tag >> 3, tag & 7
        if not ok or tag == 0 or fn == 0:
            break
        if wt == 0:
            v, pos, ok = (raw[pos], pos + 1, True) if (pos < n and raw[pos] < 0x80) else _read_varint_strict(raw, pos)
            if not ok:
                break
            if fn == repeated_field:
                repeated_vals.append(v)
            if wanted is None or fn in wanted:
                out[fn] = v
        elif wt == 2:
            ln, pos, ok = (raw[pos], pos + 1, True) if (pos < n and raw[pos] < 0x80) else _read_varint_strict(raw, pos)
            if not ok or ln < 0 or pos + ln > n:
                break
            if fn == repeated_field and ln > 0:
                _unpack_packed_varints(raw[pos : pos + ln], repeated_vals)
            if wanted is None or fn in wanted:
                chunk = raw[pos : pos + ln]
                _store_bytes_field(out, fn, chunk if isinstance(chunk, bytes) else bytes(chunk), merge_fields)
            pos += ln
        elif wt in (1, 5):
            step = 8 if wt == 1 else 4
            if pos + step > n:
                break
            pos += step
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
    return sec if is_valid_record_ts(sec, max_ts=max_ts) else None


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
    return (sec + nanos / 1e9) if 0 <= nanos < 1_000_000_000 else float(sec)


def parse_duration_sec(buf: Any) -> float | None:
    """Decode google.protobuf.Duration (field 1=int64 seconds, field 2=int32 nanos)."""
    if not isinstance(buf, (bytes, bytearray, memoryview)) or not buf:
        return None
    fields = parse_fields(buf, wanted=WANTED_DURATION_FIELDS)
    raw_sec = fields.get(PB_DUR_SECONDS, 0)
    raw_nanos = fields.get(PB_DUR_NANOS, 0)
    if not isinstance(raw_sec, int) or not isinstance(raw_nanos, int):
        return None
    sec, nanos = to_signed_int64(raw_sec), to_signed_int64(raw_nanos)
    if sec < 0 or nanos < 0 or nanos >= 1_000_000_000:
        return None
    val = sec + nanos / 1e9
    return val if val > 0 and math.isfinite(val) else None


def decode_proto_str(val: Any) -> str:
    """Decode UTF-8 bytes from a protobuf length-delimited field."""
    if not isinstance(val, (bytes, bytearray, memoryview)):
        return ""
    return bytes(val).decode("utf-8", errors="replace").strip()
