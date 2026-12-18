"""Native SQLite conversation DB reader (step_type 14/15/23/85) & NativeDbExtraction assembly."""

from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path
from typing import Any

from collector.metadata import is_true_subagent, resolve_main_title
from collector.models import (
    COMPACTION_PAYLOAD_SCAN_BYTES,
    CONTEXT_COMPACTION_MODEL,
    KIND_BROWSER_SUBAGENT,
    KIND_COMPACTION,
    MAX_PROTO_BLOB_BYTES,
    MAX_STEP_META_BYTES,
    MAX_TOOL_META_BYTES,
    MERGE_STEP_META_FIELDS,
    MERGE_STEP_SPECIAL_META_FIELDS,
    MERGE_STEP_TOOL_META_FIELDS,
    MIN_COMPACTION_TOKENS,
    NO_WORKSPACE_LABEL,
    PB_STEP_ALT_STARTED_TS,
    PB_STEP_ALT_TS_8,
    PB_STEP_ALT_TS_32,
    PB_STEP_CREATED_TS,
    PB_STEP_MODEL_ENUM,
    PB_STEP_STARTED_TS,
    PB_STEP_TOOL_CALL,
    PB_STEP_USAGE,
    PB_TOOL_CALL_NAME,
    PB_USAGE_CACHE_READ_TOKENS,
    PB_USAGE_INPUT_TOKENS,
    PB_USAGE_MODEL_ENUM,
    PB_USAGE_OUTPUT_TOKENS,
    SQLITE_RETRY_ATTEMPTS,
    SQLITE_RETRY_DELAY_SEC,
    STEP_STATUS_CANCELLED,
    STEP_STATUS_DONE,
    STEP_STATUS_ERROR,
    STEP_STATUS_SUPERSEDED,
    STEP_TYPE_BROWSER_SUBAGENT,
    STEP_TYPE_CHECKPOINT,
    STEP_TYPE_PLANNER_RESPONSE,
    STEP_TYPE_USER_INPUT,
    TOOL_MAX_DUR_SEC,
    TOOL_STATUS_CANCELLED,
    TOOL_STATUS_ERROR,
    TOOL_STATUS_OK,
    TOOL_STATUS_OTHER,
    UNKNOWN_MODEL,
    WANTED_GEN_USAGE_FIELDS,
    WANTED_STEP_META_FIELDS,
    WANTED_STEP_SPECIAL_META_FIELDS,
    WANTED_STEP_TOOL_META_FIELDS,
    WANTED_TOOL_CALL_FIELDS,
    NativeDbExtraction,
    RawRecord,
    is_valid_record_ts,
    log_stderr,
    max_valid_epoch_sec,
    normalize_model_name,
)
from collector.native_db_decode import (  # noqa: F401
    NativeDbTables,
    _build_native_tool_calls,
    _decode_gen_metadata_rows,
    _merge_db_and_transcript_compactions,
    _pick_nearest_step_ts,
    _pick_nearest_step_ts_by_idx,
)
from collector.proto import (
    decode_proto_str,
    parse_fields,
    parse_timestamp_float,
    parse_timestamp_sec,
    proto_nonneg_int,
)
from collector.sqlite_utils import close_sqlite_quietly, connect_sqlite_ro_with_retry
from collector.transcript import _is_real_db_compaction
from collector.transcript_scan import _scan_transcript_checkpoints_and_user_status


def _extract_step_ts_multi(mf: dict[int, int | bytes], valid_upper: int) -> int | None:
    return (
        parse_timestamp_sec(mf.get(PB_STEP_CREATED_TS), max_ts=valid_upper)
        or parse_timestamp_sec(mf.get(PB_STEP_ALT_TS_32), max_ts=valid_upper)
        or parse_timestamp_sec(mf.get(PB_STEP_ALT_TS_8), max_ts=valid_upper)
    )


def _classify_tool_status(status: Any, has_error: bool) -> int:
    if status == STEP_STATUS_CANCELLED:
        return TOOL_STATUS_CANCELLED
    if status == STEP_STATUS_ERROR or has_error:
        return TOOL_STATUS_ERROR
    if status == STEP_STATUS_DONE:
        return TOOL_STATUS_OK
    return TOOL_STATUS_OTHER


def _extract_tool_steps(
    cur: sqlite3.Cursor,
    *,
    has_error_details: bool,
    valid_upper: int,
) -> list[tuple[int, int | None, int, str, float, int]]:
    """Extract tool call metadata (name, timestamps, duration, model_enum, status) from `steps`."""
    err_expr = "(error_details IS NOT NULL AND length(error_details) > 0)" if has_error_details else "0"
    rows = cur.execute(
        f"SELECT idx, status, {err_expr}, metadata FROM steps "
        f"WHERE step_type NOT IN ({STEP_TYPE_USER_INPUT}, {STEP_TYPE_PLANNER_RESPONSE}, {STEP_TYPE_CHECKPOINT}) "
        f"AND metadata IS NOT NULL AND length(metadata) > 0 AND length(metadata) <= ? ORDER BY idx",
        (MAX_TOOL_META_BYTES,),
    ).fetchall()
    out: list[tuple[int, int | None, int, str, float, int]] = []
    for step_idx, status_val, has_err_val, meta_blob in rows:
        if not isinstance(step_idx, int) or not isinstance(meta_blob, (bytes, bytearray, memoryview)):
            continue
        mf = parse_fields(
            meta_blob,
            wanted=WANTED_STEP_TOOL_META_FIELDS,
            merge_fields=MERGE_STEP_TOOL_META_FIELDS,
        )
        f4 = mf.get(PB_STEP_TOOL_CALL)
        if not isinstance(f4, bytes) or not f4:
            continue
        tool_name = decode_proto_str(parse_fields(f4, wanted=WANTED_TOOL_CALL_FIELDS).get(PB_TOOL_CALL_NAME))
        if not tool_name:
            continue

        start_f = (
            parse_timestamp_float(mf.get(PB_STEP_STARTED_TS), max_ts=valid_upper)
            or parse_timestamp_float(mf.get(PB_STEP_ALT_STARTED_TS), max_ts=valid_upper)
            or parse_timestamp_float(mf.get(PB_STEP_CREATED_TS), max_ts=valid_upper)
        )
        end_f = parse_timestamp_float(mf.get(PB_STEP_ALT_TS_8), max_ts=valid_upper)
        dur_s = 0.0
        if start_f is not None and end_f is not None:
            diff = end_f - start_f
            if 0.0 <= diff <= TOOL_MAX_DUR_SEC:
                dur_s = round(diff, 2)

        ts_val = (
            int(start_f)
            if start_f is not None
            else (
                parse_timestamp_sec(mf.get(PB_STEP_ALT_TS_32), max_ts=valid_upper)
                or (int(end_f) if end_f is not None else None)
            )
        )
        model_enum = proto_nonneg_int(mf.get(PB_STEP_MODEL_ENUM))
        status_code = _classify_tool_status(status_val, bool(has_err_val))
        out.append((step_idx, ts_val, model_enum, tool_name, dur_s, status_code))
    return out


def _read_native_db_tables(
    db_path: Path,
    *,
    valid_upper: int,
) -> tuple[bool, NativeDbTables | None, Exception | None]:
    """Read `steps` (14/15/23/85) and `gen_metadata` from a native conversation DB."""
    last_exc: Exception | None = None

    for attempt in range(SQLITE_RETRY_ATTEMPTS):
        conn: sqlite3.Connection | None = None
        step_ts_by_idx: dict[int, int] = {}
        done_step_ts_list: list[int | None] = []
        step_model_by_idx: dict[int, int] = {}
        db_compaction_steps: set[int] = set()
        db_compaction_billed: list[tuple[int, int | None, str, int, int, int]] = []
        browser_billed: list[tuple[int, int | None, str, int, int, int]] = []
        default_model_enum = 0
        user_msgs = 0
        try:
            conn = connect_sqlite_ro_with_retry(
                db_path,
                max_attempts=SQLITE_RETRY_ATTEMPTS,
                base_delay=SQLITE_RETRY_DELAY_SEC,
                linear_backoff=True,
                probe_sql="SELECT 1 FROM sqlite_master LIMIT 1",
                allow_immutable=True,
            )
            cur = conn.cursor()
            step_cols = {
                str(r[1]).lower()
                for r in cur.execute("PRAGMA table_info(steps)").fetchall()
                if len(r) > 1
            }
            has_step_payload = "step_payload" in step_cols
            has_error_details = "error_details" in step_cols

            step_rows = cur.execute(
                "SELECT idx, step_type, status, metadata FROM steps "
                f"WHERE step_type IN ({STEP_TYPE_USER_INPUT}, {STEP_TYPE_PLANNER_RESPONSE}, "
                f"{STEP_TYPE_CHECKPOINT}, {STEP_TYPE_BROWSER_SUBAGENT}) ORDER BY idx"
            ).fetchall()
            ckpt_candidates: list[tuple[int, int, Any]] = []

            for step_idx, step_type, status, meta_blob in step_rows:
                valid_blob = (
                    isinstance(meta_blob, (bytes, bytearray, memoryview))
                    and 0 < len(meta_blob) <= MAX_STEP_META_BYTES
                )
                if step_type == STEP_TYPE_USER_INPUT:
                    user_msgs += 1
                    if valid_blob and isinstance(step_idx, int):
                        mf = parse_fields(
                            meta_blob, wanted=WANTED_STEP_META_FIELDS, merge_fields=MERGE_STEP_META_FIELDS
                        )
                        sec = parse_timestamp_sec(mf.get(PB_STEP_CREATED_TS), max_ts=valid_upper)
                        if sec is not None:
                            step_ts_by_idx[step_idx] = sec
                    continue

                if step_type == STEP_TYPE_CHECKPOINT:
                    if (
                        status in (STEP_STATUS_DONE, STEP_STATUS_SUPERSEDED, STEP_STATUS_CANCELLED)
                        and isinstance(step_idx, int)
                    ):
                        ckpt_candidates.append((step_idx, int(status), meta_blob))
                    continue

                if step_type == STEP_TYPE_BROWSER_SUBAGENT:
                    if isinstance(step_idx, int) and valid_blob:
                        mf = parse_fields(
                            meta_blob,
                            wanted=WANTED_STEP_SPECIAL_META_FIELDS,
                            merge_fields=MERGE_STEP_SPECIAL_META_FIELDS,
                        )
                        ts_b = _extract_step_ts_multi(mf, valid_upper)
                        if ts_b is not None:
                            step_ts_by_idx[step_idx] = ts_b
                        f9 = mf.get(PB_STEP_USAGE)
                        if isinstance(f9, bytes) and f9:
                            u = parse_fields(f9, wanted=WANTED_GEN_USAGE_FIELDS)
                            inp_b = proto_nonneg_int(u.get(PB_USAGE_INPUT_TOKENS))
                            out_b = proto_nonneg_int(u.get(PB_USAGE_OUTPUT_TOKENS))
                            cch_b = proto_nonneg_int(u.get(PB_USAGE_CACHE_READ_TOKENS))
                            if inp_b + cch_b + out_b > 0:
                                model_enum_b = proto_nonneg_int(u.get(PB_USAGE_MODEL_ENUM))
                                fallback_b = (
                                    f"Browser Subagent (enum {model_enum_b})"
                                    if model_enum_b > 0
                                    else UNKNOWN_MODEL
                                )
                                model_b = normalize_model_name("", "", model_enum_b, default_unknown=fallback_b)
                                browser_billed.append((step_idx, ts_b, model_b, inp_b, cch_b, out_b))
                    continue

                # STEP_TYPE_PLANNER_RESPONSE (15)
                ts_val: int | None = None
                if valid_blob:
                    mf = parse_fields(
                        meta_blob, wanted=WANTED_STEP_META_FIELDS, merge_fields=MERGE_STEP_META_FIELDS
                    )
                    sec = parse_timestamp_sec(mf.get(PB_STEP_CREATED_TS), max_ts=valid_upper)
                    if sec is not None:
                        ts_val = sec
                        if isinstance(step_idx, int):
                            step_ts_by_idx[step_idx] = sec
                    f11 = proto_nonneg_int(mf.get(PB_STEP_MODEL_ENUM))
                    if f11 > 0:
                        if isinstance(step_idx, int):
                            step_model_by_idx[step_idx] = f11
                        if default_model_enum == 0:
                            default_model_enum = f11
                if status == STEP_STATUS_DONE:
                    done_step_ts_list.append(ts_val)

            for step_idx, status_val, meta_blob in ckpt_candidates:
                mf = (
                    parse_fields(
                        meta_blob,
                        wanted=WANTED_STEP_SPECIAL_META_FIELDS,
                        merge_fields=MERGE_STEP_SPECIAL_META_FIELDS,
                    )
                    if isinstance(meta_blob, (bytes, bytearray, memoryview))
                    and 0 < len(meta_blob) <= MAX_STEP_META_BYTES
                    else {}
                )
                ts_c = _extract_step_ts_multi(mf, valid_upper)
                if ts_c is not None:
                    step_ts_by_idx[step_idx] = ts_c

                f9 = mf.get(PB_STEP_USAGE)
                u = parse_fields(f9, wanted=WANTED_GEN_USAGE_FIELDS) if isinstance(f9, bytes) and f9 else {}
                inp_c = proto_nonneg_int(u.get(PB_USAGE_INPUT_TOKENS))
                out_c = proto_nonneg_int(u.get(PB_USAGE_OUTPUT_TOKENS))
                cch_c = proto_nonneg_int(u.get(PB_USAGE_CACHE_READ_TOKENS))
                tok_sum_c = inp_c + cch_c + out_c

                is_real = tok_sum_c >= MIN_COMPACTION_TOKENS
                if (
                    not is_real
                    and status_val in (STEP_STATUS_DONE, STEP_STATUS_SUPERSEDED)
                    and has_step_payload
                ):
                    p_row = cur.execute(
                        "SELECT substr(step_payload, 1, ?) FROM steps WHERE idx = ?",
                        (COMPACTION_PAYLOAD_SCAN_BYTES, step_idx),
                    ).fetchone()
                    if _is_real_db_compaction(None, p_row[0] if p_row else None):
                        is_real = True

                if not is_real:
                    continue

                db_compaction_steps.add(step_idx)
                if tok_sum_c > 0:
                    model_enum_c = (
                        proto_nonneg_int(u.get(PB_USAGE_MODEL_ENUM))
                        or proto_nonneg_int(mf.get(PB_STEP_MODEL_ENUM))
                    )
                    model_c = normalize_model_name(
                        "", "", model_enum_c, default_unknown=CONTEXT_COMPACTION_MODEL
                    )
                    db_compaction_billed.append((step_idx, ts_c, model_c, inp_c, cch_c, out_c))

            gen_rows = cur.execute(
                "SELECT data FROM gen_metadata WHERE data IS NOT NULL AND length(data) <= ? ORDER BY idx",
                (MAX_PROTO_BLOB_BYTES,),
            ).fetchall()

            if not gen_rows and not step_model_by_idx:
                extra_steps = cur.execute(
                    "SELECT idx, metadata FROM steps "
                    f"WHERE step_type != {STEP_TYPE_PLANNER_RESPONSE} AND metadata IS NOT NULL ORDER BY idx"
                ).fetchall()
                for step_idx, meta_blob in extra_steps:
                    if (
                        isinstance(meta_blob, (bytes, bytearray, memoryview))
                        and 0 < len(meta_blob) <= MAX_STEP_META_BYTES
                    ):
                        f11 = proto_nonneg_int(
                            parse_fields(
                                meta_blob,
                                wanted=WANTED_STEP_META_FIELDS,
                                merge_fields=MERGE_STEP_META_FIELDS,
                            ).get(PB_STEP_MODEL_ENUM)
                        )
                        if f11 > 0:
                            if isinstance(step_idx, int):
                                step_model_by_idx[step_idx] = f11
                            if default_model_enum == 0:
                                default_model_enum = f11

            tool_steps = _extract_tool_steps(
                cur, has_error_details=has_error_details, valid_upper=valid_upper
            )

            return (
                True,
                NativeDbTables(
                    step_ts_by_idx, done_step_ts_list, step_model_by_idx, db_compaction_steps,
                    db_compaction_billed, browser_billed, default_model_enum, user_msgs, gen_rows,
                    tool_steps,
                ),
                None,
            )
        except sqlite3.OperationalError as exc:
            last_exc = exc
            msg = str(exc).lower()
            if attempt < SQLITE_RETRY_ATTEMPTS - 1 and ("locked" in msg or "busy" in msg):
                time.sleep(SQLITE_RETRY_DELAY_SEC * (attempt + 1))
                continue
            break
        except Exception as exc:
            last_exc = exc
            break
        finally:
            close_sqlite_quietly(conn)

    return False, None, last_exc


def collect_native_db_raw(
    db_path: Path,
    conv_id: str,
    transcript_path: Path | None,
    *,
    need_first_user: bool = False,
    fallback_meta_ts: int = 0,
    max_valid_ts: int | None = None,
) -> NativeDbExtraction:
    """Read a native conversation SQLite DB in strict ?mode=ro mode into a NativeDbExtraction."""
    valid_upper = max_valid_epoch_sec() if max_valid_ts is None else max_valid_ts
    ok, tables, last_exc = _read_native_db_tables(db_path, valid_upper=valid_upper)
    if not ok or tables is None:
        log_stderr(f"[警告] 只读读取原生对话库失败 ({db_path.name}: {last_exc})，尝试跳过/回退")
        return NativeDbExtraction(False, [], 0, None, {}, 0, False, 0, 0)

    sorted_step_ts = sorted(
        (k, v) for k, v in tables.step_ts_by_idx.items() if is_valid_record_ts(v, max_ts=valid_upper)
    )
    sorted_step_idxs = [k for k, _ in sorted_step_ts]
    used_meta_ts = False
    db_mtime_ts: int | None = None

    def _resolve_fallback_ts(
        ord_hint: int, *, step_idx: int | None = None, total_ords: int | None = None
    ) -> int | None:
        nonlocal used_meta_ts, db_mtime_ts
        ts_val: int | None = None
        if step_idx is not None and sorted_step_idxs:
            ts_val = _pick_nearest_step_ts_by_idx(step_idx, sorted_step_idxs, sorted_step_ts)
        if ts_val is None and step_idx is None:
            ts_val = _pick_nearest_step_ts(
                ord_hint, tables.done_step_ts_list, tables.step_ts_by_idx, total_ords=total_ords, max_valid_ts=valid_upper
            )
        if ts_val is None:
            # Mark as external-timestamp dependent so adding/updating summaries.last_mod_ts invalidates cache.
            used_meta_ts = True
            if is_valid_record_ts(fallback_meta_ts, max_ts=valid_upper):
                ts_val = fallback_meta_ts
        if ts_val is None:
            if db_mtime_ts is None:
                try:
                    mt = int(os.stat(db_path).st_mtime)
                    db_mtime_ts = mt if is_valid_record_ts(mt, max_ts=valid_upper) else 0
                except OSError:
                    db_mtime_ts = 0
            if db_mtime_ts > 0:
                ts_val = db_mtime_ts
        return ts_val if (ts_val is not None and is_valid_record_ts(ts_val, max_ts=valid_upper)) else None

    gen_turns: list[tuple[list[int], str, int, int, int]] = []
    ordered_records, latest_ctx_limit = _decode_gen_metadata_rows(
        tables,
        sorted_step_idxs=sorted_step_idxs,
        sorted_step_ts=sorted_step_ts,
        valid_upper=valid_upper,
        fallback_resolver=_resolve_fallback_ts,
        gen_turns_out=gen_turns,
    )
    next_ord = len(ordered_records)

    for step_idx, ts_b, model_b, inp_b, cch_b, out_b in tables.browser_billed:
        resolved_ts = ts_b if ts_b is not None else _resolve_fallback_ts(0, step_idx=step_idx)
        if resolved_ts is not None:
            ordered_records.append(
                (step_idx, next_ord, RawRecord(resolved_ts, model_b, inp_b, cch_b, out_b, 0, KIND_BROWSER_SUBAGENT))
            )
            next_ord += 1

    db_compaction_records_by_step: dict[int, RawRecord] = {}
    for step_idx, ts_c, model_c, inp_c, cch_c, out_c in tables.db_compaction_billed:
        resolved_ts = ts_c if ts_c is not None else _resolve_fallback_ts(0, step_idx=step_idx)
        if resolved_ts is not None:
            rec_c = RawRecord(resolved_ts, model_c, inp_c, cch_c, out_c, 0, KIND_COMPACTION)
            db_compaction_records_by_step[step_idx] = rec_c
            ordered_records.append((step_idx, next_ord, rec_c))
            next_ord += 1

    raw_tools = _build_native_tool_calls(
        tables, gen_turns, fallback_resolver=_resolve_fallback_ts, valid_upper=valid_upper
    )

    if not ordered_records:
        return NativeDbExtraction(
            True, [], tables.user_msgs, None, tables.step_model_by_idx, tables.default_model_enum,
            used_meta_ts, latest_ctx_limit, len(tables.db_compaction_steps), raw_tools,
        )

    ckpt_records_with_step, first_user_content, tr_comp_by_step, tr_comp_no_step, transcript_ok = (
        _scan_transcript_checkpoints_and_user_status(
            transcript_path, need_first_user=need_first_user, max_valid_ts=valid_upper
        )
    )
    extra_ckpts, compactions = _merge_db_and_transcript_compactions(
        db_compaction_records_by_step, ckpt_records_with_step, tables.db_compaction_steps, tr_comp_by_step, tr_comp_no_step
    )
    for sort_step, tr_rec in extra_ckpts:
        ordered_records.append((sort_step, next_ord, tr_rec))
        next_ord += 1

    ordered_records.sort(key=lambda item: (item[2].ts, item[0], item[1]))
    return NativeDbExtraction(
        True, [item[2] for item in ordered_records], tables.user_msgs, first_user_content,
        tables.step_model_by_idx, tables.default_model_enum, used_meta_ts, latest_ctx_limit, compactions, raw_tools,
        transcript_ok=transcript_ok,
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
) -> tuple[bool, dict[str, Any] | None, list[RawRecord], dict[int, int], int]:
    """Compatibility wrapper reading a native conversation DB into (db_ok, conv_obj, raw_records, ...)."""
    m = meta or {}
    need_first = (not m.get("title") and not m.get("preview")) or bool(m.get("swarm_title"))
    res = coerce_native_extraction(
        collect_native_db_raw(
            db_path, conv_id, transcript_path,
            need_first_user=need_first, fallback_meta_ts=int(m.get("last_mod_ts") or 0),
        )
    )
    if not res.db_ok or not res.raw_records:
        return res.db_ok, None, [], res.step_models, res.default_enum

    conv_obj = {
        "id": conv_id,
        "title": resolve_main_title(conv_id, m, res.first_user_content),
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
