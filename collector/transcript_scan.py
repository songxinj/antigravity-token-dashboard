"""Fast binary transcript checkpoint scanner, compaction predicates & first USER_INPUT extractor."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, NamedTuple

from collector.metadata import parse_datetime_utc
from collector.models import (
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
    RawRecord,
    has_valid_tokens,
    is_valid_record_ts,
    log_stderr,
    max_valid_epoch_sec,
    normalize_model_name,
    safe_nonneg_int,
)
from collector.proto import parse_fields, proto_nonneg_int


class _LiteCheckpointRow(NamedTuple):
    step_key: int | None
    created_at: str
    raw_model: str
    inp: int
    cache_read: int
    out: int


def _file_contains_token_bytes(path: Path, needle: bytes) -> bool:
    """Fast binary check for needle in file using large chunks (avoids Python line iteration).

    Returns False when the file does not exist or is empty; raises OSError on transient
    permission/read failures so callers never mistake an unreadable file for a clean miss.
    """
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return False
    if size == 0:
        return False
    try:
        with open(path, "rb") as fh:
            if size <= TRANSCRIPT_WHOLE_READ_LIMIT:
                return needle in fh.read()
            overlap = len(needle) - 1
            prev_tail = b""
            while True:
                chunk = fh.read(TRANSCRIPT_READ_CHUNK_BYTES)
                if not chunk:
                    return False
                if needle in (prev_tail + chunk):
                    return True
                prev_tail = chunk[-overlap:] if overlap > 0 else b""
    except FileNotFoundError:
        return False


def _is_real_transcript_compaction(entry: dict[str, Any]) -> bool:
    """Return True if a transcript CHECKPOINT entry represents a real context compaction.

    Uses total tokens `inp + cch + out >= MIN_COMPACTION_TOKENS` (symmetric with native DB)
    or explicit compaction summary markers in `content`, excluding small title checkpoints.
    """
    inp = safe_nonneg_int(entry.get("input_tokens"))
    cch = safe_nonneg_int(entry.get("cache_read_tokens"))
    out = safe_nonneg_int(entry.get("output_tokens"))
    if (inp + cch + out) >= MIN_COMPACTION_TOKENS:
        return True
    content = entry.get("content")
    if isinstance(content, str) and content:
        head = content[:COMPACTION_PAYLOAD_SCAN_BYTES].lower()
        return any(marker in head for marker in COMPACTION_CONTENT_MARKERS)
    return False


def _is_real_db_compaction(meta_blob: Any, payload_prefix: Any) -> bool:
    """Return True if a DB step_type=23 row represents a real context compaction."""
    if (
        isinstance(meta_blob, (bytes, bytearray, memoryview))
        and 0 < len(meta_blob) <= MAX_STEP_META_BYTES
    ):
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
        if any(marker in low for marker in COMPACTION_BYTES_MARKERS):
            return True
    return False


def _scan_transcript_checkpoints_and_user_status(
    transcript_path: Path | None,
    *,
    need_first_user: bool = False,
    max_valid_ts: int | None = None,
) -> tuple[list[tuple[int | None, RawRecord]], str | None, dict[int, int], int, bool]:
    """Extract real-compaction CHECKPOINT records, first USER_INPUT, counts, and read-ok flag.

    Filters non-compaction checkpoints (`< MIN_COMPACTION_TOKENS` without summary markers)
    BEFORE emitting `KIND_COMPACTION` records so DB and transcript paths remain symmetric.
    """
    if transcript_path is None:
        return [], None, {}, 0, True
    try:
        if not transcript_path.is_file():
            return [], None, {}, 0, True
    except OSError as exc:
        log_stderr(f"[警告] 检查 transcript 文件失败 ({transcript_path.name}: {exc})，本次不写入缓存")
        return [], None, {}, 0, False

    try:
        need_ckpt = _file_contains_token_bytes(transcript_path, b'"CHECKPOINT"')
    except OSError as exc:
        log_stderr(f"[警告] 扫描 transcript CHECKPOINT 预检失败 ({transcript_path.name}: {exc})，本次不写入缓存")
        return [], None, {}, 0, False

    if not need_ckpt and not need_first_user:
        return [], None, {}, 0, True

    first_user_content: str | None = None
    seen_ckpt_keys: set[tuple[int | None, str, int, int, int]] = set()
    seen_real_compaction_keys: set[tuple[int | None, str, int, int, int]] = set()
    real_compaction_counts_by_step: dict[int, int] = defaultdict(int)
    real_compaction_no_step_count = 0
    ckpt_rows: list[_LiteCheckpointRow] = []
    read_ok = True

    try:
        with open(transcript_path, "rb") as fh:
            for raw_line in fh:
                if need_first_user and first_user_content is None and b'"USER_INPUT"' in raw_line:
                    try:
                        entry = json.loads(raw_line.decode("utf-8", errors="replace"))
                    except Exception:
                        entry = None
                    if isinstance(entry, dict) and entry.get("type") == "USER_INPUT":
                        content = entry.get("content")
                        if isinstance(content, str) and content.strip():
                            first_user_content = content
                            if not need_ckpt:
                                break

                if need_ckpt and b'"CHECKPOINT"' in raw_line:
                    try:
                        entry = json.loads(raw_line.decode("utf-8", errors="replace"))
                    except Exception:
                        continue
                    if not isinstance(entry, dict) or entry.get("type") != "CHECKPOINT":
                        continue
                    if not _is_real_transcript_compaction(entry):
                        continue

                    step_index = entry.get("step_index")
                    step_key = (
                        step_index
                        if isinstance(step_index, int) and not isinstance(step_index, bool)
                        else None
                    )
                    created_str = str(entry.get("created_at") or "").strip()
                    inp = safe_nonneg_int(entry.get("input_tokens"))
                    cch = safe_nonneg_int(entry.get("cache_read_tokens"))
                    out = safe_nonneg_int(entry.get("output_tokens"))
                    dedup_key = (step_key, created_str, inp, cch, out)

                    if dedup_key not in seen_real_compaction_keys:
                        seen_real_compaction_keys.add(dedup_key)
                        if step_key is not None:
                            real_compaction_counts_by_step[step_key] += 1
                        else:
                            real_compaction_no_step_count += 1

                    if not has_valid_tokens(entry) or dedup_key in seen_ckpt_keys:
                        continue
                    seen_ckpt_keys.add(dedup_key)
                    raw_model = entry.get("model")
                    model_str = raw_model.strip() if isinstance(raw_model, str) else ""
                    ckpt_rows.append(_LiteCheckpointRow(step_key, created_str, model_str, inp, cch, out))
    except Exception as exc:
        read_ok = False
        log_stderr(
            f"[警告] 扫描 transcript CHECKPOINT 失败 ({transcript_path.name}: {exc})，保留已扫描记录"
        )

    if not ckpt_rows:
        return [], first_user_content, dict(real_compaction_counts_by_step), real_compaction_no_step_count, read_ok

    valid_upper = max_valid_epoch_sec() if max_valid_ts is None else max_valid_ts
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

    return (
        records_with_step,
        first_user_content,
        dict(real_compaction_counts_by_step),
        real_compaction_no_step_count,
        read_ok,
    )


def _scan_transcript_checkpoints_and_user_full(
    transcript_path: Path | None,
    *,
    need_first_user: bool = False,
    max_valid_ts: int | None = None,
) -> tuple[list[tuple[int | None, RawRecord]], str | None, dict[int, int], int]:
    """Compatibility 4-tuple wrapper around `_scan_transcript_checkpoints_and_user_status`."""
    records_with_step, first_user_content, counts_by_step, no_step_count, _read_ok = (
        _scan_transcript_checkpoints_and_user_status(
            transcript_path, need_first_user=need_first_user, max_valid_ts=max_valid_ts
        )
    )
    return records_with_step, first_user_content, counts_by_step, no_step_count


def scan_transcript_checkpoints_and_user(
    transcript_path: Path | None,
    *,
    need_first_user: bool = False,
) -> tuple[list[RawRecord], str | None]:
    """Extract real-compaction CHECKPOINT records & optional first USER_INPUT."""
    records_with_step, first_user_content, _, _ = _scan_transcript_checkpoints_and_user_full(
        transcript_path, need_first_user=need_first_user
    )
    return [rec for _, rec in records_with_step], first_user_content


def extract_first_user_content_from_transcript(transcript_path: Path) -> str | None:
    """Read first USER_INPUT content from transcript.jsonl when DB title is missing."""
    if not transcript_path.is_file():
        return None
    try:
        with open(transcript_path, "rb") as fh:
            for raw_line in fh:
                if b'"USER_INPUT"' not in raw_line:
                    continue
                try:
                    entry = json.loads(raw_line.decode("utf-8", errors="replace"))
                except Exception:
                    continue
                if isinstance(entry, dict) and entry.get("type") == "USER_INPUT":
                    content = entry.get("content")
                    if isinstance(content, str) and content.strip():
                        return content
    except Exception as exc:
        log_stderr(f"[警告] 读取 transcript 首条 USER_INPUT 失败 ({transcript_path.name}: {exc})")
        return None
    return None


def collect_checkpoint_records(transcript_path: Path | None) -> list[RawRecord]:
    """Extract token-bearing real-compaction CHECKPOINT entries from transcript.jsonl."""
    records, _ = scan_transcript_checkpoints_and_user(transcript_path, need_first_user=False)
    return records
