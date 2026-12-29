"""Timestamp alignment and nearest-neighbor resolvers for native SQLite records."""

from __future__ import annotations

import bisect
from collections.abc import Sequence

from collector.core.records import is_valid_record_ts, max_valid_epoch_sec


def _pick_nearest_step_ts_by_idx(
    step_idx: int,
    sorted_step_idxs: list[int],
    sorted_step_ts: list[tuple[int, int]],
) -> int | None:
    """Binary-search the closest step timestamp to `step_idx` (tie-breaks to preceding step)."""
    if not sorted_step_idxs:
        return None
    pos = bisect.bisect_left(sorted_step_idxs, step_idx)
    if pos < len(sorted_step_idxs) and sorted_step_idxs[pos] == step_idx:
        return sorted_step_ts[pos][1]
    left = sorted_step_ts[pos - 1] if pos > 0 else None
    right = sorted_step_ts[pos] if pos < len(sorted_step_ts) else None
    if left is None:
        return right[1] if right is not None else None
    if right is None:
        return left[1]
    return left[1] if (step_idx - left[0]) <= (right[0] - step_idx) else right[1]


def _search_done_step_ts(
    ord_i: int,
    done_step_ts_list: Sequence[int | None],
    total_ords: int | None,
    valid_upper: int,
    *,
    nearest_done_ts: Sequence[int | None] | None = None,
) -> int | None:
    """Resolve ordinal timestamp via proportional center with O(1) precomputed or symmetric fallback."""
    n_done = len(done_step_ts_list)
    if n_done == 0:
        return None
    if total_ords is not None and total_ords > 0 and total_ords != n_done:
        center = 0 if total_ords == 1 else round(ord_i * (n_done - 1) / (total_ords - 1))
    else:
        center = ord_i
    center = max(0, min(center, n_done - 1))

    if nearest_done_ts is not None and center < len(nearest_done_ts):
        return nearest_done_ts[center]

    cand0 = done_step_ts_list[center]
    if cand0 is not None and is_valid_record_ts(cand0, max_ts=valid_upper):
        return cand0
    for offset in range(1, n_done):
        left_idx = center - offset
        if left_idx >= 0:
            cand = done_step_ts_list[left_idx]
            if cand is not None and is_valid_record_ts(cand, max_ts=valid_upper):
                return cand
        right_idx = center + offset
        if right_idx < n_done:
            cand = done_step_ts_list[right_idx]
            if cand is not None and is_valid_record_ts(cand, max_ts=valid_upper):
                return cand
    return None


def _pick_nearest_step_ts(
    ord_i: int,
    done_step_ts_list: Sequence[int | None],
    step_ts_by_idx: dict[int, int],
    *,
    step_idx: int | None = None,
    total_ords: int | None = None,
    max_valid_ts: int | None = None,
    sorted_step_idxs: list[int] | None = None,
    sorted_step_ts: list[tuple[int, int]] | None = None,
    nearest_done_ts: Sequence[int | None] | None = None,
) -> int | None:
    """Find the nearest valid timestamp using step_idx first, else proportional ordinal alignment."""
    valid_upper = max_valid_epoch_sec() if max_valid_ts is None else max_valid_ts
    if step_idx is not None and step_ts_by_idx:
        exact = step_ts_by_idx.get(step_idx)
        if exact is not None and is_valid_record_ts(exact, max_ts=valid_upper):
            return exact
        if sorted_step_idxs is not None and sorted_step_ts is not None:
            if sorted_step_idxs:
                return _pick_nearest_step_ts_by_idx(step_idx, sorted_step_idxs, sorted_step_ts)
        else:
            sorted_items = sorted(
                (k, v) for k, v in step_ts_by_idx.items() if is_valid_record_ts(v, max_ts=valid_upper)
            )
            if sorted_items:
                return _pick_nearest_step_ts_by_idx(step_idx, [k for k, _ in sorted_items], sorted_items)

    if done_step_ts_list:
        found = _search_done_step_ts(
            ord_i, done_step_ts_list, total_ords, valid_upper, nearest_done_ts=nearest_done_ts
        )
        if found is not None:
            return found

    if sorted_step_ts is not None:
        return max((v for _, v in sorted_step_ts), default=None)
    if step_ts_by_idx:
        valid_vals = [v for v in step_ts_by_idx.values() if is_valid_record_ts(v, max_ts=valid_upper)]
        if valid_vals:
            return max(valid_vals)
    return None


def _precompute_nearest_valid_ts(ts_seq: Sequence[int | None], valid_upper: int) -> list[int | None]:
    """Filter out invalid timestamps and precompute nearest neighbor for every index in O(N)."""
    cleaned = [
        v if (v is not None and is_valid_record_ts(v, max_ts=valid_upper)) else None
        for v in ts_seq
    ]
    return _precompute_nearest_direct_ts(cleaned)


def _precompute_nearest_direct_ts(direct_ts_seq: Sequence[int | None]) -> list[int | None]:
    """Precompute nearest non-None timestamp for every position in O(N) (left wins ties)."""
    n = len(direct_ts_seq)
    if n == 0:
        return []
    # Left pass tracks closest preceding index; right pass tracks closest following index.
    left_idx = [-1] * n
    last_seen = -1
    for i, val in enumerate(direct_ts_seq):
        if val is not None:
            last_seen = i
        left_idx[i] = last_seen

    right_idx = [-1] * n
    next_seen = -1
    for i in range(n - 1, -1, -1):
        if direct_ts_seq[i] is not None:
            next_seen = i
        right_idx[i] = next_seen

    resolved: list[int | None] = [None] * n
    for i in range(n):
        cur = direct_ts_seq[i]
        if cur is not None:
            resolved[i] = cur
            continue
        li, ri = left_idx[i], right_idx[i]
        if li == -1:
            resolved[i] = direct_ts_seq[ri] if ri != -1 else None
        elif ri == -1 or (i - li) <= (ri - i):
            # Tie-break strictly to left neighbor to match symmetric bidirectional scan semantics.
            resolved[i] = direct_ts_seq[li]
        else:
            resolved[i] = direct_ts_seq[ri]
    return resolved


__all__ = [
    "_pick_nearest_step_ts",
    "_pick_nearest_step_ts_by_idx",
    "_precompute_nearest_direct_ts",
    "_precompute_nearest_valid_ts",
    "_search_done_step_ts",
]
