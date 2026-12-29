"""Streaming rewind-safe `transcript.jsonl` fallback collector."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from collector.core.constants import (
    CONTEXT_COMPACTION_MODEL,
    KIND_COMPACTION,
    KIND_REGULAR,
    LEGACY_UNRECORDED_MODEL,
    MAX_DUR_SEC,
    MAX_TRANSCRIPT_INTER_TOOL_SEC,
    MAX_TRANSCRIPT_STEP_GAP,
    MIN_DUR_SEC,
    NO_WORKSPACE_LABEL,
    TOOL_STATUS_OK,
)
from collector.core.model_norm import normalize_model_name
from collector.core.records import (
    RawRecord,
    RawToolCall,
    is_valid_record_ts,
    max_valid_epoch_sec,
)
from collector.ingest.titles import is_true_subagent, resolve_main_title
from collector.ingest.transcript_segments import (
    _build_transcript_segments,
    _LiteTranscriptEntry,
)


def _estimate_planner_dur_sec(
    ordered_entries: list[_LiteTranscriptEntry],
    idx: int,
    entry: _LiteTranscriptEntry,
    planner_dt: datetime,
) -> int:
    """Estimate generation duration while capping subsequent inter-tool execution wall time."""
    if (
        entry.entry_type != "PLANNER_RESPONSE"
        or entry.step_index is None
        or entry.num_tools <= 0
        or entry.out <= 0
        or idx + 1 >= len(ordered_entries)
    ):
        return 0

    prev_step_idx = entry.step_index
    last_tool_dt: datetime | None = None
    matched_steps = 0

    for j in range(idx + 1, len(ordered_entries)):
        cand = ordered_entries[j]
        cand_step = cand.step_index
        if cand_step is None or cand.entry_type in ("USER_INPUT", "PLANNER_RESPONSE", "CHECKPOINT"):
            break
        if cand_step <= prev_step_idx or (cand_step - prev_step_idx) > MAX_TRANSCRIPT_STEP_GAP:
            break
        if cand.ts_dt is None:
            break
        # Prevent slow sequential tool executions (>5s inter-tool gap) from inflating generation dur_s.
        if last_tool_dt is not None:
            inter_gap = (cand.ts_dt - last_tool_dt).total_seconds()
            if inter_gap < 0.0 or inter_gap > MAX_TRANSCRIPT_INTER_TOOL_SEC:
                break
        last_tool_dt = cand.ts_dt
        prev_step_idx = cand_step
        matched_steps += 1
        if matched_steps >= entry.num_tools:
            break

    if last_tool_dt is None:
        return 0
    delta = int((last_tool_dt - planner_dt).total_seconds())
    return delta if MIN_DUR_SEC <= delta <= MAX_DUR_SEC else 0


def _append_split_tool_calls(
    raw_tools_out: list[RawToolCall],
    ts: int,
    model: str,
    entry: _LiteTranscriptEntry,
) -> None:
    k = len(entry.tool_names)
    if k <= 0:
        return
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


def _resolve_transcript_entry_model(
    entry: _LiteTranscriptEntry,
    step_models: dict[int, int],
    default_model_enum: int,
) -> tuple[str, int]:
    if entry.entry_type == "CHECKPOINT":
        model = normalize_model_name(entry.model, "", 0) if entry.model else CONTEXT_COMPACTION_MODEL
        return model, KIND_COMPACTION

    inferred_enum = (
        (step_models.get(entry.step_index, 0) if entry.step_index is not None else 0)
        or default_model_enum
    )
    if not entry.model and inferred_enum == 0:
        return LEGACY_UNRECORDED_MODEL, KIND_REGULAR
    model = normalize_model_name(
        entry.model, "", inferred_enum, default_unknown=LEGACY_UNRECORDED_MODEL
    )
    return model, KIND_REGULAR


def _emit_segment_records(
    ordered_entries: list[_LiteTranscriptEntry],
    *,
    step_models: dict[int, int],
    default_model_enum: int,
    valid_upper: int,
    raw_records: list[RawRecord],
    raw_tools_out: list[RawToolCall] | None = None,
    record_steps_out: list[int | None] | None = None,
) -> tuple[int, int]:
    """Emit RawRecords from one ordered segment, returning (user_msgs_delta, compactions_delta)."""
    user_msgs = 0
    compactions = 0

    for idx, entry in enumerate(ordered_entries):
        if entry.entry_type == "USER_INPUT":
            user_msgs += 1
        if entry.entry_type == "CHECKPOINT" and entry.is_real_compaction:
            compactions += 1
        if not entry.has_tokens or (entry.entry_type == "CHECKPOINT" and not entry.is_real_compaction):
            continue
        if entry.ts_dt is None:
            continue

        ts = int(entry.ts_dt.timestamp())
        if not is_valid_record_ts(ts, max_ts=valid_upper):
            continue

        model, rec_kind = _resolve_transcript_entry_model(entry, step_models, default_model_enum)
        dur_s = _estimate_planner_dur_sec(ordered_entries, idx, entry, entry.ts_dt)
        raw_records.append(RawRecord(ts, model, entry.inp, entry.cache_read, entry.out, dur_s, rec_kind))
        if record_steps_out is not None:
            record_steps_out.append(entry.step_index)
        if raw_tools_out is not None and entry.entry_type == "PLANNER_RESPONSE" and entry.tool_names:
            _append_split_tool_calls(raw_tools_out, ts, model, entry)

    return user_msgs, compactions


def _sort_emitted_transcript_outputs(
    raw_records: list[RawRecord],
    emitted_steps: list[int | None],
    emitted_tools: list[RawToolCall] | None,
    *,
    raw_tools_out: list[RawToolCall] | None,
    record_steps_out: list[int | None] | None,
) -> list[RawRecord]:
    if raw_records:
        order = sorted(
            range(len(raw_records)),
            key=lambda i: (raw_records[i].ts, 0 if emitted_steps[i] is not None else 1, emitted_steps[i] or 0, i),
        )
        raw_records = [raw_records[i] for i in order]
        if record_steps_out is not None:
            record_steps_out.extend(emitted_steps[i] for i in order)
    if raw_tools_out is not None and emitted_tools:
        emitted_tools.sort(key=lambda tc: tc.ts)
        raw_tools_out.extend(emitted_tools)
    return raw_records


def _collect_transcript_raw_with_compactions(
    transcript_path: Path,
    *,
    step_model_by_idx: dict[int, int] | None = None,
    default_model_enum: int = 0,
    max_valid_ts: int | None = None,
    raw_tools_out: list[RawToolCall] | None = None,
    record_steps_out: list[int | None] | None = None,
    clean_len_out: list[int] | None = None,
) -> tuple[list[RawRecord], int, str | None, int]:
    """Stream a single transcript.jsonl and return (raw_records, user_msgs, first_user_content, compactions)."""
    segments, no_step_entries, first_user_content = _build_transcript_segments(
        transcript_path, clean_len_out=clean_len_out
    )
    user_msgs = compactions = 0
    raw_records: list[RawRecord] = []
    emitted_steps: list[int | None] = []
    emitted_tools: list[RawToolCall] | None = [] if raw_tools_out is not None else None
    step_models = step_model_by_idx or {}
    valid_upper = max_valid_epoch_sec() if max_valid_ts is None else max_valid_ts

    groups = [[seg[k] for k in sorted(seg.keys())] for seg in segments if seg]
    if no_step_entries:
        groups.append(no_step_entries)
    for ordered_entries in groups:
        u_cnt, c_cnt = _emit_segment_records(
            ordered_entries, step_models=step_models, default_model_enum=default_model_enum,
            valid_upper=valid_upper, raw_records=raw_records, raw_tools_out=emitted_tools,
            record_steps_out=emitted_steps,
        )
        user_msgs += u_cnt
        compactions += c_cnt

    sorted_records = _sort_emitted_transcript_outputs(
        raw_records, emitted_steps, emitted_tools,
        raw_tools_out=raw_tools_out, record_steps_out=record_steps_out,
    )
    return sorted_records, user_msgs, first_user_content, compactions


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
    clean_len_box: list[int] = []
    raw_records, user_msgs, first_user_content, compactions = _collect_transcript_raw_with_compactions(
        transcript_path,
        step_model_by_idx=step_model_by_idx,
        default_model_enum=default_model_enum,
        clean_len_out=clean_len_box,
    )
    if not raw_records:
        return None, []

    m = meta or {}
    clean_len = clean_len_box[0] if clean_len_box else 0
    conv_obj = {
        "id": conv_id,
        "title": resolve_main_title(conv_id, m, first_user_content, first_user_clean_len=clean_len),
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
