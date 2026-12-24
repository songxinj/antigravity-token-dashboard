"""Per-conversation extraction orchestrator merging native DB candidates and transcript fallback."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from collector.core.constants import KIND_BROWSER_SUBAGENT, KIND_COMPACTION, KIND_REGULAR
from collector.core.records import (
    ExtractedConversation,
    NativeDbExtraction,
    RawRecord,
    RawToolCall,
    log_stderr,
)
from collector.ingest.native_collect import coerce_native_extraction, collect_native_db_raw
from collector.ingest.native_tools import merge_fallback_tool_calls
from collector.ingest.transcript import _collect_transcript_raw_with_compactions


def _kind_tie_rank(kind: int) -> int:
    """Order same-second step-less records: compaction before post-compaction regular before browser."""
    if kind == KIND_COMPACTION:
        return 0
    if kind == KIND_REGULAR:
        return 1
    if kind == KIND_BROWSER_SUBAGENT:
        return 2
    return 1


def merge_special_and_transcript_records(
    fb_records: list[RawRecord],
    fb_steps: list[int | None],
    special_records: list[RawRecord],
    special_steps: tuple[int | None, ...],
) -> tuple[list[RawRecord], list[ RawRecord]]:
    """Merge regular transcript turns with special DB records preserving causal step order."""
    fb_regular: list[RawRecord] = []
    sortable: list[tuple[int, int, int, int, int, RawRecord]] = []
    seq = 0

    for idx, rec in enumerate(fb_records):
        if rec.kind != KIND_REGULAR:
            continue
        fb_regular.append(rec)
        step_val = fb_steps[idx] if idx < len(fb_steps) else None
        has_step = 0 if step_val is not None else 1
        sortable.append((rec.ts, has_step, step_val or 0, _kind_tie_rank(rec.kind), seq, rec))
        seq += 1

    for idx, rec in enumerate(special_records):
        step_val = special_steps[idx] if idx < len(special_steps) else None
        has_step = 0 if step_val is not None else 1
        sortable.append((rec.ts, has_step, step_val or 0, _kind_tie_rank(rec.kind), seq, rec))
        seq += 1

    sortable.sort(key=lambda item: (item[0], item[1], item[2], item[3], item[4]))
    return fb_regular, [item[5] for item in sortable]


def _invoke_native_collector(
    collect_fn: Callable[..., Any],
    db_path: Path,
    conv_id: str,
    transcript_path: Path | None,
    *,
    need_first_user: bool,
    fallback_meta_ts: int,
    max_valid_ts: int | None,
    prev_extracted: ExtractedConversation | None = None,
    prev_inc_state: dict[str, Any] | None = None,
) -> NativeDbExtraction:
    kwargs: dict[str, Any] = {"need_first_user": need_first_user, "fallback_meta_ts": fallback_meta_ts}
    if max_valid_ts is not None:
        kwargs["max_valid_ts"] = max_valid_ts
    if prev_inc_state is not None:
        kwargs["prev_extracted"] = prev_extracted
        kwargs["prev_inc_state"] = prev_inc_state
    try:
        raw = collect_fn(db_path, conv_id, transcript_path, **kwargs)
    except TypeError:
        kwargs.pop("prev_extracted", None)
        kwargs.pop("prev_inc_state", None)
        try:
            raw = collect_fn(db_path, conv_id, transcript_path, **kwargs)
        except TypeError:
            kwargs.pop("max_valid_ts", None)
            raw = collect_fn(db_path, conv_id, transcript_path, **kwargs)
    return coerce_native_extraction(raw)


class _DbCandidateState:
    """Mutable accumulator across native DB candidates for a single conversation."""

    def __init__(self) -> None:
        self.any_failed = False
        self.used_meta_ts = False
        self.step_models: dict[int, int] = {}
        self.default_enum = 0
        self.user_msgs = 0
        self.ctx_limit = 0
        self.compactions = 0
        self.tools: list[RawToolCall] = []
        self.special_db: NativeDbExtraction | None = None
        self.model_ctx_limits: dict[str, int] = {}

    def absorb(self, res: NativeDbExtraction) -> ExtractedConversation | None:
        if not res.db_ok:
            self.any_failed = True
            return None
        self.used_meta_ts |= res.used_meta_ts
        if res.step_models and not self.step_models:
            self.step_models = res.step_models
        if res.default_enum and not self.default_enum:
            self.default_enum = res.default_enum
        self.user_msgs = max(self.user_msgs, res.user_msgs)
        if res.ctx_limit > 0 and self.ctx_limit == 0:
            self.ctx_limit = res.ctx_limit
        if getattr(res, "model_ctx_limits", None) and not self.model_ctx_limits:
            self.model_ctx_limits = dict(res.model_ctx_limits)
        self.compactions = max(self.compactions, res.compactions)
        if res.raw_tools and len(res.raw_tools) > len(self.tools):
            self.tools = list(res.raw_tools)
        if res.raw_records and (self.special_db is None or len(res.raw_records) > len(self.special_db.raw_records)):
            self.special_db = res
        return None


def _build_special_only_result(
    conv_id: str, state: _DbCandidateState, special: NativeDbExtraction, *,
    fb_user_msgs: int, fb_first_user: str | None, fb_compactions: int,
    fb_tools: list[RawToolCall], fb_clean_len: int,
    first_user_checked: bool, force_uncacheable: bool = False,
) -> ExtractedConversation:
    special_tr_ok = getattr(special, "transcript_ok", True)
    clean_len = fb_clean_len or getattr(special, "first_user_clean_len", 0)
    db_tools = list(special.raw_tools) if special.raw_tools else state.tools
    merged_tools = merge_fallback_tool_calls(db_tools, fb_tools, [])
    return ExtractedConversation(
        conv_id, "native_db", special.raw_records, max(state.user_msgs, special.user_msgs, fb_user_msgs),
        fb_first_user or special.first_user_content, state.step_models, state.default_enum,
        first_user_checked and special_tr_ok, False if force_uncacheable else ((not state.any_failed) and special_tr_ok),
        state.used_meta_ts, state.ctx_limit, max(state.compactions, special.compactions, fb_compactions),
        merged_tools, state.model_ctx_limits or None, clean_len,
    )


def _merge_fallback_with_special(
    conv_id: str,
    state: _DbCandidateState,
    fb_records: list[RawRecord],
    fb_steps: list[int | None],
    fb_user_msgs: int,
    fb_first_user: str | None,
    fb_compactions: int,
    fb_clean_len: int,
    merged_tools: list[RawToolCall],
) -> ExtractedConversation:
    special = state.special_db
    assert special is not None
    fb_regular, merged_recs = merge_special_and_transcript_records(
        fb_records, fb_steps, special.raw_records, getattr(special, "record_steps", ())
    )
    special_tr_ok = getattr(special, "transcript_ok", True)
    return ExtractedConversation(
        conv_id=conv_id,
        source_kind="transcript" if fb_regular else "native_db",
        raw_records=merged_recs,
        user_msgs=max(state.user_msgs, fb_user_msgs),
        first_user_content=fb_first_user or special.first_user_content,
        step_models=state.step_models,
        default_enum=state.default_enum,
        first_user_checked=True,
        cacheable=(not state.any_failed) and special_tr_ok,
        used_meta_ts=state.used_meta_ts,
        ctx_limit=state.ctx_limit,
        compactions=max(state.compactions, special.compactions, fb_compactions),
        raw_tools=merged_tools,
        model_ctx_limits=state.model_ctx_limits or None,
        first_user_clean_len=fb_clean_len or getattr(special, "first_user_clean_len", 0),
    )


def _fallback_on_transcript_error(conv_id: str, state: _DbCandidateState) -> ExtractedConversation:
    if state.special_db is not None:
        return _build_special_only_result(
            conv_id, state, state.special_db, fb_user_msgs=0, fb_first_user=None, fb_compactions=0,
            fb_tools=[], fb_clean_len=0, first_user_checked=False, force_uncacheable=True,
        )
    return ExtractedConversation(
        conv_id, "empty", [], state.user_msgs, None, state.step_models, state.default_enum,
        False, False, state.used_meta_ts, state.ctx_limit, state.compactions, state.tools,
        state.model_ctx_limits or None, 0,
    )


def _extract_transcript_fallback(
    conv_id: str, state: _DbCandidateState, transcript_path: Path | None,
    *, need_first_user: bool, max_valid_ts: int | None,
) -> ExtractedConversation:
    fb_records: list[RawRecord] = []
    fb_steps: list[int | None] = []
    fb_tools: list[RawToolCall] = []
    fb_clean_box: list[int] = []
    fb_user_msgs = fb_compactions = 0
    fb_first_user: str | None = None
    fb_scanned = False

    if transcript_path is not None and transcript_path.is_file():
        try:
            fb_records, fb_user_msgs, fb_first_user, fb_compactions = _collect_transcript_raw_with_compactions(
                transcript_path, step_model_by_idx=state.step_models, default_model_enum=state.default_enum,
                max_valid_ts=max_valid_ts, raw_tools_out=fb_tools, record_steps_out=fb_steps, clean_len_out=fb_clean_box,
            )
            fb_scanned = True
        except Exception as exc:
            log_stderr(f"[警告] 读取 transcript 失败 ({conv_id[:8]}: {exc})，跳过")
            return _fallback_on_transcript_error(conv_id, state)

        fb_clean_len = fb_clean_box[0] if fb_clean_box else 0
        merged_tools = merge_fallback_tool_calls(state.tools, fb_tools, fb_records)
        if state.special_db is not None:
            return _merge_fallback_with_special(
                conv_id, state, fb_records, fb_steps, fb_user_msgs, fb_first_user, fb_compactions, fb_clean_len, merged_tools
            )
        if fb_records:
            return ExtractedConversation(
                conv_id, "transcript", fb_records, max(state.user_msgs, fb_user_msgs), fb_first_user,
                state.step_models, state.default_enum, True, not state.any_failed, state.used_meta_ts,
                state.ctx_limit, max(state.compactions, fb_compactions), merged_tools,
                state.model_ctx_limits or None, fb_clean_len,
            )

    fb_clean_len = fb_clean_box[0] if fb_clean_box else 0
    if state.special_db is not None:
        return _build_special_only_result(
            conv_id, state, state.special_db, fb_user_msgs=fb_user_msgs, fb_first_user=fb_first_user,
            fb_compactions=fb_compactions, fb_tools=fb_tools, fb_clean_len=fb_clean_len,
            first_user_checked=fb_scanned or need_first_user,
        )
    return ExtractedConversation(
        conv_id, "empty", [], max(state.user_msgs, fb_user_msgs), fb_first_user,
        state.step_models, state.default_enum, fb_scanned or need_first_user, not state.any_failed,
        state.used_meta_ts, state.ctx_limit, max(state.compactions, fb_compactions),
        merge_fallback_tool_calls(state.tools, fb_tools, []), state.model_ctx_limits or None, fb_clean_len,
    )


def _extract_single_conversation(
    conv_id: str,
    db_candidates: list[tuple[Path, int, int, int, int]],
    transcript_path: Path | None,
    *,
    need_first_user: bool,
    fallback_meta_ts: int,
    max_valid_ts: int | None = None,
    collect_native_fn: Callable[..., Any] = collect_native_db_raw,
    prev_extracted: ExtractedConversation | None = None,
    prev_inc_state: dict[str, Any] | None = None,
) -> ExtractedConversation:
    """Extract raw stats for one conversation from DB candidates and/or transcript fallback."""
    state = _DbCandidateState()
    allow_inc = len(db_candidates) == 1
    for db_path, *_ in db_candidates:
        res = _invoke_native_collector(
            collect_native_fn, db_path, conv_id, transcript_path,
            need_first_user=need_first_user, fallback_meta_ts=fallback_meta_ts, max_valid_ts=max_valid_ts,
            prev_extracted=prev_extracted if allow_inc else None,
            prev_inc_state=prev_inc_state if allow_inc else None,
        )
        state.absorb(res)
        if res.db_ok and res.raw_records and any(r.kind == KIND_REGULAR for r in res.raw_records):
            tr_ok = getattr(res, "transcript_ok", True)
            return ExtractedConversation(
                conv_id=conv_id,
                source_kind="native_db",
                raw_records=res.raw_records,
                user_msgs=res.user_msgs,
                first_user_content=res.first_user_content,
                step_models=res.step_models,
                default_enum=res.default_enum,
                first_user_checked=need_first_user and tr_ok,
                cacheable=(not state.any_failed) and tr_ok,
                used_meta_ts=state.used_meta_ts,
                ctx_limit=res.ctx_limit,
                compactions=res.compactions,
                raw_tools=list(res.raw_tools) if res.raw_tools else state.tools,
                model_ctx_limits=getattr(res, "model_ctx_limits", None) or None,
                first_user_clean_len=getattr(res, "first_user_clean_len", 0),
                inc_state=getattr(res, "inc_state", None) if (allow_inc and not state.any_failed and tr_ok) else None,
            )
    return _extract_transcript_fallback(
        conv_id, state, transcript_path, need_first_user=need_first_user, max_valid_ts=max_valid_ts
    )
