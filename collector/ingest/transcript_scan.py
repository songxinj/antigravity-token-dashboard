"""Single-pass binary transcript checkpoint scanner and byte-offset incremental tail reader."""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

from collector.core.constants import TRANSCRIPT_WHOLE_READ_LIMIT
from collector.core.records import RawRecord, log_stderr, max_valid_epoch_sec
from collector.ingest.transcript_compaction import (  # noqa: F401
    _TAIL_SIG_BYTES, _LiteCheckpointRow, _ScanAccumulator, _capture_first_user_line,
    _export_tr_inc, _file_contains_token_bytes, _is_real_db_compaction,
    _is_real_transcript_compaction, _record_real_checkpoint_hit, _restore_accumulator,
    _rows_to_checkpoint_records, _scan_stream_for_bytes, _tail_digest,
    _try_extract_user_line, _try_parse_real_checkpoint_line,
)

_USER_NEEDLE = b'"USER_INPUT"'
_CKPT_NEEDLE = b'"CHECKPOINT"'
_USER_TYPE_RE = re.compile(rb'"type"\s*:\s*"USER_INPUT"')
_CKPT_TYPE_RE = re.compile(rb'"type"\s*:\s*"CHECKPOINT"')


def _scan_bytes_buffer(
    data: bytes, acc: _ScanAccumulator, *, need_first_user: bool, need_ckpt: bool, clean_len_out: list[int] | None
) -> None:
    """Scan an in-memory bytes buffer via C-level bytes.find() and type-field precheck."""
    n = len(data)
    if need_first_user and acc.first_user_box[0] is None:
        pos = 0
        while pos < n:
            hit = data.find(_USER_NEEDLE, pos)
            if hit < 0:
                break
            ls, le = data.rfind(b"\n", 0, hit) + 1, data.find(b"\n", hit)
            end = le if le >= 0 else n
            line = data[ls:end]
            if _USER_TYPE_RE.search(line) and _capture_first_user_line(line, acc.first_user_box, clean_len_out):
                break
            pos = end + 1

    if not need_ckpt:
        return
    pos = 0
    while pos < n:
        hit = data.find(_CKPT_NEEDLE, pos)
        if hit < 0:
            break
        ls, le = data.rfind(b"\n", 0, hit) + 1, data.find(b"\n", hit)
        end = le if le >= 0 else n
        line = data[ls:end]
        if _CKPT_TYPE_RE.search(line):
            parsed_c = _try_parse_real_checkpoint_line(line)
            if parsed_c is not None:
                acc.no_step += _record_real_checkpoint_hit(
                    parsed_c[0], parsed_c[1], acc.seen_real, acc.seen_ckpt, acc.counts_by_step, acc.ckpt_rows
                )
        pos = end + 1


def _scan_transcript_stream(
    fh: Any, acc: _ScanAccumulator, *, need_first_user: bool, need_ckpt: bool, clean_len_out: list[int] | None
) -> None:
    for raw_line in fh:
        if need_first_user and acc.first_user_box[0] is None and _USER_NEEDLE in raw_line and _USER_TYPE_RE.search(raw_line):
            if _capture_first_user_line(raw_line, acc.first_user_box, clean_len_out) and not need_ckpt:
                break
        if not need_ckpt or _CKPT_NEEDLE not in raw_line or not _CKPT_TYPE_RE.search(raw_line):
            continue
        parsed_c = _try_parse_real_checkpoint_line(raw_line)
        if parsed_c is not None:
            acc.no_step += _record_real_checkpoint_hit(
                parsed_c[0], parsed_c[1], acc.seen_real, acc.seen_ckpt, acc.counts_by_step, acc.ckpt_rows
            )


def _apply_incremental_delta(
    transcript_path: Path, offset: int, anchor: bytes, delta: bytes, acc: _ScanAccumulator,
    *, need_first_user: bool, prev_checked: bool, prev_clean_len: int, clean_len_out: list[int] | None,
) -> tuple[_ScanAccumulator, dict[str, Any]]:
    # Export tr_inc strictly at the newline-aligned prefix, then scan any partial trailing line into acc.
    last_nl = delta.rfind(b"\n")
    complete = delta[: last_nl + 1] if last_nl >= 0 else b""
    need_fu_delta = bool(need_first_user and acc.first_user_box[0] is None)
    if complete:
        _scan_bytes_buffer(
            complete, acc, need_first_user=need_fu_delta, need_ckpt=True,
            clean_len_out=clean_len_out if need_fu_delta else None,
        )
    new_offset = offset + len(complete)
    new_tail = (anchor + complete)[-_TAIL_SIG_BYTES:] if complete else anchor
    exported = _export_tr_inc(
        transcript_path, new_offset, _tail_digest(new_tail), acc,
        first_user_checked=prev_checked or need_first_user,
    )
    if len(complete) < len(delta):
        need_fu_tail = bool(need_first_user and acc.first_user_box[0] is None)
        _scan_bytes_buffer(
            delta[len(complete) :], acc, need_first_user=need_fu_tail, need_ckpt=True,
            clean_len_out=clean_len_out if need_fu_tail else None,
        )
    if clean_len_out is not None and not clean_len_out and prev_clean_len > 0:
        clean_len_out.append(prev_clean_len)
    return acc, exported


def _try_incremental_tail_scan(
    transcript_path: Path, file_size: int, *, need_first_user: bool,
    prev_tr_inc: dict[str, Any] | None, prev_first_user: str | None,
    prev_clean_len: int, clean_len_out: list[int] | None,
) -> tuple[_ScanAccumulator, dict[str, Any]] | None:
    """Read only appended bytes when the 256B tail anchor matches; else return None."""
    if not isinstance(prev_tr_inc, dict) or prev_tr_inc.get("v") != 1:
        return None
    if prev_tr_inc.get("path") != os.path.normcase(str(transcript_path)):
        return None
    offset, tail_sig = prev_tr_inc.get("offset"), prev_tr_inc.get("tail_sig")
    if not isinstance(offset, int) or offset <= 0 or file_size < offset or not isinstance(tail_sig, str):
        return None
    prev_found = bool(prev_tr_inc.get("first_user_found"))
    prev_checked = bool(prev_tr_inc.get("first_user_checked") or prev_found)
    if need_first_user and ((not prev_checked) or (prev_found and prev_first_user is None)):
        return None
    acc = _restore_accumulator(prev_tr_inc, prev_first_user if prev_found else None)
    if acc is None:
        return None

    tail_start = max(0, offset - _TAIL_SIG_BYTES)
    with open(transcript_path, "rb") as fh:
        fh.seek(tail_start)
        anchor = fh.read(offset - tail_start)
        if len(anchor) != (offset - tail_start) or _tail_digest(anchor) != tail_sig:
            return None
        if file_size == offset:
            if clean_len_out is not None and prev_clean_len > 0:
                clean_len_out.append(prev_clean_len)
            return acc, prev_tr_inc
        delta = fh.read()
    return _apply_incremental_delta(
        transcript_path, offset, anchor, delta, acc,
        need_first_user=need_first_user, prev_checked=prev_checked,
        prev_clean_len=prev_clean_len, clean_len_out=clean_len_out,
    )


def _read_and_scan_handle(
    fh: Any, transcript_path: Path, file_size: int, acc: _ScanAccumulator,
    *, need_first_user: bool, need_ckpt: bool, clean_len_out: list[int] | None,
) -> dict[str, Any] | None:
    if file_size <= TRANSCRIPT_WHOLE_READ_LIMIT and callable(getattr(fh, "read", None)):
        data = fh.read()
        last_nl = data.rfind(b"\n")
        aligned = last_nl + 1 if last_nl >= 0 else 0
        # Export tr_inc strictly at the newline-aligned prefix before scanning any partial trailing line.
        if aligned > 0:
            _scan_bytes_buffer(data[:aligned], acc, need_first_user=need_first_user, need_ckpt=need_ckpt, clean_len_out=clean_len_out)
        tr_inc = (
            _export_tr_inc(transcript_path, aligned, _tail_digest(data[:aligned]), acc, first_user_checked=need_first_user)
            if (need_ckpt and aligned > 0) else None
        )
        if aligned < len(data):
            _scan_bytes_buffer(data[aligned:], acc, need_first_user=need_first_user, need_ckpt=need_ckpt, clean_len_out=clean_len_out)
        return tr_inc
    _scan_transcript_stream(fh, acc, need_first_user=need_first_user, need_ckpt=need_ckpt, clean_len_out=clean_len_out)
    return None


def _scan_full_single_pass(
    transcript_path: Path, file_size: int, *, need_first_user: bool, need_ckpt: bool,
    clean_len_out: list[int] | None, log_fn: Callable[[str], None],
) -> tuple[_ScanAccumulator, bool, dict[str, Any] | None]:
    acc, read_ok, new_tr_inc = _ScanAccumulator(), True, None
    try:
        with open(transcript_path, "rb") as fh:
            new_tr_inc = _read_and_scan_handle(
                fh, transcript_path, file_size, acc,
                need_first_user=need_first_user, need_ckpt=need_ckpt, clean_len_out=clean_len_out,
            )
    except OSError as exc:
        read_ok = False
        log_fn(f"[警告] 扫描 transcript CHECKPOINT 失败 ({transcript_path.name}: {exc})，保留已扫描记录")
    return acc, read_ok, new_tr_inc


def _precheck_transcript(
    transcript_path: Path, contains_fn: Callable[[Path, bytes], bool] | None,
    need_first_user: bool, log_fn: Callable[[str], None],
) -> tuple[int, bool, bool]:
    """Return (file_size, need_ckpt, ok); file_size == -1 signals early empty-ok return."""
    try:
        st = transcript_path.stat()
    except FileNotFoundError:
        return -1, False, True
    except OSError as exc:
        log_fn(f"[警告] 扫描 transcript CHECKPOINT 预检失败 ({transcript_path.name}: {exc})，本次不写入缓存")
        return -1, False, False
    if not stat.S_ISREG(st.st_mode) or st.st_size == 0:
        return -1, False, True
    if contains_fn is None:
        return int(st.st_size), True, True
    try:
        need_ckpt = contains_fn(transcript_path, _CKPT_NEEDLE)
    except OSError as exc:
        log_fn(f"[警告] 扫描 transcript CHECKPOINT 预检失败 ({transcript_path.name}: {exc})，本次不写入缓存")
        return -1, False, False
    if not need_ckpt and not need_first_user:
        return -1, False, True
    return int(st.st_size), need_ckpt, True


def _scan_transcript_checkpoints_and_user_status(
    transcript_path: Path | None, *, need_first_user: bool = False, max_valid_ts: int | None = None,
    contains_fn: Callable[[Path, bytes], bool] | None = None, log_fn: Callable[[str], None] = log_stderr,
    clean_len_out: list[int] | None = None, prev_tr_inc: dict[str, Any] | None = None,
    prev_first_user: str | None = None, prev_clean_len: int = 0,
    tr_inc_out: list[dict[str, Any] | None] | None = None,
) -> tuple[list[tuple[int | None, RawRecord]], str | None, dict[int, int], int, bool]:
    """Single-pass (or byte-offset incremental) CHECKPOINT & first USER_INPUT extractor."""
    if transcript_path is None:
        return [], None, {}, 0, True
    file_size, need_ckpt, pre_ok = _precheck_transcript(transcript_path, contains_fn, need_first_user, log_fn)
    if file_size < 0:
        return [], None, {}, 0, pre_ok

    inc_hit: tuple[_ScanAccumulator, dict[str, Any]] | None = None
    if contains_fn is None and prev_tr_inc is not None:
        try:
            inc_hit = _try_incremental_tail_scan(
                transcript_path, file_size, need_first_user=need_first_user, prev_tr_inc=prev_tr_inc,
                prev_first_user=prev_first_user, prev_clean_len=prev_clean_len, clean_len_out=clean_len_out,
            )
        except OSError:
            inc_hit = None

    if inc_hit is not None:
        acc, new_tr_inc, read_ok = inc_hit[0], inc_hit[1], True
    else:
        acc, read_ok, new_tr_inc = _scan_full_single_pass(
            transcript_path, file_size, need_first_user=need_first_user, need_ckpt=need_ckpt,
            clean_len_out=clean_len_out, log_fn=log_fn,
        )

    if tr_inc_out is not None:
        tr_inc_out.append(new_tr_inc if read_ok else None)
    if not acc.ckpt_rows:
        return [], acc.first_user_box[0], dict(acc.counts_by_step), acc.no_step, read_ok
    valid_upper = max_valid_epoch_sec() if max_valid_ts is None else max_valid_ts
    return _rows_to_checkpoint_records(acc.ckpt_rows, valid_upper), acc.first_user_box[0], dict(acc.counts_by_step), acc.no_step, read_ok


def _scan_transcript_checkpoints_and_user_full(
    transcript_path: Path | None, *, need_first_user: bool = False, max_valid_ts: int | None = None,
    contains_fn: Callable[[Path, bytes], bool] | None = None, log_fn: Callable[[str], None] = log_stderr,
) -> tuple[list[tuple[int | None, RawRecord]], str | None, dict[int, int], int]:
    """Compatibility 4-tuple wrapper around `_scan_transcript_checkpoints_and_user_status`."""
    recs, first_user, counts_by_step, no_step_count, _ok = _scan_transcript_checkpoints_and_user_status(
        transcript_path, need_first_user=need_first_user, max_valid_ts=max_valid_ts,
        contains_fn=contains_fn, log_fn=log_fn,
    )
    return recs, first_user, counts_by_step, no_step_count


def scan_transcript_checkpoints_and_user(
    transcript_path: Path | None, *, need_first_user: bool = False
) -> tuple[list[RawRecord], str | None]:
    """Extract real-compaction CHECKPOINT records & optional first USER_INPUT."""
    recs_with_step, first_user, _, _ = _scan_transcript_checkpoints_and_user_full(
        transcript_path, need_first_user=need_first_user
    )
    return [rec for _, rec in recs_with_step], first_user


def _find_first_user_in_stream(fh: Any) -> str | None:
    for raw_line in fh:
        if _USER_NEEDLE not in raw_line:
            continue
        parsed = _try_extract_user_line(raw_line)
        if parsed is not None:
            return parsed[0]
    return None


def extract_first_user_content_from_transcript(transcript_path: Path) -> str | None:
    """Read bounded first USER_INPUT content from transcript.jsonl when DB title is missing."""
    if not transcript_path.is_file():
        return None
    try:
        with open(transcript_path, "rb") as fh:
            return _find_first_user_in_stream(fh)
    except OSError as exc:
        log_stderr(f"[警告] 读取 transcript 首条 USER_INPUT 失败 ({transcript_path.name}: {exc})")
    return None


def collect_checkpoint_records(transcript_path: Path | None) -> list[RawRecord]:
    """Extract token-bearing real-compaction CHECKPOINT entries from transcript.jsonl."""
    return scan_transcript_checkpoints_and_user(transcript_path, need_first_user=False)[0]
