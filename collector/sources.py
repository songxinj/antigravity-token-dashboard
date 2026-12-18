"""Per-conversation extraction orchestrator & public facade over discovery/native_db/transcript."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

from collector.discovery import (  # noqa: F401
    BrainArtifacts,
    _db_candidate_sort_key,
    _resolve_transcript_for_conv,
    _stat_file_pair,
    discover_brain_artifacts,
    discover_brain_transcripts,
    discover_conversation_db_candidates,
    discover_conversation_dbs,
)
from collector.models import (
    KIND_REGULAR,
    SQLITE_RETRY_ATTEMPTS,
    SQLITE_RETRY_DELAY_SEC,
    ExtractedConversation,
    NativeDbExtraction,
    RawToolCall,
    log_stderr,
)
from collector.native_db import (  # noqa: F401
    _merge_db_and_transcript_compactions,
    _pick_nearest_step_ts,
    _pick_nearest_step_ts_by_idx,
    coerce_native_extraction,
    collect_native_db,
    collect_native_db_raw,
)
from collector.sqlite_utils import connect_sqlite_ro_with_retry
from collector.transcript import (  # noqa: F401
    _collect_transcript_raw_with_compactions,
    _file_contains_token_bytes,
    _is_real_db_compaction,
    _is_real_transcript_compaction,
    _scan_transcript_checkpoints_and_user_full,
    collect_checkpoint_records,
    collect_transcript,
    collect_transcript_raw,
    extract_first_user_content_from_transcript,
    scan_transcript_checkpoints_and_user,
)


def _connect_sqlite_ro_with_retry(db_path: Path) -> sqlite3.Connection:
    """Open SQLite DB in strict ?mode=ro via shared helper (supports test monkeypatching)."""
    return connect_sqlite_ro_with_retry(
        db_path,
        max_attempts=SQLITE_RETRY_ATTEMPTS,
        base_delay=SQLITE_RETRY_DELAY_SEC,
        linear_backoff=True,
        probe_sql="SELECT 1 FROM sqlite_master LIMIT 1",
        allow_immutable=True,
        connect_fn=sqlite3.connect,
        sleep_fn=time.sleep,
    )


def _extract_single_conversation(
    conv_id: str,
    db_candidates: list[tuple[Path, int, int, int, int]],
    transcript_path: Path | None,
    *,
    need_first_user: bool,
    fallback_meta_ts: int,
    max_valid_ts: int | None = None,
) -> ExtractedConversation:
    """Extract raw stats for one conversation from DB candidates and/or transcript fallback.

    If a native DB yields only `step_type=23/85` (compaction/browser) records with zero
    regular `gen_metadata` records, does NOT block falling back to `transcript.jsonl` for
    regular `PLANNER_RESPONSE` records, merging both without double-counting.
    """
    any_db_failed = False
    used_meta_ts = False
    merged_step_models: dict[int, int] = {}
    merged_default_enum = 0
    best_user_msgs = 0
    best_ctx_limit = 0
    best_db_compactions = 0
    best_db_tools: list[RawToolCall] = []
    best_special_db: NativeDbExtraction | None = None

    for db_path, *_ in db_candidates:
        native_kwargs: dict[str, Any] = {
            "need_first_user": need_first_user,
            "fallback_meta_ts": fallback_meta_ts,
        }
        if max_valid_ts is not None:
            native_kwargs["max_valid_ts"] = max_valid_ts
        try:
            native_raw = collect_native_db_raw(
                db_path, conv_id, transcript_path, **native_kwargs
            )
        except TypeError:
            native_kwargs.pop("max_valid_ts", None)
            native_raw = collect_native_db_raw(
                db_path, conv_id, transcript_path, **native_kwargs
            )
        res = coerce_native_extraction(native_raw)

        if not res.db_ok:
            any_db_failed = True
            continue
        # A candidate with no records can become usable when its summary gains a timestamp.
        used_meta_ts |= res.used_meta_ts
        if res.step_models and not merged_step_models:
            merged_step_models = res.step_models
        if res.default_enum and not merged_default_enum:
            merged_default_enum = res.default_enum
        if res.user_msgs > best_user_msgs:
            best_user_msgs = res.user_msgs
        if res.ctx_limit > 0 and best_ctx_limit == 0:
            best_ctx_limit = res.ctx_limit
        if res.compactions > best_db_compactions:
            best_db_compactions = res.compactions
        if res.raw_tools and len(res.raw_tools) > len(best_db_tools):
            best_db_tools = list(res.raw_tools)

        if res.raw_records:
            if any(r.kind == KIND_REGULAR for r in res.raw_records):
                transcript_ok = getattr(res, "transcript_ok", True)
                return ExtractedConversation(
                    conv_id=conv_id,
                    source_kind="native_db",
                    raw_records=res.raw_records,
                    user_msgs=res.user_msgs,
                    first_user_content=res.first_user_content,
                    step_models=res.step_models,
                    default_enum=res.default_enum,
                    first_user_checked=need_first_user and transcript_ok,
                    cacheable=(not any_db_failed) and transcript_ok,
                    used_meta_ts=used_meta_ts,
                    ctx_limit=res.ctx_limit,
                    compactions=res.compactions,
                    raw_tools=list(res.raw_tools) if res.raw_tools else best_db_tools,
                )
            if best_special_db is None or len(res.raw_records) > len(best_special_db.raw_records):
                best_special_db = res

    fb_user_msgs = 0
    fb_first_user: str | None = None
    fb_compactions = 0
    fb_tools: list[RawToolCall] = []
    fb_scanned = False

    if transcript_path is not None and transcript_path.is_file():
        try:
            fb_records, fb_user_msgs, fb_first_user, fb_compactions = (
                _collect_transcript_raw_with_compactions(
                    transcript_path,
                    step_model_by_idx=merged_step_models,
                    default_model_enum=merged_default_enum,
                    max_valid_ts=max_valid_ts,
                    raw_tools_out=fb_tools,
                )
            )
            fb_scanned = True
        except Exception as exc:
            log_stderr(f"[警告] 读取 transcript 失败 ({conv_id[:8]}: {exc})，跳过")
            if best_special_db is not None:
                return ExtractedConversation(
                    conv_id=conv_id,
                    source_kind="native_db",
                    raw_records=best_special_db.raw_records,
                    user_msgs=max(best_user_msgs, best_special_db.user_msgs),
                    first_user_content=best_special_db.first_user_content,
                    step_models=merged_step_models,
                    default_enum=merged_default_enum,
                    first_user_checked=False,
                    cacheable=False,
                    used_meta_ts=used_meta_ts,
                    ctx_limit=best_ctx_limit,
                    compactions=max(best_db_compactions, best_special_db.compactions),
                    raw_tools=list(best_special_db.raw_tools) if best_special_db.raw_tools else best_db_tools,
                )
            return ExtractedConversation(
                conv_id=conv_id,
                source_kind="empty",
                raw_records=[],
                user_msgs=best_user_msgs,
                first_user_content=None,
                step_models=merged_step_models,
                default_enum=merged_default_enum,
                first_user_checked=False,
                cacheable=False,
                used_meta_ts=used_meta_ts,
                ctx_limit=best_ctx_limit,
                compactions=best_db_compactions,
                raw_tools=best_db_tools,
            )

        merged_tools = best_db_tools if best_db_tools else fb_tools
        if best_special_db is not None:
            fb_regular = [r for r in fb_records if r.kind == KIND_REGULAR]
            merged_records = sorted([*fb_regular, *best_special_db.raw_records], key=lambda r: r.ts)
            special_tr_ok = getattr(best_special_db, "transcript_ok", True)
            return ExtractedConversation(
                conv_id=conv_id,
                source_kind="transcript" if fb_regular else "native_db",
                raw_records=merged_records,
                user_msgs=max(best_user_msgs, fb_user_msgs),
                first_user_content=fb_first_user or best_special_db.first_user_content,
                step_models=merged_step_models,
                default_enum=merged_default_enum,
                first_user_checked=True,
                cacheable=(not any_db_failed) and special_tr_ok,
                used_meta_ts=used_meta_ts,
                ctx_limit=best_ctx_limit,
                compactions=max(best_db_compactions, best_special_db.compactions, fb_compactions),
                raw_tools=merged_tools,
            )

        if fb_records:
            return ExtractedConversation(
                conv_id=conv_id,
                source_kind="transcript",
                raw_records=fb_records,
                user_msgs=max(best_user_msgs, fb_user_msgs),
                first_user_content=fb_first_user,
                step_models=merged_step_models,
                default_enum=merged_default_enum,
                first_user_checked=True,
                cacheable=(not any_db_failed),
                used_meta_ts=used_meta_ts,
                ctx_limit=best_ctx_limit,
                compactions=max(best_db_compactions, fb_compactions),
                raw_tools=merged_tools,
            )

    if best_special_db is not None:
        special_tr_ok = getattr(best_special_db, "transcript_ok", True)
        return ExtractedConversation(
            conv_id=conv_id,
            source_kind="native_db",
            raw_records=best_special_db.raw_records,
            user_msgs=max(best_user_msgs, best_special_db.user_msgs, fb_user_msgs),
            first_user_content=fb_first_user or best_special_db.first_user_content,
            step_models=merged_step_models,
            default_enum=merged_default_enum,
            first_user_checked=(fb_scanned or need_first_user) and special_tr_ok,
            cacheable=(not any_db_failed) and special_tr_ok,
            used_meta_ts=used_meta_ts,
            ctx_limit=best_ctx_limit,
            compactions=max(best_db_compactions, best_special_db.compactions, fb_compactions),
            raw_tools=list(best_special_db.raw_tools) if best_special_db.raw_tools else (best_db_tools or fb_tools),
        )

    return ExtractedConversation(
        conv_id=conv_id,
        source_kind="empty",
        raw_records=[],
        user_msgs=max(best_user_msgs, fb_user_msgs),
        first_user_content=fb_first_user,
        step_models=merged_step_models,
        default_enum=merged_default_enum,
        first_user_checked=fb_scanned or need_first_user,
        cacheable=(not any_db_failed),
        used_meta_ts=used_meta_ts,
        ctx_limit=best_ctx_limit,
        compactions=max(best_db_compactions, fb_compactions),
        raw_tools=best_db_tools or fb_tools,
    )
