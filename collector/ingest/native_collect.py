"""Native conversation SQLite extraction orchestrator (`collect_native_db_raw` & `collect_native_db`)."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from collector.core.constants import KIND_BROWSER_SUBAGENT, KIND_COMPACTION, NO_WORKSPACE_LABEL
from collector.core.records import (
    ExtractedConversation,
    NativeDbExtraction,
    RawRecord,
    RawToolCall,
    is_valid_record_ts,
    log_stderr,
    max_valid_epoch_sec,
)
from collector.core.sqlite_io import connect_sqlite_ro_with_retry
from collector.ingest.compactions import _merge_db_and_transcript_compactions
from collector.ingest.native_decode import (
    NativeDbTables,
    _decode_gen_metadata_rows_with_limits,
    _pick_nearest_step_ts,
    _pick_nearest_step_ts_by_idx,
)
from collector.ingest.native_incremental import (
    MIN_INCREMENTAL_DB_BYTES,
    _fn_accepts_kwarg,
    build_db_inc_checkpoint,
    try_collect_native_db_incremental,
)
from collector.ingest.native_steps import _read_native_db_tables
from collector.ingest.native_tools import _build_native_tool_calls
from collector.ingest.native_ts_align import _precompute_nearest_valid_ts
from collector.ingest.titles import is_true_subagent, resolve_main_title
from collector.ingest.transcript_scan import _scan_transcript_checkpoints_and_user_status

_STEPLESS_SORT_SENTINEL = 1_000_000_000


def _make_fallback_ts_resolver(
    db_path: Path,
    tables: NativeDbTables,
    sorted_step_idxs: list[int],
    sorted_step_ts: list[tuple[int, int]],
    fallback_meta_ts: int,
    valid_upper: int,
) -> tuple[Callable[..., int | None], list[bool], list[bool]]:
    used_meta_box = [False]
    used_any_box = [False]
    db_mtime_box: list[int | None] = [None]
    nearest_done_box: list[list[int | None] | None] = [None]

    def _resolve(ord_hint: int, *, step_idx: int | None = None, total_ords: int | None = None) -> int | None:
        used_any_box[0] = True
        ts_val: int | None = None
        if step_idx is not None and sorted_step_idxs:
            ts_val = _pick_nearest_step_ts_by_idx(step_idx, sorted_step_idxs, sorted_step_ts)
        if ts_val is None and step_idx is None:
            if nearest_done_box[0] is None and tables.done_step_ts_list:
                nearest_done_box[0] = _precompute_nearest_valid_ts(tables.done_step_ts_list, valid_upper)
            ts_val = _pick_nearest_step_ts(
                ord_hint,
                tables.done_step_ts_list,
                tables.step_ts_by_idx,
                total_ords=total_ords,
                max_valid_ts=valid_upper,
                sorted_step_idxs=sorted_step_idxs,
                sorted_step_ts=sorted_step_ts,
                nearest_done_ts=nearest_done_box[0],
            )
        if ts_val is None:
            used_meta_box[0] = True
            if is_valid_record_ts(fallback_meta_ts, max_ts=valid_upper):
                ts_val = fallback_meta_ts
        if ts_val is None:
            if db_mtime_box[0] is None:
                try:
                    mt = int(os.stat(db_path).st_mtime)
                    db_mtime_box[0] = mt if is_valid_record_ts(mt, max_ts=valid_upper) else 0
                except OSError:
                    db_mtime_box[0] = 0
            if db_mtime_box[0] > 0:
                ts_val = db_mtime_box[0]
        return ts_val if (ts_val is not None and is_valid_record_ts(ts_val, max_ts=valid_upper)) else None

    return _resolve, used_meta_box, used_any_box


def _append_special_db_records(
    tables: NativeDbTables,
    ordered_records: list[tuple[int, int, RawRecord]],
    fallback_resolver: Callable[..., int | None],
) -> dict[int, RawRecord]:
    next_ord = len(ordered_records)
    for step_idx, ts_b, model_b, inp_b, cch_b, out_b in tables.browser_billed:
        resolved_ts = ts_b if ts_b is not None else fallback_resolver(0, step_idx=step_idx)
        if resolved_ts is not None:
            ordered_records.append(
                (step_idx, next_ord, RawRecord(resolved_ts, model_b, inp_b, cch_b, out_b, 0, KIND_BROWSER_SUBAGENT))
            )
            next_ord += 1

    db_compaction_records_by_step: dict[int, RawRecord] = {}
    for step_idx, ts_c, model_c, inp_c, cch_c, out_c in tables.db_compaction_billed:
        resolved_ts = ts_c if ts_c is not None else fallback_resolver(0, step_idx=step_idx)
        if resolved_ts is not None:
            rec_c = RawRecord(resolved_ts, model_c, inp_c, cch_c, out_c, 0, KIND_COMPACTION)
            db_compaction_records_by_step[step_idx] = rec_c
            ordered_records.append((step_idx, next_ord, rec_c))
            next_ord += 1
    return db_compaction_records_by_step


def _invoke_scan_ckpt(
    scan_ckpt_fn: Callable[..., Any],
    transcript_path: Path | None,
    *,
    need_first_user: bool,
    valid_upper: int,
    clean_len_box: list[int],
    prev_extracted: ExtractedConversation | None,
    prev_tr_inc: dict[str, Any] | None,
    tr_inc_box: list[dict[str, Any] | None],
) -> tuple[list[tuple[int | None, RawRecord]], str | None, dict[int, int], int, bool]:
    if _fn_accepts_kwarg(scan_ckpt_fn, "prev_tr_inc"):
        return scan_ckpt_fn(
            transcript_path, need_first_user=need_first_user, max_valid_ts=valid_upper, clean_len_out=clean_len_box,
            prev_tr_inc=prev_tr_inc, prev_first_user=prev_extracted.first_user_content if prev_extracted is not None else None,
            prev_clean_len=prev_extracted.first_user_clean_len if prev_extracted is not None else 0, tr_inc_out=tr_inc_box,
        )
    kwargs: dict[str, Any] = {"need_first_user": need_first_user, "max_valid_ts": valid_upper}
    if _fn_accepts_kwarg(scan_ckpt_fn, "clean_len_out"):
        kwargs["clean_len_out"] = clean_len_box
    return scan_ckpt_fn(transcript_path, **kwargs)


def _is_large_db_for_inc(db_path: Path) -> bool:
    try:
        return int(os.stat(db_path).st_size) >= MIN_INCREMENTAL_DB_BYTES
    except OSError:
        return False


def _finalize_native_extraction(
    db_path: Path,
    transcript_path: Path | None,
    tables: NativeDbTables,
    ordered_records: list[tuple[int, int, RawRecord]],
    db_comp_by_step: dict[int, RawRecord],
    raw_tools: list[RawToolCall],
    latest_ctx_limit: int,
    model_ctx_limits: dict[str, int],
    *,
    used_meta_ts: bool,
    used_any_fallback: bool,
    meta_stats: dict[str, Any] | None,
    need_first_user: bool,
    valid_upper: int,
    scan_ckpt_fn: Callable[..., Any],
    prev_extracted: ExtractedConversation | None,
    prev_inc_state: dict[str, Any] | None,
    max_gen_ref_step: int = -1,
) -> NativeDbExtraction:
    clean_len_box: list[int] = []
    tr_inc_box: list[dict[str, Any] | None] = []
    prev_tr_inc = prev_inc_state.get("tr_inc") if isinstance(prev_inc_state, dict) else None
    ckpt_with_step, first_user, tr_comp_by_step, tr_comp_no_step, transcript_ok = _invoke_scan_ckpt(
        scan_ckpt_fn, transcript_path, need_first_user=need_first_user, valid_upper=valid_upper,
        clean_len_box=clean_len_box, prev_extracted=prev_extracted, prev_tr_inc=prev_tr_inc, tr_inc_box=tr_inc_box,
    )
    extra_ckpts, compactions = _merge_db_and_transcript_compactions(
        db_comp_by_step, ckpt_with_step, tables.db_compaction_steps, tr_comp_by_step, tr_comp_no_step
    )
    next_ord = len(ordered_records)
    for sort_step, tr_rec in extra_ckpts:
        ordered_records.append((sort_step, next_ord, tr_rec))
        next_ord += 1

    ordered_records.sort(key=lambda item: (item[2].ts, item[0], item[1]))
    final_records = [item[2] for item in ordered_records]
    rec_steps = [None if item[0] >= _STEPLESS_SORT_SENTINEL else item[0] for item in ordered_records]
    inc_state = build_db_inc_checkpoint(
        db_path, meta_stats or {}, used_meta_ts=used_meta_ts, all_gen_direct_ts=(not used_any_fallback),
        has_any_reported=(latest_ctx_limit > 0), latest_ctx_limit=latest_ctx_limit, model_ctx_limits=model_ctx_limits,
        tables=tables, db_comp_by_step=db_comp_by_step, raw_records=final_records, raw_tools=raw_tools,
        tr_inc=tr_inc_box[0] if (tr_inc_box and transcript_ok) else None,
        max_gen_ref_step=max_gen_ref_step,
    )
    return NativeDbExtraction(
        True, final_records, tables.user_msgs, first_user, tables.step_model_by_idx, tables.default_model_enum,
        used_meta_ts, latest_ctx_limit, compactions, raw_tools, transcript_ok=transcript_ok, record_steps=rec_steps,
        model_ctx_limits=model_ctx_limits, first_user_clean_len=clean_len_box[0] if clean_len_box else 0, inc_state=inc_state,
    )


def collect_native_db_raw(
    db_path: Path, conv_id: str, transcript_path: Path | None, *,
    need_first_user: bool = False, fallback_meta_ts: int = 0, max_valid_ts: int | None = None,
    open_fn: Callable[..., sqlite3.Connection] = connect_sqlite_ro_with_retry,
    scan_ckpt_fn: Callable[..., Any] = _scan_transcript_checkpoints_and_user_status,
    prev_extracted: ExtractedConversation | None = None,
    prev_inc_state: dict[str, Any] | None = None,
) -> NativeDbExtraction:
    """Read a native conversation SQLite DB in strict ?mode=ro mode into a NativeDbExtraction."""
    del conv_id
    valid_upper = max_valid_epoch_sec() if max_valid_ts is None else max_valid_ts
    if prev_extracted is not None and isinstance(prev_inc_state, dict) and "db_inc" in prev_inc_state:
        inc_res = try_collect_native_db_incremental(
            db_path, transcript_path, prev_extracted=prev_extracted, prev_inc_state=prev_inc_state,
            need_first_user=need_first_user, valid_upper=valid_upper, open_fn=open_fn, scan_ckpt_fn=scan_ckpt_fn,
        )
        if inc_res is not None:
            return inc_res

    meta_stats: dict[str, Any] | None = {} if _is_large_db_for_inc(db_path) else None
    ok, tables, last_exc = _read_native_db_tables(db_path, valid_upper=valid_upper, open_fn=open_fn, meta_stats_out=meta_stats)
    if not ok or tables is None:
        log_stderr(f"[警告] 只读读取原生对话库失败 ({db_path.name}: {last_exc})，尝试跳过/回退")
        return NativeDbExtraction(False, [], 0, None, {}, 0, False, 0, 0)

    sorted_step_ts = sorted((k, v) for k, v in tables.step_ts_by_idx.items() if is_valid_record_ts(v, max_ts=valid_upper))
    sorted_step_idxs = [k for k, _ in sorted_step_ts]
    fallback_resolver, used_meta_box, used_any_box = _make_fallback_ts_resolver(
        db_path, tables, sorted_step_idxs, sorted_step_ts, fallback_meta_ts, valid_upper
    )
    gen_turns: list[tuple[list[int], str, int, int, int]] = []
    ordered_records, latest_ctx_limit, model_ctx_limits = _decode_gen_metadata_rows_with_limits(
        tables, sorted_step_idxs=sorted_step_idxs, sorted_step_ts=sorted_step_ts,
        valid_upper=valid_upper, fallback_resolver=fallback_resolver, gen_turns_out=gen_turns,
    )
    db_comp_by_step = _append_special_db_records(tables, ordered_records, fallback_resolver)
    raw_tools = _build_native_tool_calls(tables, gen_turns, fallback_resolver=fallback_resolver, valid_upper=valid_upper)
    if not ordered_records:
        return NativeDbExtraction(
            True, [], tables.user_msgs, None, tables.step_model_by_idx, tables.default_model_enum,
            used_meta_box[0], latest_ctx_limit, len(tables.db_compaction_steps), raw_tools, model_ctx_limits=model_ctx_limits,
        )
    max_gen_ref_step = max((si for idxs, *_ in gen_turns for si in idxs), default=-1)
    return _finalize_native_extraction(
        db_path, transcript_path, tables, ordered_records, db_comp_by_step, raw_tools, latest_ctx_limit, model_ctx_limits,
        used_meta_ts=used_meta_box[0], used_any_fallback=used_any_box[0], meta_stats=meta_stats,
        need_first_user=need_first_user, valid_upper=valid_upper, scan_ckpt_fn=scan_ckpt_fn,
        prev_extracted=prev_extracted, prev_inc_state=prev_inc_state, max_gen_ref_step=max_gen_ref_step,
    )


def coerce_native_extraction(raw: Any) -> NativeDbExtraction:
    """Coerce a NativeDbExtraction or legacy 7/9/10/11-tuple mock return value safely."""
    if isinstance(raw, NativeDbExtraction):
        return raw
    if len(raw) >= 11:
        return NativeDbExtraction(*raw[:11])
    if len(raw) >= 10:
        return NativeDbExtraction(*raw[:10])
    if len(raw) >= 9:
        return NativeDbExtraction(*raw[:9], ())
    return NativeDbExtraction(*raw[:7], 0, 0, ())


def collect_native_db(
    db_path: Path,
    conv_id: str,
    meta: dict[str, Any] | None,
    transcript_path: Path | None,
    *,
    open_fn: Callable[..., sqlite3.Connection] = connect_sqlite_ro_with_retry,
    scan_ckpt_fn: Callable[..., Any] = _scan_transcript_checkpoints_and_user_status,
) -> tuple[bool, dict[str, Any] | None, list[RawRecord], dict[int, int], int]:
    """Compatibility wrapper reading a native conversation DB into (db_ok, conv_obj, raw_records, ...)."""
    m = meta or {}
    need_first = (not m.get("title") and not m.get("preview")) or bool(m.get("swarm_title"))
    res = coerce_native_extraction(
        collect_native_db_raw(
            db_path, conv_id, transcript_path, need_first_user=need_first,
            fallback_meta_ts=int(m.get("last_mod_ts") or 0), open_fn=open_fn, scan_ckpt_fn=scan_ckpt_fn,
        )
    )
    if not res.db_ok or not res.raw_records:
        return res.db_ok, None, [], res.step_models, res.default_enum

    conv_obj = {
        "id": conv_id,
        "title": resolve_main_title(conv_id, m, res.first_user_content, first_user_clean_len=res.first_user_clean_len),
        "workspace": m.get("workspace") or NO_WORKSPACE_LABEL,
        "workspace_path": m.get("workspace_path", ""),
        "parent": str(m.get("parent", "") or "").strip() if is_true_subagent(m, res.user_msgs) else "",
        "agent": m.get("agent", ""),
        "user_msgs": res.user_msgs,
        "first_ts": min(r.ts for r in res.raw_records),
        "last_ts": max(r.ts for r in res.raw_records),
        "ctx_limit": res.ctx_limit,
        "compactions": res.compactions,
    }
    return True, conv_obj, res.raw_records, res.step_models, res.default_enum
