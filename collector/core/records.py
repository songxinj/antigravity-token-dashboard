"""Record NamedTuples, stdio configuration, timestamp bounds, and numeric validators."""

from __future__ import annotations

import math
import sys
import time
from typing import Any, NamedTuple

from collector.core.constants import (
    KIND_REGULAR,
    MAX_FUTURE_TS_SKEW_SEC,
    MAX_VALID_EPOCH_SEC,
    MIN_VALID_EPOCH_SEC,
    TOKEN_FIELDS,
)


class RawRecord(NamedTuple):
    ts: int
    model: str
    inp: int
    cache_read: int
    out: int
    dur_s: int | float
    kind: int = KIND_REGULAR
    ttft_s: float = 0.0


class RawToolCall(NamedTuple):
    ts: int
    model: str
    tool: str
    dur_s: float
    status: int
    inp: int = 0
    cache_read: int = 0
    out: int = 0


class ModelTotals(NamedTuple):
    inp: int
    cache_read: int
    out: int
    total: int
    requests: int


class _NativeDbExtractionBase(NamedTuple):
    db_ok: bool
    raw_records: list[RawRecord]
    user_msgs: int
    first_user_content: str | None
    step_models: dict[int, int]
    default_enum: int
    used_meta_ts: bool
    ctx_limit: int = 0
    compactions: int = 0


class NativeDbExtraction(_NativeDbExtractionBase):
    """Structured 9-tuple-unpacking compatible result of `collect_native_db_raw`."""

    raw_tools: tuple[RawToolCall, ...] | list[RawToolCall]
    transcript_ok: bool
    record_steps: tuple[int | None, ...]
    model_ctx_limits: dict[str, int]
    first_user_clean_len: int
    inc_state: dict[str, Any] | None

    def __new__(
        cls,
        db_ok: bool,
        raw_records: list[RawRecord],
        user_msgs: int,
        first_user_content: str | None,
        step_models: dict[int, int],
        default_enum: int,
        used_meta_ts: bool,
        ctx_limit: int = 0,
        compactions: int = 0,
        raw_tools: tuple[RawToolCall, ...] | list[RawToolCall] = (),
        transcript_ok: bool = True,
        record_steps: tuple[int | None, ...] | list[int | None] = (),
        model_ctx_limits: dict[str, int] | None = None,
        first_user_clean_len: int = 0,
        inc_state: dict[str, Any] | None = None,
    ) -> NativeDbExtraction:
        obj = super().__new__(
            cls,
            db_ok,
            raw_records,
            user_msgs,
            first_user_content,
            step_models,
            default_enum,
            used_meta_ts,
            ctx_limit,
            compactions,
        )
        obj.raw_tools = raw_tools
        obj.transcript_ok = bool(transcript_ok)
        obj.record_steps = tuple(record_steps)
        obj.model_ctx_limits = dict(model_ctx_limits) if model_ctx_limits else {}
        obj.first_user_clean_len = max(0, int(first_user_clean_len))
        obj.inc_state = inc_state
        return obj

    def _extra_state(self) -> tuple[Any, ...]:
        return (
            self.raw_tools,
            self.transcript_ok,
            self.record_steps,
            self.model_ctx_limits,
            self.first_user_clean_len,
            self.inc_state,
        )

    def __eq__(self, other: object) -> bool:
        if isinstance(other, NativeDbExtraction):
            return super().__eq__(other) and self._extra_state() == other._extra_state()
        return super().__eq__(other)

    def __ne__(self, other: object) -> bool:
        return not self.__eq__(other)

    def _replace(self, **kwds: Any) -> NativeDbExtraction:
        base_vals = [kwds.pop(name, getattr(self, name)) for name in self._fields]
        extra = {
            "raw_tools": kwds.pop("raw_tools", self.raw_tools),
            "transcript_ok": kwds.pop("transcript_ok", self.transcript_ok),
            "record_steps": kwds.pop("record_steps", self.record_steps),
            "model_ctx_limits": kwds.pop("model_ctx_limits", self.model_ctx_limits),
            "first_user_clean_len": kwds.pop("first_user_clean_len", self.first_user_clean_len),
            "inc_state": kwds.pop("inc_state", self.inc_state),
        }
        if kwds:
            raise ValueError(f"Got unexpected field names: {list(kwds)!r}")
        return type(self)(*base_vals, **extra)

    def __copy__(self) -> NativeDbExtraction:
        return self._replace()

    def __repr__(self) -> str:
        base = super().__repr__()[:-1]
        return (
            f"{base}, raw_tools={self.raw_tools!r}, transcript_ok={self.transcript_ok!r}, "
            f"record_steps={self.record_steps!r}, model_ctx_limits={self.model_ctx_limits!r}, "
            f"first_user_clean_len={self.first_user_clean_len!r}, inc_state={self.inc_state!r})"
        )


class ExtractedConversation(NamedTuple):
    conv_id: str
    source_kind: str  # "native_db" | "transcript" | "empty"
    raw_records: list[RawRecord]
    user_msgs: int
    first_user_content: str | None
    step_models: dict[int, int]
    default_enum: int
    first_user_checked: bool
    cacheable: bool
    used_meta_ts: bool
    ctx_limit: int = 0
    compactions: int = 0
    raw_tools: tuple[RawToolCall, ...] | list[RawToolCall] = ()
    model_ctx_limits: dict[str, int] | None = None
    first_user_clean_len: int = 0
    inc_state: dict[str, Any] | None = None


def configure_stdio() -> None:
    """Safely configure UTF-8 stdout/stderr when streams exist (pythonw-safe)."""
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def safe_print(message: str, *, file: Any = None, flush: bool = False) -> None:
    """Print `message` safely even on non-UTF-8 (e.g. Windows cp1252) streams or pythonw."""
    stream = sys.stdout if file is None else file
    if stream is None:
        return
    try:
        print(message, file=stream, flush=flush)
    except UnicodeEncodeError:
        enc = getattr(stream, "encoding", None) or "ascii"
        try:
            fallback = message.encode(enc, errors="replace").decode(enc, errors="replace")
            print(fallback, file=stream, flush=flush)
        except OSError:
            pass
    except OSError:
        pass


def log_stderr(message: str) -> None:
    """Write a diagnostic message to stderr if stderr is available."""
    if sys.stderr is None:
        return
    safe_print(message, file=sys.stderr)


def max_valid_epoch_sec(now_ts: int | float | None = None) -> int:
    """Return shared upper bound for valid record timestamps (now + 366d, capped at 2100-01-01)."""
    now_val = int(time.time()) if now_ts is None else int(now_ts)
    return min(MAX_VALID_EPOCH_SEC, now_val + MAX_FUTURE_TS_SKEW_SEC)


def is_valid_record_ts(ts: Any, *, max_ts: int | None = None) -> bool:
    """Single shared timestamp validator across proto, sources, transcript, pipeline, and db."""
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        return False
    if not math.isfinite(ts):
        return False
    upper = max_valid_epoch_sec() if max_ts is None else max_ts
    return MIN_VALID_EPOCH_SEC <= ts <= upper


def safe_nonneg_int(value: Any) -> int:
    """Convert numeric token counts safely to a non-negative integer."""
    if value is None or isinstance(value, bool):
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError, OverflowError):
        return 0


def has_valid_tokens(entry: dict[str, Any]) -> bool:
    """Return True if a PLANNER_RESPONSE or CHECKPOINT entry carries non-zero token counts."""
    if entry.get("type") not in ("PLANNER_RESPONSE", "CHECKPOINT"):
        return False
    if not any(entry.get(k) is not None for k in TOKEN_FIELDS):
        return False
    inp = safe_nonneg_int(entry.get("input_tokens"))
    cch = safe_nonneg_int(entry.get("cache_read_tokens"))
    out = safe_nonneg_int(entry.get("output_tokens"))
    return (inp + cch + out) > 0
