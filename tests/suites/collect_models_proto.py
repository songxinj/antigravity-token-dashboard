"""Unit tests for model normalization, Protobuf wire parsing, and timestamp fallbacks."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import tests.helpers  # noqa: F401
import collect  # noqa: E402
from tests.helpers.collect_fixtures import (  # noqa: E402
    build_gen_blob,
    create_conv_db,
    enc_duration,
    enc_timestamp,
)


class ModelNormalizationTests(unittest.TestCase):
    def test_four_low_models_not_swallowed_into_high(self) -> None:
        cases = [
            ("gemini-4-hydrogen", "Gemini 4 Hydrogen (Low)", 1527, "Gemini 4 Hydrogen (Low)"),
            ("gemini-3.8-flash", "Gemini 3.8 Flash (Low)", 1320, "Gemini 3.8 Flash (Low)"),
            ("gemini-4-neon", "Gemini 4 Neon (Low)", 1534, "Gemini 4 Neon (Low)"),
            ("gemini-4-carbon", "Gemini 4 Carbon (Low)", 1438, "Gemini 4 Carbon (Low)"),
        ]
        for mid, lbl, enum_id, expected in cases:
            with self.subTest(enum_id=enum_id):
                self.assertEqual(collect.normalize_model_name(mid, lbl, enum_id), expected)

    def test_previously_unmapped_models_match_between_db_and_transcript(self) -> None:
        cases = [
            ("claude-sonnet-5-5-low", "Claude Sonnet 5.5 (Low)", 1403, "Claude Sonnet 5.5 (Low)"),
            ("claude-opus-5-5-low", "Claude Opus 5.5 (Low)", 1400, "Claude Opus 5.5 (Low)"),
            ("gpt-oss-120b-medium", "GPT-OSS 120B (Medium)", 342, "GPT-OSS 120B (Medium)"),
            ("gemini-3.8-flash-low", "", 0, "Gemini 3.8 Flash (Low)"),
            ("gemini-4-carbon-low", "", 0, "Gemini 4 Carbon (Low)"),
            ("gemini-4-hydrogen-low", "", 0, "Gemini 4 Hydrogen (Low)"),
            ("gemini-4-neon-low", "", 0, "Gemini 4 Neon (Low)"),
        ]
        for mid, lbl, enum_id, expected in cases:
            with self.subTest(mid=mid):
                self.assertEqual(collect.normalize_model_name(mid, lbl, enum_id), expected)
                self.assertEqual(collect.normalize_model_name(mid, "", 0), expected)

    def test_authoritative_enum_not_overridden_by_parent_ui_label(self) -> None:
        self.assertEqual(
            collect.normalize_model_name("gemini-3.8-flash", "Gemini 3.8 Flash (Medium)", 1318),
            "Gemini 3.8 Flash (High)",
        )
        self.assertEqual(
            collect.normalize_model_name("gemini-4-hydrogen", "Gemini 4 Hydrogen (XHigh)", 1525),
            "Gemini 4 Hydrogen (High)",
        )
        self.assertEqual(
            collect.normalize_model_name("gemini-4-neon", "Gemini 4 Neon (Medium)", 1532),
            "Gemini 4 Neon (High)",
        )
        self.assertEqual(
            collect.normalize_model_name(
                "gemini-flash-worker-agy", "Gemini 4 Hydrogen (Orchestrator)", 1669
            ),
            "Gemini Flash Worker",
        )

    def test_placeholder_and_word_boundary_tier_detection(self) -> None:
        self.assertEqual(
            collect.normalize_model_name("MODEL_PLACEHOLDER_M320", "", 0),
            "Gemini 3.8 Flash (Low)",
        )
        self.assertEqual(
            collect.normalize_model_name("gemini-4-hydrogen", "Gemini 4 Hydrogen (XHigh)", 0),
            "Gemini 4 Hydrogen (XHigh)",
        )
        self.assertEqual(
            collect.normalize_model_name("", "", 0),
            collect.UNKNOWN_MODEL,
        )
        self.assertEqual(
            collect.normalize_model_name("", "", 0, default_unknown=collect.LEGACY_UNRECORDED_MODEL),
            collect.LEGACY_UNRECORDED_MODEL,
        )


class ProtobufAndTimestampTests(unittest.TestCase):
    def test_signed_int64_rejects_negative_duration_and_timestamp(self) -> None:
        neg_dur = enc_duration(-5, 0)
        self.assertIsNone(collect.parse_duration_sec(neg_dur))

        neg_ts = enc_timestamp(-10)
        self.assertIsNone(collect.parse_timestamp_sec(neg_ts))

        valid_ts = enc_timestamp(1795000000)
        self.assertEqual(collect.parse_timestamp_sec(valid_ts), 1795000000)

        far_future_ts = enc_timestamp(collect.MAX_VALID_EPOCH_SEC + 100)
        self.assertIsNone(collect.parse_timestamp_sec(far_future_ts))

    def test_single_pass_parse_fields_and_repeated_varints(self) -> None:
        blob_packed = build_gen_blob(step_indices=[3, 7, 11], packed_steps=True)
        fields, idxs = collect.parse_fields_and_repeated_varints(
            blob_packed, wanted=collect.WANTED_GEN_TOP_FIELDS, repeated_field=2
        )
        self.assertIn(1, fields)
        self.assertEqual(idxs, [3, 7, 11])

        blob_rep = build_gen_blob(step_indices=[2, 9], packed_steps=False)
        _, idxs2 = collect.parse_fields_and_repeated_varints(
            blob_rep, wanted=collect.WANTED_GEN_TOP_FIELDS, repeated_field=2
        )
        self.assertEqual(idxs2, [2, 9])

    def test_timestamp_fallback_prevents_silent_token_drop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "conv1.db"
            blob = build_gen_blob(emb_ts=None, step_indices=[99], inp=400, cache_read=100, out=50)
            create_conv_db(db_path, steps=[(1, 15, 3, None)], gen_blobs=[blob])

            db_ok, recs, _u, _fu, _sm, _de, used_meta, ctx_lim, comp = collect.collect_native_db_raw(
                db_path,
                "conv1",
                None,
                fallback_meta_ts=1794000123,
            )
            self.assertTrue(db_ok)
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0].ts, 1794000123)
            self.assertTrue(used_meta)
            self.assertEqual(ctx_lim, 0)
            self.assertEqual(comp, 0)

    def test_ctx_limit_extraction_across_model_switches_and_bounds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "conv-switch.db"
            blobs = [
                build_gen_blob(
                    model_enum=1402,
                    mid="claude-opus-5-5-high",
                    lbl="Claude Opus 5.5 (High)",
                    emb_ts=1795000010,
                    ctx_limit=840_000,
                ),
                build_gen_blob(
                    model_enum=1535,
                    mid="gemini-4-neon",
                    lbl="Gemini 4 Neon (XHigh)",
                    emb_ts=1795000020,
                    ctx_limit=512_000,
                ),
                build_gen_blob(
                    model_enum=1535,
                    mid="gemini-4-neon",
                    lbl="Gemini 4 Neon (XHigh)",
                    emb_ts=1795000030,
                    ctx_limit=500,
                ),
                build_gen_blob(
                    model_enum=1535,
                    mid="gemini-4-neon",
                    lbl="Gemini 4 Neon (XHigh)",
                    emb_ts=1795000040,
                    ctx_limit=200_000_000,
                ),
                build_gen_blob(
                    model_enum=1535,
                    mid="gemini-4-neon",
                    lbl="Gemini 4 Neon (XHigh)",
                    emb_ts=1795000050,
                    ctx_limit=None,
                ),
            ]
            create_conv_db(db_path, gen_blobs=blobs)

            db_ok, recs, _u, _fu, _sm, _de, _used, ctx_lim, comp = collect.collect_native_db_raw(
                db_path, "conv-switch", None
            )
            self.assertTrue(db_ok)
            self.assertEqual(len(recs), 5)
            self.assertEqual(ctx_lim, 512_000)
            self.assertEqual(comp, 0)
