"""Streaming rewind-safe transcript.jsonl fallback collector."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

from collector.metadata import is_true_subagent, parse_datetime_utc, resolve_main_title
from collector.models import (
    CONTEXT_COMPACTION_MODEL,
    KIND_COMPACTION,
    KIND_REGULAR,
    LEGACY_UNRECORDED_MODEL,
    MAX_DUR_SEC,
    MAX_TRANSCRIPT_STEP_GAP,
    MIN_DUR_SEC,
    NO_WORKSPACE_LABEL,
    TOKEN_FIELDS,
    TOOL_STATUS_OK,
    RawRecord,
    RawToolCall,
    is_valid_record_ts,
    max_valid_epoch_sec,
    normalize_model_name,
    safe_nonneg_int,
)
from collector.transcript_scan import (  # noqa: F401
    _file_contains_token_bytes,
    _is_real_db_compaction,
    _is_real_transcript_compaction,
    _scan_transcript_checkpoints_and_user_full,
    collect_checkpoint_records,
    extract_first_user_content_from_transcript,
    scan_transcript_checkpoints_and_user,
)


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


def _parse_lite_transcript_entry(
    raw_line: str,
    *,
    capture_first_user: bool,
) -> tuple[_LiteTranscriptEntry | None, str | None]:
    """Parse one JSONL line into a lightweight tuple, discarding large raw payloads immediately."""
    if not raw_line.strip():
        return None, None
    try:
        entry = json.loads(raw_line)
    except Exception:
        return None, None
    if not isinstance(entry, dict):
        return None, None

    raw_type = entry.get("type")
    entry_type = str(raw_type) if isinstance(raw_type, str) else ""
    first_user: str | None = None
    content_hash = ""

    if entry_type == "USER_INPUT":
        content = entry.get("content")
        if isinstance(content, str):
            if capture_first_user and content.strip():
                first_user = content
            content_hash = hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()[:16]

    step_index_raw = entry.get("step_index")
    step_index = (
        step_index_raw
        if isinstance(step_index_raw, int) and not isinstance(step_index_raw, bool)
        else None
    )
    created_at = str(entry.get("created_at") or "").strip()
    ts_dt = parse_datetime_utc(created_at) if created_at else None

    is_real_compaction = _is_real_transcript_compaction(entry) if entry_type == "CHECKPOINT" else False
    inp = safe_nonneg_int(entry.get("input_tokens"))
    cache_read = safe_nonneg_int(entry.get("cache_read_tokens"))
    out = safe_nonneg_int(entry.get("output_tokens"))
    has_tok = (
        entry_type in ("PLANNER_RESPONSE", "CHECKPOINT")
        and any(entry.get(k) is not None for k in TOKEN_FIELDS)
        and (inp + cache_read + out) > 0
    )

    raw_model = entry.get("model")
    model_str = raw_model.strip() if isinstance(raw_model, str) else ""
    tool_calls = entry.get("tool_calls")
    num_tools = len(tool_calls) if isinstance(tool_calls, list) else 0
    tool_names: tuple[str, ...] = ()
    if isinstance(tool_calls, list) and tool_calls:
        extracted_names: list[str] = []
        for tc in tool_calls:
            if isinstance(tc, dict):
                tn = tc.get("name") or tc.get("tool")
                if isinstance(tn, str) and tn.strip():
                    extracted_names.append(tn.strip())
        if extracted_names:
            tool_names = tuple(extracted_names)

    return (
        _LiteTranscriptEntry(
            entry_type, step_index, created_at, ts_dt, model_str,
            inp, cache_read, out, has_tok, is_real_compaction, num_tools, content_hash, tool_names,
        ),
        first_user,
    )


def _build_transcript_segments(
    transcript_path: Path,
) -> tuple[list[dict[int, _LiteTranscriptEntry]], list[_LiteTranscriptEntry], str | None]:
    """Stream JSONL into rewind-safe & out-of-order-safe segments with global dedup."""
    segments: list[dict[int, _LiteTranscriptEntry]] = [{}]
    last_step_in_seg: int | None = None
    last_ts_in_seg: float | None = None
    no_step_entries: list[_LiteTranscriptEntry] = []
    first_user_content: str | None = None

    seen_billed_sigs: set[tuple[int | None, str, str, int, int, int]] = set()
    seen_user_sigs: set[tuple[int | None, str, str]] = set()
    seen_real_ckpt_sigs: set[tuple[int | None, str, int, int, int]] = set()

    with open(transcript_path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            lite, maybe_first = _parse_lite_transcript_entry(
                line, capture_first_user=(first_user_content is None)
            )
            if maybe_first is not None and first_user_content is None:
                first_user_content = maybe_first
            if lite is None:
                continue

            if lite.entry_type == "CHECKPOINT" and not lite.is_real_compaction:
                continue

            if lite.entry_type == "USER_INPUT":
                u_sig = (lite.step_index, lite.created_at, lite.content_hash)
                if u_sig in seen_user_sigs:
                    continue
                seen_user_sigs.add(u_sig)
            elif lite.entry_type == "CHECKPOINT":
                c_sig = (lite.step_index, lite.created_at, lite.inp, lite.cache_read, lite.out)
                if c_sig in seen_real_ckpt_sigs:
                    continue
                seen_real_ckpt_sigs.add(c_sig)
                if lite.has_tokens:
                    seen_billed_sigs.add(
                        (lite.step_index, lite.entry_type, lite.created_at, lite.inp, lite.cache_read, lite.out)
                    )
            elif lite.has_tokens:
                b_sig = (lite.step_index, lite.entry_type, lite.created_at, lite.inp, lite.cache_read, lite.out)
                if b_sig in seen_billed_sigs:
                    continue
                seen_billed_sigs.add(b_sig)

            step_index = lite.step_index
            if step_index is None:
                no_step_entries.append(lite)
                continue

            entry_ts = lite.ts_dt.timestamp() if lite.ts_dt is not None else None
            cur_seg = segments[-1]
            existing = cur_seg.get(step_index)

            if existing is None:
                if last_step_in_seg is not None and step_index < last_step_in_seg:
                    is_out_of_order = (
                        entry_ts is not None and last_ts_in_seg is not None and entry_ts < last_ts_in_seg
                    )
                    if is_out_of_order:
                        cur_seg[step_index] = lite
                    else:
                        segments.append({step_index: lite})
                        last_step_in_seg = step_index
                        last_ts_in_seg = entry_ts
                else:
                    cur_seg[step_index] = lite
                    last_step_in_seg = step_index
                    if entry_ts is not None:
                        last_ts_in_seg = entry_ts
            else:
                if (
                    existing.entry_type == lite.entry_type
                    and existing.entry_type != "USER_INPUT"
                    and not existing.has_tokens
                    and lite.has_tokens
                ):
                    cur_seg[step_index] = lite
                    if entry_ts is not None and (last_ts_in_seg is None or entry_ts >= last_ts_in_seg):
                        last_ts_in_seg = entry_ts
                elif (
                    existing.entry_type == "USER_INPUT"
                    or lite.entry_type == "USER_INPUT"
                    or existing.has_tokens
                    or lite.has_tokens
                    or (lite.entry_type == "CHECKPOINT" and lite.is_real_compaction)
                ):
                    segments.append({step_index: lite})
                    last_step_in_seg = step_index
                    last_ts_in_seg = entry_ts

    return segments, no_step_entries, first_user_content


def _emit_segment_records(
    ordered_entries: list[_LiteTranscriptEntry],
    *,
    step_models: dict[int, int],
    default_model_enum: int,
    valid_upper: int,
    raw_records: list[RawRecord],
    raw_tools_out: list[RawToolCall] | None = None,
) -> tuple[int, int]:
    """Emit RawRecords from one ordered segment, returning (user_msgs_delta, compactions_delta)."""
    user_msgs = 0
    compactions = 0
    step_count = len(ordered_entries)

    for idx, entry in enumerate(ordered_entries):
        entry_type = entry.entry_type
        if entry_type == "USER_INPUT":
            user_msgs += 1
        if entry_type == "CHECKPOINT" and entry.is_real_compaction:
            compactions += 1
        if not entry.has_tokens or (entry_type == "CHECKPOINT" and not entry.is_real_compaction):
            continue

        planner_dt = entry.ts_dt
        if planner_dt is None:
            continue
        ts = int(planner_dt.timestamp())
        if not is_valid_record_ts(ts, max_ts=valid_upper):
            continue

        step_idx_val = entry.step_index
        has_step_idx = step_idx_val is not None
        raw_model_str = entry.model

        if entry_type == "CHECKPOINT":
            model = normalize_model_name(raw_model_str, "", 0) if raw_model_str else CONTEXT_COMPACTION_MODEL
            rec_kind = KIND_COMPACTION
        else:
            inferred_enum = (step_models.get(step_idx_val, 0) if has_step_idx else 0) or default_model_enum
            if not raw_model_str and inferred_enum == 0:
                model = LEGACY_UNRECORDED_MODEL
            else:
                model = normalize_model_name(
                    raw_model_str, "", inferred_enum, default_unknown=LEGACY_UNRECORDED_MODEL
                )
            rec_kind = KIND_REGULAR

        dur_s = 0
        if (
            entry_type == "PLANNER_RESPONSE"
            and has_step_idx
            and entry.num_tools > 0
            and entry.out > 0
            and idx + 1 < step_count
        ):
            assert step_idx_val is not None
            prev_step_idx = step_idx_val
            last_tool_dt: datetime | None = None
            matched_steps = 0

            for j in range(idx + 1, step_count):
                cand = ordered_entries[j]
                cand_step = cand.step_index
                if cand_step is None or cand.entry_type in ("USER_INPUT", "PLANNER_RESPONSE", "CHECKPOINT"):
                    break
                if cand_step <= prev_step_idx or (cand_step - prev_step_idx) > MAX_TRANSCRIPT_STEP_GAP:
                    break
                if cand.ts_dt is None:
                    break
                last_tool_dt = cand.ts_dt
                prev_step_idx = cand_step
                matched_steps += 1
                if matched_steps >= entry.num_tools:
                    break

            if last_tool_dt is not None:
                delta = int((last_tool_dt - planner_dt).total_seconds())
                if MIN_DUR_SEC <= delta <= MAX_DUR_SEC:
                    dur_s = delta

        raw_records.append(RawRecord(ts, model, entry.inp, entry.cache_read, entry.out, dur_s, rec_kind))
        if raw_tools_out is not None and entry_type == "PLANNER_RESPONSE" and entry.tool_names:
            k = len(entry.tool_names)
            inp_b, inp_r = divmod(entry.inp, k)
            cch_b, cch_r = divmod(entry.cache_read, k)
            out_b, out_r = divmod(entry.out, k)
            for ti, tname in enumerate(entry.tool_names):
                raw_tools_out.append(
                    RawToolCall(
                        ts,
                        model,
                        tname,
                        0.0,
                        TOOL_STATUS_OK,
                        inp_b + (1 if ti < inp_r else 0),
                        cch_b + (1 if ti < cch_r else 0),
                        out_b + (1 if ti < out_r else 0),
                    )
                )

    return user_msgs, compactions


def _collect_transcript_raw_with_compactions(
    transcript_path: Path,
    *,
    step_model_by_idx: dict[int, int] | None = None,
    default_model_enum: int = 0,
    max_valid_ts: int | None = None,
    raw_tools_out: list[RawToolCall] | None = None,
) -> tuple[list[RawRecord], int, str | None, int]:
    """Stream a single transcript.jsonl and return (raw_records, user_msgs, first_user_content, compactions)."""
    segments, no_step_entries, first_user_content = _build_transcript_segments(transcript_path)

    user_msgs = 0
    compactions = 0
    raw_records: list[RawRecord] = []
    step_models = step_model_by_idx or {}
    valid_upper = max_valid_epoch_sec() if max_valid_ts is None else max_valid_ts

    for seg in segments:
        if seg:
            u_cnt, c_cnt = _emit_segment_records(
                [seg[k] for k in sorted(seg.keys())],
                step_models=step_models,
                default_model_enum=default_model_enum,
                valid_upper=valid_upper,
                raw_records=raw_records,
                raw_tools_out=raw_tools_out,
            )
            user_msgs += u_cnt
            compactions += c_cnt

    if no_step_entries:
        u_cnt, c_cnt = _emit_segment_records(
            no_step_entries,
            step_models=step_models,
            default_model_enum=default_model_enum,
            valid_upper=valid_upper,
            raw_records=raw_records,
            raw_tools_out=raw_tools_out,
        )
        user_msgs += u_cnt
        compactions += c_cnt

    return raw_records, user_msgs, first_user_content, compactions


def collect_transcript_raw(
    transcript_path: Path,
    *,
    step_model_by_idx: dict[int, int] | None = None,
    default_model_enum: int = 0,
) -> tuple[list[RawRecord], int, str | None]:
    """Read a single transcript.jsonl and return (raw_records, user_msgs, first_user_content)."""
    raw_records, user_msgs, first_user_content, _ = _collect_transcript_raw_with_compactions(
        transcript_path, step_model_by_idx=step_model_by_idx, default_model_enum=default_model_enum
    )
    return raw_records, user_msgs, first_user_content


def collect_transcript(
    transcript_path: Path,
    conv_id: str,
    meta: dict[str, Any] | None,
    *,
    step_model_by_idx: dict[int, int] | None = None,
    default_model_enum: int = 0,
) -> tuple[dict[str, Any] | None, list[RawRecord]]:
    """Read a single transcript.jsonl and return (conv_dict, raw_records)."""
    raw_records, user_msgs, first_user_content, compactions = _collect_transcript_raw_with_compactions(
        transcript_path, step_model_by_idx=step_model_by_idx, default_model_enum=default_model_enum
    )
    if not raw_records:
        return None, []

    m = meta or {}
    conv_obj = {
        "id": conv_id,
        "title": resolve_main_title(conv_id, m, first_user_content),
        "workspace": m.get("workspace") or NO_WORKSPACE_LABEL,
        "workspace_path": m.get("workspace_path", ""),
        "parent": str(m.get("parent", "") or "").strip() if is_true_subagent(m, user_msgs) else "",
        "agent": m.get("agent", ""),
        "user_msgs": user_msgs,
        "first_ts": min(r.ts for r in raw_records),
        "last_ts": max(r.ts for r in raw_records),
        "ctx_limit": 0,
        "compactions": compactions,
    }
    return conv_obj, raw_records
