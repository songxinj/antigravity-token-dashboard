"""Audit regression tests: Protobuf strictness, candidate ranking, fallback merge, and model guards."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import collect  # noqa: E402
from tests.helpers.collect_fixtures import (  # noqa: E402
    build_gen_blob,
    create_conv_db,
    create_summaries_db,
    enc_checkpoint_meta,
    enc_field_bytes,
    enc_field_varint,
    enc_timestamp,
)


class AuditProtoAndDiscoveryRegressionTests(unittest.TestCase):
    def test_proto_strict_truncation_overlong_and_submessage_merge(self) -> None:
        self.assertEqual(collect.parse_fields(b"\x08"), {})
        self.assertEqual(collect.parse_fields(b"\x12\x03abc\x12"), {2: b"abc"})
        overlong = b"\x08" + (b"\x80" * 10) + b"\x01"
        self.assertEqual(collect.parse_fields(overlong), {})
        sub1 = enc_field_varint(2, 111)
        sub2 = enc_field_varint(3, 222)
        buf = (
            enc_field_bytes(4, sub1)
            + enc_field_bytes(4, sub2)
            + enc_field_bytes(19, b"first-mid")
            + enc_field_bytes(19, b"second-mid")
        )
        parsed = collect.parse_fields(buf, merge_fields=frozenset((4,)))
        self.assertEqual(parsed[19], b"second-mid")
        merged_sub = collect.parse_fields(parsed[4])  # type: ignore[arg-type]
        self.assertEqual(merged_sub[2], 111)
        self.assertEqual(merged_sub[3], 222)

    def test_proto_negative_one_tokens_and_enum_never_pollute_or_overflow_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            bad_gen = build_gen_blob(
                model_enum=-1,
                mid="gemini-3.8-flash-high",
                lbl="Gemini 3.8 Flash (High)",
                inp=-1,
                cache_read=500,
                out=-1,
                emb_ts=1795000010,
            )
            bad_browser = enc_checkpoint_meta(
                ts=1795000020, model_enum=-1, inp=-1, cache_read=100, out=-1
            )
            create_conv_db(
                root / "conversations" / "conv-neg1.db",
                steps=[(10, 85, 3, bad_browser)],
                gen_blobs=[bad_gen],
            )
            create_summaries_db(
                root / "conversation_summaries.db",
                rows=[("conv-neg1", "负一测试", "", "2026-11-20T10:00:00Z", "", "", "")],
                parents=[],
            )
            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                stats = collect.run_collect(root=root, out=out, verbose=False, use_cache=False)
            self.assertEqual(stats["records"], 2)
            self.assertTrue((out / collect.DB_FILENAME).is_file())
            conn = sqlite3.connect(str(out / collect.DB_FILENAME))
            try:
                rows = conn.execute("SELECT input_tokens, cache_read_tokens, output_tokens FROM records").fetchall()
            finally:
                conn.close()
            self.assertEqual(len(rows), 2)
            for inp, cache_read, out_tok in rows:
                self.assertEqual(inp, 0)
                self.assertEqual(out_tok, 0)
                self.assertLess(cache_read, 10_000)

    def test_db_candidate_sort_key_and_transcript_map_prefer_newest_mtime(self) -> None:
        old_wal = (1, Path("ide/a.db"), 1_000_000_000, 536_000, 1_000_000_000, 4_256_000)
        new_chk = (0, Path("agy/a.db"), 2_000_000_000, 569_000, 0, 0)
        ordered = sorted([old_wal, new_chk], key=collect._db_candidate_sort_key)
        self.assertEqual(ordered[0][1], Path("agy/a.db"))

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            r1 = base / "antigravity"
            r2 = base / "antigravity-cli"
            tr1 = r1 / "brain" / "c1" / ".system_generated" / "logs" / "transcript.jsonl"
            tr2 = r2 / "brain" / "c1" / ".system_generated" / "logs" / "transcript.jsonl"
            tr1.parent.mkdir(parents=True)
            tr2.parent.mkdir(parents=True)
            tr1.write_text("{}\n", encoding="utf-8")
            tr2.write_text("{}\n", encoding="utf-8")
            os.utime(tr1, (1795000000, 1795000000))
            os.utime(tr2, (1795090000, 1795090000))
            artifacts = collect.discover_brain_artifacts(r1, is_default_root=True)
            self.assertEqual(artifacts.transcript_map["c1"], tr2)

    def test_summaries_db_failure_disables_fast_path_and_immutable_fallback_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            create_conv_db(
                root / "conversations" / "conv-meta-fail.db",
                gen_blobs=[build_gen_blob(emb_ts=1795000100)],
            )
            sum_db = root / "conversation_summaries.db"
            create_summaries_db(
                sum_db,
                rows=[("conv-meta-fail", "真实标题", "", "2026-11-20T10:00:00Z", '["file:///D:/proj"]', "", "")],
            )
            with (
                mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)),
                mock.patch(
                    "collector.metadata._read_single_summaries_db_checked",
                    return_value=(False, {}, {}),
                ),
            ):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)

            cache_doc = collect.load_collect_cache_doc(out / collect.CACHE_FILENAME, root, True)
            self.assertTrue(cache_doc.valid)
            self.assertIsNone(cache_doc.outputs_fp)
            self.assertIsNone(cache_doc.meta_fp)

            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                stats2 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
            self.assertFalse(stats2["unchanged"])
            conn = sqlite3.connect(str(out / collect.DB_FILENAME))
            try:
                row = conn.execute("SELECT title, workspace FROM conversations WHERE id = ?", ("conv-meta-fail",)).fetchone()
            finally:
                conn.close()
            self.assertEqual(row, ("真实标题", "proj"))

            real_connect = sqlite3.connect
            calls: list[str] = []

            def flaky_connect(database: str, *args: object, **kwargs: object) -> sqlite3.Connection:
                calls.append(database)
                if "immutable=1" not in database:
                    raise sqlite3.OperationalError("attempt to write a readonly database")
                return real_connect(database, *args, **kwargs)

            with mock.patch("collector.sqlite_utils.sqlite3.connect", side_effect=flaky_connect):
                summaries, _ = collect._read_single_summaries_db(sum_db)
            self.assertIn("conv-meta-fail", summaries)
            self.assertTrue(any("immutable=1" in u for u in calls))

    def test_compaction_rewind_within_120s_stepless_dedup_and_out_tokens_threshold(self) -> None:
        self.assertTrue(
            collect._is_real_transcript_compaction(
                {"type": "CHECKPOINT", "input_tokens": 500, "cache_read_tokens": 0, "output_tokens": 600}
            )
        )
        self.assertFalse(
            collect._is_real_transcript_compaction(
                {"type": "CHECKPOINT", "input_tokens": 100, "cache_read_tokens": 0, "output_tokens": 20}
            )
        )

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "conv-rewind-120s.db"
            tr_path = base / "transcript.jsonl"
            create_conv_db(
                db_path,
                steps=[
                    (100, 23, 3, enc_checkpoint_meta(ts=1795000060, model_enum=1535, inp=510000, out=4500)),
                    (200, 23, 3, enc_checkpoint_meta(ts=1795000200, model_enum=1535, inp=600000, out=5000)),
                ],
                gen_blobs=[build_gen_blob(emb_ts=1795000000)],
            )

            def iso(ts: int) -> str:
                return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")

            tr_lines = [
                {"type": "CHECKPOINT", "step_index": 100, "created_at": iso(1795000000), "input_tokens": 500000, "cache_read_tokens": 0, "output_tokens": 5000},
                {"type": "CHECKPOINT", "step_index": 100, "created_at": iso(1795000060), "input_tokens": 510000, "cache_read_tokens": 0, "output_tokens": 4500},
                {"type": "CHECKPOINT", "created_at": iso(1795000202), "input_tokens": 600000, "cache_read_tokens": 0, "output_tokens": 5000},
                {"type": "CHECKPOINT", "step_index": 5, "created_at": iso(1795000005), "input_tokens": 80, "cache_read_tokens": 0, "output_tokens": 10},
            ]
            tr_path.write_text("\n".join(json.dumps(x) for x in tr_lines) + "\n", encoding="utf-8")
            res = collect.collect_native_db_raw(db_path, "conv-rewind-120s", tr_path)
            self.assertIsInstance(res, collect.NativeDbExtraction)
            comp_recs = [r for r in res.raw_records if r.kind == collect.KIND_COMPACTION]
            self.assertEqual(len(comp_recs), 3)
            self.assertEqual(sorted(r.inp for r in comp_recs), [500000, 510000, 600000])
            self.assertEqual(res.compactions, 3)

    def test_transcript_out_of_order_step_index_and_no_step_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tr = Path(tmp) / "transcript.jsonl"
            lines = [
                {"type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "2026-11-20T10:00:00Z", "model": "gemini-3.8-flash-high", "input_tokens": 1000, "cache_read_tokens": 0, "output_tokens": 50, "tool_calls": [{"a": 1}, {"a": 2}]},
                {"type": "GENERIC", "step_index": 3, "created_at": "2026-11-20T10:00:06Z"},
                {"type": "GENERIC", "step_index": 2, "created_at": "2026-11-20T10:00:03Z"},
                {"type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "2026-11-20T10:00:00Z", "model": "gemini-3.8-flash-high", "input_tokens": 1000, "cache_read_tokens": 0, "output_tokens": 50},
                {"type": "PLANNER_RESPONSE", "created_at": "2026-11-20T10:01:00Z", "model": "gemini-3.8-flash-high", "input_tokens": 400, "cache_read_tokens": 0, "output_tokens": 40},
                {"type": "PLANNER_RESPONSE", "created_at": "2026-11-20T10:01:00Z", "model": "gemini-3.8-flash-high", "input_tokens": 400, "cache_read_tokens": 0, "output_tokens": 40},
            ]
            tr.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
            recs, _, _ = collect.collect_transcript_raw(tr)
            self.assertEqual(len(recs), 2)
            self.assertEqual(recs[0].dur_s, 6)
            self.assertEqual(recs[1].inp, 400)

    def test_db_only_special_steps_does_not_block_transcript_regular_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "conv-special.db"
            tr_path = base / "transcript.jsonl"
            create_conv_db(
                db_path,
                steps=[
                    (10, 85, 3, enc_checkpoint_meta(ts=1795000100, model_enum=1018, inp=5000, out=500)),
                    (20, 23, 3, enc_checkpoint_meta(ts=1795000200, model_enum=1535, inp=200000, out=2000)),
                ],
                gen_blobs=[],
            )
            tr_lines = [
                {"type": "USER_INPUT", "step_index": 0, "content": "主对话请求"},
                {"type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "2026-11-20T10:00:00Z", "model": "gemini-4-neon-xhigh", "input_tokens": 8000, "cache_read_tokens": 0, "output_tokens": 400},
                {"type": "CHECKPOINT", "step_index": 20, "created_at": "2026-11-20T10:03:20Z", "input_tokens": 200000, "cache_read_tokens": 0, "output_tokens": 2000},
            ]
            tr_path.write_text("\n".join(json.dumps(x) for x in tr_lines) + "\n", encoding="utf-8")
            ext = collect._extract_single_conversation(
                "conv-special", [(db_path, 1, 1, 0, 0)], tr_path, need_first_user=True, fallback_meta_ts=0
            )
            kinds = [r.kind for r in ext.raw_records]
            self.assertEqual(kinds.count(collect.KIND_REGULAR), 1)
            self.assertEqual(kinds.count(collect.KIND_BROWSER_SUBAGENT), 1)
            self.assertEqual(kinds.count(collect.KIND_COMPACTION), 1)
            self.assertEqual(len(ext.raw_records), 3)

    def test_browser_and_compaction_fallback_ts_use_own_step_idx_and_ordinal_alignment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "conv-ts-align.db"
            step10_meta = enc_field_bytes(1, enc_timestamp(1795000100))
            step100_meta = enc_field_bytes(1, enc_timestamp(1795009999))
            browser_no_ts = enc_field_bytes(
                9, enc_field_varint(1, 1999) + enc_field_varint(2, 5000) + enc_field_varint(3, 100)
            )
            comp_no_ts = enc_field_bytes(
                9, enc_field_varint(1, 1535) + enc_field_varint(2, 50000) + enc_field_varint(3, 500)
            )
            create_conv_db(
                db_path,
                steps=[
                    (10, 15, 3, step10_meta),
                    (20, 85, 3, browser_no_ts),
                    (30, 23, 3, comp_no_ts),
                    (100, 15, 3, step100_meta),
                ],
                gen_blobs=[
                    build_gen_blob(emb_ts=None, step_indices=[10]),
                    build_gen_blob(emb_ts=None, step_indices=[100]),
                ],
            )
            res = collect.collect_native_db_raw(db_path, "conv-ts-align", None)
            browser_rec = [r for r in res.raw_records if r.kind == collect.KIND_BROWSER_SUBAGENT][0]
            comp_rec = [r for r in res.raw_records if r.kind == collect.KIND_COMPACTION][0]
            self.assertEqual(browser_rec.ts, 1795000100)
            self.assertEqual(comp_rec.ts, 1795000100)
            self.assertEqual(browser_rec.model, "Browser Subagent (enum 1999)")

    def test_model_mismatch_guards_and_new_enums(self) -> None:
        self.assertEqual(collect.normalize_model_name("", "", 1401), "Claude Opus 5.5 (Medium)")
        self.assertEqual(collect.normalize_model_name("", "", 1404), "Claude Sonnet 5.5 (Medium)")
        self.assertEqual(
            collect.normalize_model_name("gemini-4-hydrogen", "Gemini 4 Neon (Low)", 0),
            "Gemini 4 Hydrogen (High)",
        )
        self.assertEqual(
            collect.normalize_model_name("gpt-5-future", "Claude Opus 5.5 (High)", 0),
            "gpt-5-future",
        )
        self.assertEqual(
            collect.normalize_model_name("claude-future", "GPT-OSS 120B (Medium)", 0),
            "claude-future",
        )
        self.assertEqual(
            collect.normalize_model_name("MODEL_PLACEHOLDER_M999", "Gemini 4 Hydrogen (High)", 0),
            "MODEL_PLACEHOLDER_M999",
        )
