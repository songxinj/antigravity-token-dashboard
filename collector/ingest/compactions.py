"""Two-pass exact-then-proximity deduplication of native DB and transcript compactions."""

from __future__ import annotations

from collector.core.records import RawRecord

_COMPACTION_DEDUP_TS_WINDOW_SEC = 120


def _same_tokens(a: RawRecord, b: RawRecord) -> bool:
    return a.inp == b.inp and a.cache_read == b.cache_read and a.out == b.out


def _match_exact_step_compactions(
    db_by_step: dict[int, RawRecord],
    ckpt_with_step: list[tuple[int | None, RawRecord]],
    deduped: list[bool],
    matched_db_steps: set[int],
) -> None:
    """Pass 1a: exact token match on identical step_key."""
    for i, (step_key, tr_rec) in enumerate(ckpt_with_step):
        if step_key is None or step_key in matched_db_steps:
            continue
        db_rec = db_by_step.get(step_key)
        if db_rec is not None and _same_tokens(tr_rec, db_rec):
            matched_db_steps.add(step_key)
            deduped[i] = True


def _find_closest_unmatched_db_step(
    tr_rec: RawRecord,
    db_by_step: dict[int, RawRecord],
    matched_db_steps: set[int],
) -> int | None:
    best_step: int | None = None
    best_diff: int | None = None
    for db_step, db_rec in db_by_step.items():
        if db_step in matched_db_steps or not _same_tokens(tr_rec, db_rec):
            continue
        diff = abs(tr_rec.ts - db_rec.ts)
        if diff <= _COMPACTION_DEDUP_TS_WINDOW_SEC and (best_diff is None or diff < best_diff):
            best_diff, best_step = diff, db_step
    return best_step


def _match_stepless_compactions(
    db_by_step: dict[int, RawRecord],
    ckpt_with_step: list[tuple[int | None, RawRecord]],
    deduped: list[bool],
    matched_db_steps: set[int],
) -> int:
    """Pass 1b: exact token match for step-less transcript checkpoints within proximity window."""
    matched_no_step = 0
    for i, (step_key, tr_rec) in enumerate(ckpt_with_step):
        if deduped[i] or step_key is not None:
            continue
        best_step = _find_closest_unmatched_db_step(tr_rec, db_by_step, matched_db_steps)
        if best_step is not None:
            matched_db_steps.add(best_step)
            deduped[i] = True
            matched_no_step += 1
    return matched_no_step


def _find_closest_tr_ckpt_for_step(
    db_step: int,
    db_rec: RawRecord,
    ckpt_with_step: list[tuple[int | None, RawRecord]],
    deduped: list[bool],
) -> int | None:
    best_idx: int | None = None
    best_diff: int | None = None
    for i, (step_key, tr_rec) in enumerate(ckpt_with_step):
        if deduped[i] or step_key != db_step:
            continue
        diff = abs(tr_rec.ts - db_rec.ts)
        if diff <= _COMPACTION_DEDUP_TS_WINDOW_SEC and (best_diff is None or diff < best_diff):
            best_diff, best_idx = diff, i
    return best_idx


def _merge_db_and_transcript_compactions(
    db_compaction_records_by_step: dict[int, RawRecord],
    ckpt_records_with_step: list[tuple[int | None, RawRecord]],
    db_compaction_steps: set[int],
    tr_compaction_counts_by_step: dict[int, int],
    tr_compaction_no_step_count: int,
) -> tuple[list[tuple[int, RawRecord]], int]:
    """Two-pass exact-then-proximity compaction dedup preventing rewind swallow & step-less dup."""
    deduped = [False] * len(ckpt_records_with_step)
    matched_db_steps: set[int] = set()

    _match_exact_step_compactions(
        db_compaction_records_by_step, ckpt_records_with_step, deduped, matched_db_steps
    )
    matched_no_step_count = _match_stepless_compactions(
        db_compaction_records_by_step, ckpt_records_with_step, deduped, matched_db_steps
    )

    # Pass 2: timestamp proximity match ONLY for still-unmatched DB steps.
    for db_step, db_rec in db_compaction_records_by_step.items():
        if db_step in matched_db_steps:
            continue
        best_idx = _find_closest_tr_ckpt_for_step(db_step, db_rec, ckpt_records_with_step, deduped)
        if best_idx is not None:
            matched_db_steps.add(db_step)
            deduped[best_idx] = True

    extra_records = [
        (step_key if step_key is not None else 1_000_000_000, tr_rec)
        for i, (step_key, tr_rec) in enumerate(ckpt_records_with_step)
        if not deduped[i]
    ]
    all_steps = db_compaction_steps | set(tr_compaction_counts_by_step.keys())
    compactions = max(0, tr_compaction_no_step_count - matched_no_step_count)
    for s_idx in all_steps:
        compactions += max(1 if s_idx in db_compaction_steps else 0, tr_compaction_counts_by_step.get(s_idx, 0))
    return extra_records, compactions
