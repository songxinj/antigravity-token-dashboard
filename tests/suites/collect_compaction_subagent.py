"""Unit tests for compaction deduplication, step 85 browser subagent, and @[Quote] isolation."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import collect  # noqa: E402
from tests.helpers.collect_fixtures import (  # noqa: E402
    build_gen_blob,
    create_conv_db,
    create_summaries_db,
    enc_checkpoint_meta,
    enc_field_varint,
)


class CompactionBrowserAndSubagentTests(unittest.TestCase):
    def test_real_compaction_counting_dedup_excludes_title_and_captures_zero_status5_and_db_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db_path = base / "conv-comp.db"
            tr_path = base / "transcript.jsonl"

            steps = [
                (5, 23, 3, enc_checkpoint_meta(ts=1795000010, model_enum=1050, inp=110, out=6)),
                (100, 23, 5, enc_checkpoint_meta(ts=1795000100, model_enum=1535, inp=500000, out=5000)),
                (200, 23, 3, enc_checkpoint_meta(ts=1795000200, model_enum=1535, inp=0, out=0)),
                (300, 23, 3, enc_checkpoint_meta(ts=1795000300, model_enum=1050, inp=10000, cache_read=240000, out=1500)),
                (350, 23, 2, enc_checkpoint_meta(ts=1795000350, model_enum=1535, inp=500000, out=1000)),
            ]
            step_payloads = {
                5: b"\x08\x17title only checkpoint without summary",
                100: b"\x08\x17<summary>\n### 1. Task Overview</summary>",
                200: b"\x08\x17<summary>\n### 1. Zero-token summary</summary>",
                300: b"\x08\x17<summary>\n### 1. Legacy DB-only compaction</summary>",
                350: b"\x08\x17<summary>\n### 1. Incomplete</summary>",
            }
            create_conv_db(
                db_path,
                steps=steps,
                step_payloads=step_payloads,
                gen_blobs=[build_gen_blob(emb_ts=1795000050, ctx_limit=512_000)],
            )

            tr_lines = [
                {
                    "type": "CHECKPOINT",
                    "step_index": 5,
                    "created_at": "2026-11-20T10:00:10Z",
                    "content": "{{ CHECKPOINT 0 }}\nEarlier parts truncated",
                },
                {
                    "type": "CHECKPOINT",
                    "step_index": 100,
                    "created_at": "2026-11-20T10:01:40Z",
                    "input_tokens": 500000,
                    "cache_read_tokens": 0,
                    "output_tokens": 5000,
                },
                {
                    "type": "CHECKPOINT",
                    "step_index": 200,
                    "created_at": "2026-11-20T10:03:20Z",
                    "content": "# Resuming from a compaction\nYou are continuing work...",
                },
                {
                    "type": "CHECKPOINT",
                    "step_index": 100,
                    "created_at": "2026-11-20T10:05:00Z",
                    "input_tokens": 510000,
                    "cache_read_tokens": 0,
                    "output_tokens": 4500,
                },
            ]
            tr_path.write_text("\n".join(json.dumps(x) for x in tr_lines) + "\n", encoding="utf-8")

            db_ok, recs, _u, _fu, _sm, _de, _used, ctx_lim, comp = collect.collect_native_db_raw(
                db_path, "conv-comp", tr_path
            )
            self.assertTrue(db_ok)
            self.assertEqual(ctx_lim, 512_000)
            self.assertEqual(comp, 4)
            self.assertEqual(len(recs), 4)
            comp_recs = [r for r in recs if r.kind == collect.KIND_COMPACTION]
            self.assertEqual(len(comp_recs), 3)
            self.assertEqual(
                {r.model for r in comp_recs},
                {"Gemini 4 Neon (XHigh)", "Gemini Flash (Compaction)", collect.CONTEXT_COMPACTION_MODEL},
            )

            tr_only = base / "transcript_only.jsonl"
            tr_only_lines = [
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-11-20T11:00:00Z",
                    "model": "gemini-4-neon-xhigh",
                    "input_tokens": 10000,
                    "cache_read_tokens": 0,
                    "output_tokens": 100,
                },
                {
                    "type": "CHECKPOINT",
                    "step_index": 5,
                    "created_at": "2026-11-20T11:00:05Z",
                    "input_tokens": 120,
                    "cache_read_tokens": 0,
                    "output_tokens": 6,
                    "content": "Title checkpoint",
                },
                {
                    "type": "CHECKPOINT",
                    "step_index": 50,
                    "created_at": "2026-11-20T11:05:00Z",
                    "input_tokens": 20000,
                    "cache_read_tokens": 490000,
                    "output_tokens": 4000,
                },
                {
                    "type": "CHECKPOINT",
                    "step_index": 90,
                    "created_at": "2026-11-20T11:10:00Z",
                    "content": "# Resuming from a compaction\nContext summary...",
                },
            ]
            tr_only.write_text("\n".join(json.dumps(x) for x in tr_only_lines) + "\n", encoding="utf-8")
            conv_obj, fb_recs = collect.collect_transcript(tr_only, "tr-only", None)
            self.assertIsNotNone(conv_obj)
            assert conv_obj is not None
            self.assertEqual(conv_obj["ctx_limit"], 0)
            self.assertEqual(conv_obj["compactions"], 2)
            self.assertEqual(len(fb_recs), 2)
            self.assertEqual(fb_recs[0].kind, collect.KIND_REGULAR)
            self.assertEqual(fb_recs[1].kind, collect.KIND_COMPACTION)

    def test_browser_subagent_step85_collected_with_kind2_and_enum1018(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "conv-browser.db"
            m_b1 = enc_checkpoint_meta(ts=1795000100, model_enum=1018, inp=150000, cache_read=600000, out=12000) + enc_field_varint(11, 1318)
            m_b2 = enc_checkpoint_meta(ts=1795000200, model_enum=1018, inp=40000, cache_read=170000, out=3000) + enc_field_varint(11, 1318)
            m_b3 = enc_checkpoint_meta(ts=1795000300, model_enum=1018, inp=80000, cache_read=300000, out=5000) + enc_field_varint(11, 1318)
            create_conv_db(
                db_path,
                steps=[(81, 85, 2, m_b1), (101, 85, 3, m_b2), (188, 85, 6, m_b3)],
                gen_blobs=[
                    build_gen_blob(
                        model_enum=1318,
                        mid="gemini-3.8-flash",
                        lbl="Gemini 3.8 Flash (High)",
                        emb_ts=1795000050,
                        ctx_limit=256_000,
                        step_indices=[10],
                    )
                ],
            )
            db_ok, recs, _u, _fu, _sm, _de, _used, ctx_lim, comp = collect.collect_native_db_raw(
                db_path, "conv-browser", None
            )
            self.assertTrue(db_ok)
            self.assertEqual(ctx_lim, 256_000)
            self.assertEqual(comp, 0)
            self.assertEqual(len(recs), 4)
            browser_recs = [r for r in recs if r.kind == collect.KIND_BROWSER_SUBAGENT]
            self.assertEqual(len(browser_recs), 3)
            self.assertTrue(all(r.model == "Gemini Browser Subagent" and r.dur_s == 0 for r in browser_recs))
            self.assertEqual(
                sum(r.inp + r.cache_read + r.out for r in browser_recs),
                (150000 + 600000 + 12000) + (40000 + 170000 + 3000) + (80000 + 300000 + 5000),
            )

    def test_human_quote_conv_not_workspace_polluted_or_merged_into_parent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            root.mkdir(parents=True)

            create_conv_db(
                root / "conversations" / "conv-main.db",
                steps=[(0, 14, 3, None)],
                gen_blobs=[build_gen_blob(emb_ts=1795000010, ctx_limit=512_000)],
            )
            create_conv_db(
                root / "conversations" / "conv-quote.db",
                steps=[(0, 14, 3, None), (2, 14, 3, None)],
                gen_blobs=[build_gen_blob(emb_ts=1795000020, ctx_limit=512_000)],
            )
            create_conv_db(
                root / "conversations" / "conv-sub.db",
                steps=[],
                gen_blobs=[build_gen_blob(emb_ts=1795000030, ctx_limit=512_000)],
            )
            create_conv_db(
                root / "conversations" / "conv-quote-sub.db",
                steps=[],
                gen_blobs=[build_gen_blob(emb_ts=1795000040, ctx_limit=512_000)],
            )
            create_summaries_db(
                root / "conversation_summaries.db",
                rows=[
                    ("conv-main", "代码审计主会话", "", "2026-11-20T10:00:00Z", '["file:///D:/demo-workspace"]', "", ""),
                    ("conv-quote", "是不是晚上洗头更容易造成脱发", "", "2026-11-20T10:01:00Z", "", "", ""),
                    ("conv-sub", "完成子任务", "", "2026-11-20T10:02:00Z", "", "worker", "conv-main"),
                    ("conv-quote-sub", "搜索资料", "", "2026-11-20T10:03:00Z", "", "researcher", "conv-quote"),
                ],
                parents=[("conv-quote", "conv-main")],
            )

            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=False)

            conn = sqlite3.connect(str(out / collect.DB_FILENAME))
            try:
                by_id = {
                    r[0]: {"workspace": r[1], "parent": r[2], "title": r[3]}
                    for r in conn.execute("SELECT id, workspace, parent, title FROM conversations").fetchall()
                }
            finally:
                conn.close()
            self.assertEqual(by_id["conv-quote"]["workspace"], collect.NO_WORKSPACE_LABEL)
            self.assertEqual(by_id["conv-quote"]["parent"], "")
            self.assertEqual(by_id["conv-sub"]["workspace"], "demo-workspace")
            self.assertEqual(by_id["conv-sub"]["parent"], "conv-main")
            self.assertEqual(by_id["conv-sub"]["title"], "代码审计主会话 · worker")
            self.assertEqual(by_id["conv-quote-sub"]["parent"], "conv-quote")
            self.assertEqual(by_id["conv-quote-sub"]["workspace"], collect.NO_WORKSPACE_LABEL)
            self.assertEqual(by_id["conv-quote-sub"]["title"], "是不是晚上洗头更容易造成脱发 · researcher")

    def test_same_second_records_preserve_step_execution_order_and_8tuple_kind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            root.mkdir(parents=True)

            create_conv_db(
                root / "conversations" / "conv-order.db",
                steps=[(11, 23, 3, enc_checkpoint_meta(ts=1795000500, model_enum=1535, inp=500000, out=5000))],
                step_payloads={11: b"<summary>compact</summary>"},
                gen_blobs=[
                    build_gen_blob(
                        model_enum=1318,
                        mid="gemini-3.8-flash",
                        lbl="Gemini 3.8 Flash (High)",
                        inp=1000,
                        cache_read=500,
                        out=200,
                        emb_ts=1795000500,
                        step_indices=[10],
                    )
                ],
            )
            create_summaries_db(
                root / "conversation_summaries.db",
                rows=[("conv-order", "同秒顺序测试", "", "2026-11-20T10:00:00Z", "", "", "")],
                parents=[],
            )
            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=False)

            conn = sqlite3.connect(str(out / collect.DB_FILENAME))
            try:
                models = [r[0] for r in conn.execute("SELECT name FROM models ORDER BY idx ASC").fetchall()]
                recs = conn.execute("SELECT model_idx, kind FROM records ORDER BY seq ASC").fetchall()
            finally:
                conn.close()
            self.assertEqual(len(recs), 2)
            self.assertEqual(models[0], "Gemini 4 Neon (XHigh)")
            self.assertEqual(models[1], "Gemini 3.8 Flash (High)")
            self.assertEqual(recs[0], (1, collect.KIND_REGULAR))
            self.assertEqual(recs[1], (0, collect.KIND_COMPACTION))
