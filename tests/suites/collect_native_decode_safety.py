"""Regression tests for native_decode.py & native_ts_align.py safety, O(N) alignment, and boundaries."""

from __future__ import annotations

import unittest

from collector.core.constants import (
    MAX_CTX_LIMIT_TOKENS,
    MIN_CTX_LIMIT_TOKENS,
    PB_CTX_INFO_LIMIT,
    PB_ERR_INFO_FLAG,
    PB_GEN_STREAM_ERROR,
    PB_GEN_WRAPPED,
    PB_USAGE_INPUT_TOKENS,
    PB_USAGE_OUTPUT_TOKENS,
    PB_W9_CONTEXT_INFO,
    PB_W9_TIMESTAMP,
    PB_WRAPPED_ERROR_INFO,
    PB_WRAPPED_STREAM_DUR,
    PB_WRAPPED_TIMING_CTX,
    PB_WRAPPED_TTFT,
    PB_WRAPPED_USAGE,
)
from collector.ingest import native_decode as nd
from collector.ingest import native_ts_align as nts
from tests.helpers.collect_fixtures import (
    build_gen_blob,
    enc_duration as pb_dur,
    enc_field_bytes as pb_bytes,
    enc_field_varint as pb_varint,
    enc_timestamp as pb_ts,
)

_TS0 = 1_795_000_000
_VALID_UPPER = 1_900_000_000


def _empty_tables(
    gen_rows: list[tuple[bytes]],
    *,
    step_ts_by_idx: dict[int, int] | None = None,
    done_step_ts_list: list[int | None] | None = None,
) -> nd.NativeDbTables:
    return nd.NativeDbTables(
        step_ts_by_idx or {},
        done_step_ts_list or [],
        {},
        set(),
        [],
        [],
        0,
        0,
        gen_rows,
    )


def _reference_bidirectional_nearest(seq: list[int | None]) -> list[int | None]:
    """O(N^2) oracle matching original symmetric scan (left wins exact distance ties)."""
    n = len(seq)
    out: list[int | None] = []
    for pos, cur in enumerate(seq):
        if cur is not None:
            out.append(cur)
            continue
        found: int | None = None
        for offset in range(1, n):
            left, right = pos - offset, pos + offset
            if left >= 0 and seq[left] is not None:
                found = seq[left]
                break
            if right < n and seq[right] is not None:
                found = seq[right]
                break
        out.append(found)
    return out


class NativeDecodeSafetyTests(unittest.TestCase):
    def test_native_db_tables_tool_steps_default_is_immutable_tuple(self) -> None:
        t1 = _empty_tables([])
        t2 = _empty_tables([])
        self.assertIsInstance(t1.tool_steps, tuple)
        self.assertEqual(t1.tool_steps, ())
        self.assertEqual(t2.tool_steps, ())
        with self.assertRaises(AttributeError):
            t1.tool_steps.append((1, _TS0, 0, "tool", 0.1, 0))  # type: ignore[attr-defined]

    def test_precompute_nearest_direct_ts_matches_bidirectional_oracle_including_ties(self) -> None:
        cases: list[list[int | None]] = [
            [],
            [None],
            [None, None, None],
            [_TS0],
            [None, None, _TS0 + 10, None, None],
            [_TS0 + 1, None, _TS0 + 3],  # exact tie at pos=1 -> left wins
            [_TS0 + 1, None, None, _TS0 + 4],  # pos=1->left, pos=2->right
            [None, _TS0 + 2, None, None, None, _TS0 + 6, None, _TS0 + 8, None],
        ]
        for seq in cases:
            self.assertEqual(nts._precompute_nearest_direct_ts(seq), _reference_bidirectional_nearest(seq), msg=repr(seq))

    def test_decode_gen_metadata_rows_uses_o_n_nearest_and_preserves_left_tie_break(self) -> None:
        # 5 rows: [ts=100, None, None, None, ts=500] -> pos 1->100, pos 2 (tie)->100 (left!), pos 3->500.
        blobs = [
            (build_gen_blob(emb_ts=_TS0 + 100, inp=10, out=5),),
            (build_gen_blob(emb_ts=None, inp=11, out=5),),
            (build_gen_blob(emb_ts=None, inp=12, out=5),),
            (build_gen_blob(emb_ts=None, inp=13, out=5),),
            (build_gen_blob(emb_ts=_TS0 + 500, inp=14, out=5),),
        ]
        tables = _empty_tables(blobs)
        fb_calls: list[int] = []
        ordered, _lim, _by_model = nd._decode_gen_metadata_rows_with_limits(
            tables,
            sorted_step_idxs=[],
            sorted_step_ts=[],
            valid_upper=_VALID_UPPER,
            fallback_resolver=lambda oi, **_kw: (fb_calls.append(oi), _TS0 + 999)[1],
        )
        self.assertEqual([rec.ts for _, _, rec in ordered], [_TS0 + 100, _TS0 + 100, _TS0 + 100, _TS0 + 500, _TS0 + 500])
        self.assertEqual(fb_calls, [])

        # All-None direct_ts must still delegate to fallback_resolver cleanly in O(N).
        all_none = _empty_tables([(build_gen_blob(emb_ts=None, inp=10, out=5),) for _ in range(3)])
        ordered2, _, _ = nd._decode_gen_metadata_rows_with_limits(
            all_none,
            sorted_step_idxs=[],
            sorted_step_ts=[],
            valid_upper=_VALID_UPPER,
            fallback_resolver=lambda oi, **_kw: _TS0 + 700 + oi,
        )
        self.assertEqual([rec.ts for _, _, rec in ordered2], [_TS0 + 700, _TS0 + 701, _TS0 + 702])

    def test_pick_nearest_step_ts_reuses_presorted_arrays_with_exact_parity(self) -> None:
        step_map = {10: _TS0 + 100, 20: _TS0 + 200, 30: _TS0 + 300, 40: 999}  # 999 invalid ts
        sorted_items = sorted((k, v) for k, v in step_map.items() if v >= 1_000_000_000)
        sorted_idxs = [k for k, _ in sorted_items]

        # Exact match, equidistant tie (15 -> left=10), closer right (18 -> 20), and fallback max when step_idx=None.
        for s_idx in (10, 15, 18, 25, 99, None):
            uncached = nts._pick_nearest_step_ts(0, [], step_map, step_idx=s_idx, max_valid_ts=_VALID_UPPER)
            cached = nts._pick_nearest_step_ts(
                0, [], step_map, step_idx=s_idx, max_valid_ts=_VALID_UPPER,
                sorted_step_idxs=sorted_idxs, sorted_step_ts=sorted_items,
            )
            self.assertEqual(cached, uncached, msg=f"step_idx={s_idx}")
        self.assertEqual(
            nts._pick_nearest_step_ts(0, [], step_map, step_idx=15, max_valid_ts=_VALID_UPPER,
                                      sorted_step_idxs=sorted_idxs, sorted_step_ts=sorted_items),
            _TS0 + 100,
        )
        self.assertEqual(
            nts._pick_nearest_step_ts(0, [], step_map, step_idx=None, max_valid_ts=_VALID_UPPER,
                                      sorted_step_idxs=sorted_idxs, sorted_step_ts=sorted_items),
            _TS0 + 300,
        )

    def test_extract_timing_ctx_and_duration_reject_malformed_types_negatives_and_overflows(self) -> None:
        # Non-bytes / empty / bytearray / memoryview inputs to _extract_timing_and_ctx
        self.assertEqual(nd._extract_timing_and_ctx(None, _VALID_UPPER), (None, 0))
        self.assertEqual(nd._extract_timing_and_ctx(12345, _VALID_UPPER), (None, 0))
        self.assertEqual(nd._extract_timing_and_ctx(b"", _VALID_UPPER), (None, 0))

        # Signed negative int64 (-1) and out-of-range context limits must clamp to 0; valid boundary accepted.
        neg_ctx_blob = pb_bytes(PB_W9_TIMESTAMP, pb_ts(_TS0)) + pb_bytes(
            PB_W9_CONTEXT_INFO, pb_varint(PB_CTX_INFO_LIMIT, (1 << 64) - 1)
        )
        self.assertEqual(nd._extract_timing_and_ctx(memoryview(neg_ctx_blob), _VALID_UPPER), (_TS0, 0))

        over_ctx_blob = pb_bytes(
            PB_W9_CONTEXT_INFO, pb_varint(PB_CTX_INFO_LIMIT, MAX_CTX_LIMIT_TOKENS + 1)
        )
        self.assertEqual(nd._extract_timing_and_ctx(over_ctx_blob, _VALID_UPPER), (None, 0))

        ok_ctx_blob = pb_bytes(PB_W9_TIMESTAMP, pb_ts(_TS0)) + pb_bytes(
            PB_W9_CONTEXT_INFO, pb_varint(PB_CTX_INFO_LIMIT, MIN_CTX_LIMIT_TOKENS)
        )
        self.assertEqual(nd._extract_timing_and_ctx(bytearray(ok_ctx_blob), _VALID_UPPER), (_TS0, MIN_CTX_LIMIT_TOKENS))

        # Wrong wire type (wt=0 varint instead of wt=2 bytes for PB_W9_CONTEXT_INFO) must not crash.
        wrong_wt = pb_varint(PB_W9_CONTEXT_INFO, 999)
        self.assertEqual(nd._extract_timing_and_ctx(wrong_wt, _VALID_UPPER), (None, 0))

        # Duration guards: stream error, nested error flag, out_t=0, and excessive duration all return 0.
        w_ok = {PB_WRAPPED_TTFT: pb_dur(1, 250_000_000), PB_WRAPPED_STREAM_DUR: pb_dur(2, 500_000_000)}
        self.assertEqual(nd._compute_gen_duration_sec({}, w_ok, out_t=100), 3.75)
        self.assertEqual(nd._compute_gen_duration_sec({PB_GEN_STREAM_ERROR: 1}, w_ok, out_t=100), 0)
        self.assertEqual(nd._compute_gen_duration_sec({}, w_ok, out_t=0), 0)
        w_err = {**w_ok, PB_WRAPPED_ERROR_INFO: pb_varint(PB_ERR_INFO_FLAG, 1)}
        self.assertEqual(nd._compute_gen_duration_sec({}, w_err, out_t=100), 0)
        w_huge = {PB_WRAPPED_TTFT: pb_dur(999_999, 0)}
        self.assertEqual(nd._compute_gen_duration_sec({}, w_huge, out_t=100), 0)

        # Malformed top-level / non-bytes blobs return None without throwing.
        empty_tbl = _empty_tables([])
        for bad_blob in (None, b"", 123, pb_varint(PB_GEN_WRAPPED, 7), pb_bytes(PB_GEN_WRAPPED, pb_varint(PB_WRAPPED_USAGE, 9))):
            self.assertIsNone(nd._decode_single_gen_blob(0, bad_blob, empty_tbl, [], [], _VALID_UPPER))

        # Negative token varint (-1 in uint64) clamped to 0; all-zero tokens row is skipped.
        neg_usage = pb_bytes(PB_GEN_WRAPPED, pb_bytes(PB_WRAPPED_USAGE, pb_varint(PB_USAGE_INPUT_TOKENS, (1 << 64) - 1) + pb_varint(PB_USAGE_OUTPUT_TOKENS, 0)))
        self.assertIsNone(nd._decode_single_gen_blob(0, neg_usage, empty_tbl, [], [], _VALID_UPPER))

    def test_update_model_ctx_limit_isolates_models_and_respects_unreported_flag(self) -> None:
        r_gemini = nd._PendingGenRow(0, [], _TS0, "Gemini 3.1 Pro (High)", 10_000, 0, 500, 1.0, 1_000_000)
        r_claude = nd._PendingGenRow(1, [], _TS0 + 1, "Claude Opus 4.6 (Thinking)", 50_000, 10_000, 500, 1.0, 0)
        r_unknown = nd._PendingGenRow(2, [], _TS0 + 2, "Custom Unknown Model", 20_000, 5_000, 500, 1.0, 0)

        # No reported ctx limit in conversation -> always returns 0 without polluting dict.
        lims_off: dict[str, int] = {}
        self.assertEqual(nd._update_model_ctx_limit(r_claude, lims_off, 0, has_any_reported=False), 0)
        self.assertEqual(lims_off, {})

        # Switching from 1M Gemini to unreported Claude infers Claude's 200k window, never inherits 1M.
        lims: dict[str, int] = {}
        latest = nd._update_model_ctx_limit(r_gemini, lims, 0, has_any_reported=True)
        self.assertEqual(latest, 1_000_000)
        latest = nd._update_model_ctx_limit(r_claude, lims, latest, has_any_reported=True)
        self.assertEqual(latest, 200_000)
        self.assertEqual(lims["Claude Opus 4.6 (Thinking)"], 200_000)
        # Unrecognized model inherits latest_ctx_limit (200k) when larger than prompt_ctx (25k).
        latest = nd._update_model_ctx_limit(r_unknown, lims, latest, has_any_reported=True)
        self.assertEqual(latest, 200_000)
