"""Transcript compaction predicates, binary token precheck, and CHECKPOINT row parsing."""

from __future__ import annotations

import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path
from typing import Any, NamedTuple

from collector.core.constants import (
    COMPACTION_BYTES_MARKERS,
    COMPACTION_CONTENT_MARKERS,
    COMPACTION_PAYLOAD_SCAN_BYTES,
    CONTEXT_COMPACTION_MODEL,
    KIND_COMPACTION,
    MAX_STEP_META_BYTES,
    MERGE_STEP_CHECKPOINT_META_FIELDS,
    MIN_COMPACTION_TOKENS,
    PB_STEP_USAGE,
    PB_USAGE_CACHE_READ_TOKENS,
    PB_USAGE_INPUT_TOKENS,
    PB_USAGE_OUTPUT_TOKENS,
    TRANSCRIPT_READ_CHUNK_BYTES,
    TRANSCRIPT_WHOLE_READ_LIMIT,
    WANTED_GEN_USAGE_FIELDS,
    WANTED_STEP_CHECKPOINT_META_FIELDS,
)
from collector.core.model_norm import normalize_model_name
from collector.core.proto import parse_fields, proto_nonneg_int
from collector.core.records import (
    RawRecord,
    has_valid_tokens,
    is_valid_record_ts,
    safe_nonneg_int,
)
from collector.ingest.titles import slice_first_user_content
from collector.ingest.uris import parse_datetime_utc


class _LiteCheckpointRow(NamedTuple):
    step_key: int | None
    created_at: str
    raw_model: str
    inp: int
    cache_read: int
    out: int


def _scan_stream_for_bytes(fh: Any, size: int, needle: bytes) -> bool:
    if size <= TRANSCRIPT_WHOLE_READ_LIMIT:
        return needle in fh.read()
    overlap = max(0, len(needle) - 1)
    prev_tail = b""
    while chunk := fh.read(TRANSCRIPT_READ_CHUNK_BYTES):
        if needle in (prev_tail + chunk):
            return True
        prev_tail = chunk[-overlap:] if overlap > 0 else b""
    return False


def _file_contains_token_bytes(path: Path, needle: bytes) -> bool:
    """Fast binary check for needle in file using large chunks; re-raises transient OSErrors."""
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return False
    if size == 0:
        return False
    try:
        with open(path, "rb") as fh:
            return _scan_stream_for_bytes(fh, size, needle)
    except FileNotFoundError:
        return False


def _is_real_transcript_compaction(entry: dict[str, Any]) -> bool:
    """Return True if a transcript CHECKPOINT entry represents a real context compaction."""
    tok_sum = (
        safe_nonneg_int(entry.get("input_tokens"))
        + safe_nonneg_int(entry.get("cache_read_tokens"))
        + safe_nonneg_int(entry.get("output_tokens"))
    )
    if tok_sum >= MIN_COMPACTION_TOKENS:
        return True
    content = entry.get("content")
    if isinstance(content, str) and content:
        head = content[:COMPACTION_PAYLOAD_SCAN_BYTES].lower()
        return any(marker in head for marker in COMPACTION_CONTENT_MARKERS)
    return False


def _is_real_db_compaction(meta_blob: Any, payload_prefix: Any) -> bool:
    """Return True if a DB step_type=23 row represents a real context compaction."""
    if isinstance(meta_blob, (bytes, bytearray, memoryview)) and 0 < len(meta_blob) <= MAX_STEP_META_BYTES:
        mf = parse_fields(
            meta_blob,
            wanted=WANTED_STEP_CHECKPOINT_META_FIELDS,
            merge_fields=MERGE_STEP_CHECKPOINT_META_FIELDS,
        )
        f9 = mf.get(PB_STEP_USAGE)
        if isinstance(f9, bytes) and f9:
            u = parse_fields(f9, wanted=WANTED_GEN_USAGE_FIELDS)
            tok_sum = (
                proto_nonneg_int(u.get(PB_USAGE_INPUT_TOKENS))
                + proto_nonneg_int(u.get(PB_USAGE_CACHE_READ_TOKENS))
                + proto_nonneg_int(u.get(PB_USAGE_OUTPUT_TOKENS))
            )
            if tok_sum >= MIN_COMPACTION_TOKENS:
                return True
    if isinstance(payload_prefix, (bytes, bytearray, memoryview)) and payload_prefix:
        low = bytes(payload_prefix[:COMPACTION_PAYLOAD_SCAN_BYTES]).lower()
        return any(marker in low for marker in COMPACTION_BYTES_MARKERS)
    return False


def _try_extract_user_line(raw_line: bytes) -> tuple[str, int] | None:
    try:
        entry = json.loads(raw_line.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(entry, dict) or entry.get("type") != "USER_INPUT":
        return None
    content = entry.get("content")
    if not isinstance(content, str) or not content.strip():
        return None
    return slice_first_user_content(content)


def _try_parse_real_checkpoint_line(raw_line: bytes) -> tuple[dict[str, Any], _LiteCheckpointRow] | None:
    try:
        entry = json.loads(raw_line.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(entry, dict) or entry.get("type") != "CHECKPOINT":
        return None
    if not _is_real_transcript_compaction(entry):
        return None

    step_index = entry.get("step_index")
    step_key = (
        step_index
        if isinstance(step_index, int) and not isinstance(step_index, bool) and step_index >= 0
        else None
    )
    created_str = str(entry.get("created_at") or "").strip()
    inp = safe_nonneg_int(entry.get("input_tokens"))
    cch = safe_nonneg_int(entry.get("cache_read_tokens"))
    out = safe_nonneg_int(entry.get("output_tokens"))
    raw_model = entry.get("model")
    model_str = raw_model.strip() if isinstance(raw_model, str) else ""
    return entry, _LiteCheckpointRow(step_key, created_str, model_str, inp, cch, out)


def _rows_to_checkpoint_records(
    ckpt_rows: list[_LiteCheckpointRow],
    valid_upper: int,
) -> list[tuple[int | None, RawRecord]]:
    records_with_step: list[tuple[int | None, RawRecord]] = []
    for row in ckpt_rows:
        dt = parse_datetime_utc(row.created_at)
        if dt is None:
            continue
        ts = int(dt.timestamp())
        if not is_valid_record_ts(ts, max_ts=valid_upper):
            continue
        model = normalize_model_name(row.raw_model, "", 0) if row.raw_model else CONTEXT_COMPACTION_MODEL
        records_with_step.append(
            (row.step_key, RawRecord(ts, model, row.inp, row.cache_read, row.out, 0, KIND_COMPACTION))
        )
    return records_with_step


def _record_real_checkpoint_hit(
    entry: dict[str, Any],
    row: _LiteCheckpointRow,
    seen_real: set[tuple[int | None, str, int, int, int]],
    seen_ckpt: set[tuple[int | None, str, int, int, int]],
    counts_by_step: dict[int, int],
    ckpt_rows: list[_LiteCheckpointRow],
) -> int:
    dedup_key = (row.step_key, row.created_at, row.inp, row.cache_read, row.out)
    no_step_delta = 0
    if dedup_key not in seen_real:
        seen_real.add(dedup_key)
        if row.step_key is not None:
            counts_by_step[row.step_key] += 1
        else:
            no_step_delta = 1
    if has_valid_tokens(entry) and dedup_key not in seen_ckpt:
        seen_ckpt.add(dedup_key)
        ckpt_rows.append(row)
    return no_step_delta


def _capture_first_user_line(
    raw_line: bytes,
    first_user_box: list[str | None],
    clean_len_out: list[int] | None,
) -> bool:
    parsed_u = _try_extract_user_line(raw_line)
    if parsed_u is None:
        return False
    first_user_box[0] = parsed_u[0]
    if clean_len_out is not None:
        clean_len_out.append(parsed_u[1])
    return True


_TAIL_SIG_BYTES = 256


def _tail_digest(data: bytes) -> str:
    return hashlib.blake2b(data[-_TAIL_SIG_BYTES:], digest_size=8).hexdigest()


class _ScanAccumulator:
    """Mutable state for single-pass or byte-offset incremental checkpoint/user scanning."""

    __slots__ = ("first_user_box", "counts_by_step", "no_step", "ckpt_rows", "seen_real", "seen_ckpt")

    def __init__(self) -> None:
        self.first_user_box: list[str | None] = [None]
        self.counts_by_step: dict[int, int] = defaultdict(int)
        self.no_step = 0
        self.ckpt_rows: list[_LiteCheckpointRow] = []
        self.seen_real: set[tuple[int | None, str, int, int, int]] = set()
        self.seen_ckpt: set[tuple[int | None, str, int, int, int]] = set()


def _export_tr_inc(
    path: Path,
    offset: int,
    tail_sig: str,
    acc: _ScanAccumulator,
    *,
    first_user_checked: bool = False,
) -> dict[str, Any]:
    found = acc.first_user_box[0] is not None
    return {
        "v": 1,
        "path": os.path.normcase(str(path)),
        "offset": offset,
        "tail_sig": tail_sig,
        "first_user_found": found,
        "first_user_checked": bool(first_user_checked or found),
        "ckpt_rows": [list(r) for r in acc.ckpt_rows],
        "counts_by_step": {str(k): v for k, v in acc.counts_by_step.items()},
        "no_step": acc.no_step,
        "seen_real": [list(k) for k in acc.seen_real],
        "seen_ckpt": [list(k) for k in acc.seen_ckpt],
    }


def _restore_accumulator(
    prev_tr_inc: dict[str, Any], prev_first_user: str | None
) -> _ScanAccumulator | None:
    try:
        acc = _ScanAccumulator()
        acc.first_user_box[0] = prev_first_user
        acc.no_step = int(prev_tr_inc["no_step"])
        for k_str, cnt in prev_tr_inc["counts_by_step"].items():
            acc.counts_by_step[int(k_str)] = int(cnt)
        for row in prev_tr_inc["ckpt_rows"]:
            acc.ckpt_rows.append(
                _LiteCheckpointRow(row[0], str(row[1]), str(row[2]), int(row[3]), int(row[4]), int(row[5]))
            )
        for key in prev_tr_inc["seen_real"]:
            acc.seen_real.add((key[0], str(key[1]), int(key[2]), int(key[3]), int(key[4])))
        for key in prev_tr_inc["seen_ckpt"]:
            acc.seen_ckpt.add((key[0], str(key[1]), int(key[2]), int(key[3]), int(key[4])))
        return acc
    except (KeyError, IndexError, TypeError, ValueError):
        return None
