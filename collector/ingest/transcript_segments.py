"""Streaming JSONL line parser and rewind-safe transcript segment builder."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

from collector.core.constants import MAX_TRANSCRIPT_STEP_GAP, TOKEN_FIELDS
from collector.core.records import safe_nonneg_int
from collector.ingest.titles import slice_first_user_content
from collector.ingest.transcript_scan import _is_real_transcript_compaction
from collector.ingest.uris import parse_datetime_utc


class _LiteTranscriptEntry(NamedTuple):
    """Memory-lightweight extracted view of a single JSONL transcript line."""

    entry_type: str
    step_index: int | None
    created_at: str
    ts_dt: datetime | None
    model: str
    inp: int
    cache_read: int
    out: int
    has_tokens: bool
    is_real_compaction: bool
    num_tools: int
    content_hash: str
    tool_names: tuple[str, ...] = ()


def _extract_tool_names(tool_calls: Any) -> tuple[int, tuple[str, ...]]:
    if not isinstance(tool_calls, list):
        return 0, ()
    names: list[str] = []
    for tc in tool_calls:
        if not isinstance(tc, dict):
            continue
        tn = tc.get("name") or tc.get("tool")
        if isinstance(tn, str) and tn.strip():
            names.append(tn.strip())
    return len(tool_calls), tuple(names)


def _extract_user_input_meta(
    entry: dict[str, Any],
    *,
    capture_first_user: bool,
    clean_len_out: list[int] | None,
) -> tuple[str | None, str]:
    content = entry.get("content")
    if not isinstance(content, str):
        return None, ""
    first_user: str | None = None
    if capture_first_user and content.strip():
        first_user, clen = slice_first_user_content(content)
        if clean_len_out is not None:
            clean_len_out.append(clen)
    content_hash = hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()[:16]
    return first_user, content_hash


def _parse_lite_transcript_entry(
    raw_line: str,
    *,
    capture_first_user: bool,
    clean_len_out: list[int] | None = None,
) -> tuple[_LiteTranscriptEntry | None, str | None]:
    """Parse one JSONL line into a lightweight tuple, discarding large raw payloads immediately."""
    if not raw_line or raw_line.isspace():
        return None, None
    try:
        entry = json.loads(raw_line)
    except (json.JSONDecodeError, ValueError):
        return None, None
    if not isinstance(entry, dict):
        return None, None

    raw_type = entry.get("type")
    entry_type = str(raw_type) if isinstance(raw_type, str) else ""
    first_user, content_hash = (
        _extract_user_input_meta(entry, capture_first_user=capture_first_user, clean_len_out=clean_len_out)
        if entry_type == "USER_INPUT" else (None, "")
    )
    step_raw = entry.get("step_index")
    step_index = step_raw if (isinstance(step_raw, int) and not isinstance(step_raw, bool) and step_raw >= 0) else None
    created_at = str(entry.get("created_at") or "").strip()
    ts_dt = parse_datetime_utc(created_at) if created_at else None

    is_real_comp = _is_real_transcript_compaction(entry) if entry_type == "CHECKPOINT" else False
    inp, cch, out = (
        safe_nonneg_int(entry.get("input_tokens")),
        safe_nonneg_int(entry.get("cache_read_tokens")),
        safe_nonneg_int(entry.get("output_tokens")),
    )
    has_tok = entry_type in ("PLANNER_RESPONSE", "CHECKPOINT") and any(entry.get(k) is not None for k in TOKEN_FIELDS) and (inp + cch + out) > 0
    raw_model = entry.get("model")
    model_str = raw_model.strip() if isinstance(raw_model, str) else ""
    num_tools, tool_names = _extract_tool_names(entry.get("tool_calls"))
    return (
        _LiteTranscriptEntry(
            entry_type, step_index, created_at, ts_dt, model_str,
            inp, cch, out, has_tok, is_real_comp, num_tools, content_hash, tool_names,
        ),
        first_user,
    )


class _GlobalTranscriptDedup:
    """Global signature sets preventing double-counting across rewound/duplicated JSONL dumps."""

    def __init__(self) -> None:
        self.seen_billed: set[tuple[int | None, str, str, int, int, int]] = set()
        self.seen_user: set[tuple[int | None, str, str]] = set()
        self.seen_ckpt: set[tuple[int | None, str, int, int, int]] = set()

    def should_keep(self, lite: _LiteTranscriptEntry) -> bool:
        if lite.entry_type == "CHECKPOINT" and not lite.is_real_compaction:
            return False
        if lite.entry_type == "USER_INPUT":
            u_sig = (lite.step_index, lite.created_at, lite.content_hash)
            if u_sig in self.seen_user:
                return False
            self.seen_user.add(u_sig)
            return True
        if lite.entry_type == "CHECKPOINT":
            c_sig = (lite.step_index, lite.created_at, lite.inp, lite.cache_read, lite.out)
            if c_sig in self.seen_ckpt:
                return False
            self.seen_ckpt.add(c_sig)
            if lite.has_tokens:
                self.seen_billed.add(
                    (lite.step_index, lite.entry_type, lite.created_at, lite.inp, lite.cache_read, lite.out)
                )
            return True
        if lite.has_tokens:
            b_sig = (lite.step_index, lite.entry_type, lite.created_at, lite.inp, lite.cache_read, lite.out)
            if b_sig in self.seen_billed:
                return False
            self.seen_billed.add(b_sig)
        return True


def _is_rewind_on_new_step(
    step_index: int,
    entry_ts: float | None,
    last_step: int | None,
    last_ts: float | None,
) -> bool:
    if last_step is None or step_index >= last_step:
        return False
    if entry_ts is not None and last_ts is not None:
        if entry_ts < last_ts:
            return False
        # Tolerate same-timestamp out-of-order flushes across adjacent tool/planner steps.
        if entry_ts == last_ts and (last_step - step_index) <= MAX_TRANSCRIPT_STEP_GAP:
            return False
    return True


def _place_in_segments(
    segments: list[dict[int, _LiteTranscriptEntry]],
    last_state: list[Any],  # [last_step_in_seg: int | None, last_ts_in_seg: float | None]
    lite: _LiteTranscriptEntry,
    step_index: int,
) -> None:
    """Insert a step-keyed entry into the active segment or start a new segment on rewind."""
    entry_ts = lite.ts_dt.timestamp() if lite.ts_dt is not None else None
    cur_seg = segments[-1]
    existing = cur_seg.get(step_index)
    last_step, last_ts = last_state[0], last_state[1]

    if existing is None:
        if _is_rewind_on_new_step(step_index, entry_ts, last_step, last_ts):
            segments.append({step_index: lite})
            last_state[0], last_state[1] = step_index, entry_ts
            return
        cur_seg[step_index] = lite
        if last_step is None or step_index >= last_step:
            last_state[0] = step_index
            if entry_ts is not None:
                last_state[1] = entry_ts
        return

    if existing.entry_type == lite.entry_type and existing.entry_type != "USER_INPUT" and not existing.has_tokens and lite.has_tokens:
        cur_seg[step_index] = lite
        if entry_ts is not None and (last_ts is None or entry_ts >= last_ts):
            last_state[1] = entry_ts
        return

    if (
        existing.entry_type == "USER_INPUT" or lite.entry_type == "USER_INPUT"
        or existing.has_tokens or lite.has_tokens
        or (lite.entry_type == "CHECKPOINT" and lite.is_real_compaction)
    ):
        segments.append({step_index: lite})
        last_state[0], last_state[1] = step_index, entry_ts


def _build_transcript_segments(
    transcript_path: Path,
    *,
    clean_len_out: list[int] | None = None,
) -> tuple[list[dict[int, _LiteTranscriptEntry]], list[_LiteTranscriptEntry], str | None]:
    """Stream JSONL into rewind-safe & out-of-order-safe segments with global dedup."""
    segments: list[dict[int, _LiteTranscriptEntry]] = [{}]
    last_state: list[Any] = [None, None]
    no_step_entries: list[_LiteTranscriptEntry] = []
    first_user_content: str | None = None
    dedup = _GlobalTranscriptDedup()

    with open(transcript_path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            lite, maybe_first = _parse_lite_transcript_entry(
                line,
                capture_first_user=(first_user_content is None),
                clean_len_out=clean_len_out if first_user_content is None else None,
            )
            if maybe_first is not None and first_user_content is None:
                first_user_content = maybe_first
            if lite is None or not dedup.should_keep(lite):
                continue
            if lite.step_index is None:
                no_step_entries.append(lite)
            else:
                _place_in_segments(segments, last_state, lite, lite.step_index)

    return segments, no_step_entries, first_user_content
