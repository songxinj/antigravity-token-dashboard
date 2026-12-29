"""Audit regression tests: SQLite artifact parity, workspace disambiguation, and cache sizing."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import types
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
)


class AuditSchemaAndCacheRegressionTests(unittest.TestCase):
    def test_ttft_trend_keeps_missing_intervals(self) -> None:
        from collector.queries.overview import _ttft_stats
        stats = _ttft_stats([(600, 1.0), (620, 3.0), (1800, 4.0)], 0, None)
        self.assertEqual(stats["ttft_trend"]["p50"], [2.0, None, 4.0])
        self.assertEqual(stats["ttft_p50_s"], 3.0)

    def test_ttft_excludes_missing_measurements_and_survives_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, out = Path(tmp) / "antigravity", Path(tmp) / "out"
            create_conv_db(
                root / "conversations" / "timing.db",
                steps=[(0, 14, 3, None)],
                gen_blobs=[build_gen_blob(emb_ts=1795000100 + i, ttft_sec=t) for i, t in enumerate((1, 0, 3))],
            )
            params = collect.parse_query_params({"preset": ["all"]})
            for _ in range(2):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                speed = collect.query_overview(out / collect.DB_FILENAME, params)["speed"]
                self.assertEqual(speed["ttft_samples"], 2)
                self.assertEqual(speed["ttft_p50_s"], 2.0)
                self.assertAlmostEqual(speed["ttft_p90_s"], 2.8)

    def test_sqlite_v2_schema_three_artifact_parity_pass3_disambiguation_and_no_shadowing(self) -> None:
        import collector
        import collector.query_conversations
        import collector.query_overview

        self.assertIsInstance(collector.query_overview, types.ModuleType)
        self.assertIsInstance(collector.query_conversations, types.ModuleType)
        self.assertTrue(callable(collect.query_overview))
        self.assertTrue(callable(collect.query_conversations))
        self.assertEqual(collect.DB_SCHEMA_VERSION, 4)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"

            create_conv_db(
                root / "conversations" / "conv-a.db",
                steps=[(0, 14, 3, None)],
                gen_blobs=[build_gen_blob(emb_ts=1795000100, inp=1000, ctx_limit=512_000)],
            )
            tr_oob = root / "brain" / "conv-oob" / ".system_generated" / "logs" / "transcript.jsonl"
            tr_oob.parent.mkdir(parents=True)
            tr_oob.write_text(
                "\n".join(
                    json.dumps(x)
                    for x in [
                        {"type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "1980-01-01T00:00:00Z", "model": "gemini-3.8-flash-high", "input_tokens": 9000, "cache_read_tokens": 0, "output_tokens": 100},
                        {"type": "PLANNER_RESPONSE", "step_index": 2, "created_at": "2050-01-01T00:00:00Z", "model": "gemini-3.8-flash-high", "input_tokens": 9000, "cache_read_tokens": 0, "output_tokens": 100},
                        {"type": "PLANNER_RESPONSE", "step_index": 3, "created_at": "2026-11-20T10:00:00Z", "model": "gemini-3.8-flash-high", "input_tokens": 100, "cache_read_tokens": 0, "output_tokens": 10},
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            create_conv_db(
                root / "conversations" / "conv-a-sub.db",
                steps=[],
                gen_blobs=[build_gen_blob(emb_ts=1795000120, inp=500)],
            )
            create_conv_db(
                root / "conversations" / "conv-b.db",
                steps=[(0, 14, 3, None)],
                gen_blobs=[build_gen_blob(emb_ts=1795000130, inp=600)],
            )
            create_conv_db(
                root / "conversations" / "conv-c.db",
                steps=[(0, 14, 3, None)],
                gen_blobs=[build_gen_blob(emb_ts=1795000140, inp=700)],
            )
            create_conv_db(
                root / "conversations" / "conv-q-sub.db",
                steps=[],
                gen_blobs=[build_gen_blob(emb_ts=1795000150, inp=400)],
            )
            create_conv_db(
                root / "conversations" / "conv-zero-anc.db",
                steps=[(10, 23, 3, enc_checkpoint_meta(ts=1795000155, inp=0, out=0))],
                step_payloads={10: b"<summary>compacted</summary>"},
                gen_blobs=[],
            )
            create_conv_db(
                root / "conversations" / "conv-zero-sub.db",
                steps=[],
                gen_blobs=[build_gen_blob(emb_ts=1795000160, inp=300)],
            )

            create_summaries_db(
                root / "conversation_summaries.db",
                rows=[
                    ("conv-a", "Work App", "", "2026-11-20T10:00:00Z", '["file:///D:/work/app"]', "", ""),
                    ("conv-a-sub", "Sub", "", "2026-11-20T10:01:00Z", '["file:///D:/other/ws"]', "worker", "conv-a"),
                    ("conv-b", "Personal App", "", "2026-11-20T10:02:00Z", '["file:///D:/personal/app"]', "", ""),
                    ("conv-c", "Unique WS", "", "2026-11-20T10:03:00Z", '["file:///D:/demo-workspace"]', "", ""),
                    ("conv-q-missing", "Missing Human Quote", "", "2026-11-20T10:04:00Z", '["file:///D:/demo-workspace"]', "", "conv-a"),
                    ("conv-q-sub", "Quote Sub", "", "2026-11-20T10:05:00Z", "", "helper", "conv-q-missing"),
                    ("conv-zero-anc", "Zero Rec Ancestor", "", "2026-11-20T10:06:00Z", '["file:///D:/demo-workspace"]', "", ""),
                    ("conv-zero-sub", "Zero Rec Sub", "", "2026-11-20T10:07:00Z", "", "worker", "conv-zero-anc"),
                ],
                parents=[],
            )

            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                stats = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)

            self.assertFalse((out / "data.json").exists())
            self.assertFalse((out / "data.js").exists())
            conn = sqlite3.connect(str(out / collect.DB_FILENAME))
            try:
                by_id = {
                    r[0]: {"workspace": r[1], "parent": r[2], "compactions": r[3], "idx": r[4]}
                    for r in conn.execute("SELECT id, workspace, parent, compactions, idx FROM conversations").fetchall()
                }
                self.assertEqual(by_id["conv-a"]["workspace"], "work/app")
                self.assertEqual(by_id["conv-b"]["workspace"], "personal/app")
                self.assertEqual(by_id["conv-c"]["workspace"], "demo-workspace")
                self.assertEqual(by_id["conv-a-sub"]["workspace"], "work/app")
                self.assertEqual(by_id["conv-q-missing"]["parent"], "")
                self.assertEqual(by_id["conv-q-sub"]["parent"], "conv-q-missing")
                self.assertEqual(by_id["conv-zero-anc"]["compactions"], 1)

                oob_recs = conn.execute(
                    "SELECT input_tokens FROM records WHERE conv_idx = ?", (by_id["conv-oob"]["idx"],)
                ).fetchall()
                self.assertEqual(oob_recs, [(100,)])

                meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
                self.assertEqual(meta["schema_version"], "4")
                self.assertEqual(conn.execute("SELECT MAX(ttft_s) FROM records").fetchone()[0], 1.0)
                self.assertGreaterEqual(int(meta["last_sync_ms"]), 0)
                self.assertEqual(int(meta["total_records"]), stats["records"])

                idxs = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
                self.assertIn("idx_rec_model_ts", idxs)
                self.assertIn("idx_rec_ws_ts", idxs)
                self.assertIn("idx_rec_conv_ts", idxs)
                self.assertIn("idx_tc_ts_model_ws", idxs)
                self.assertNotIn("idx_rec_conv_seq", idxs)

                ws_rows = {
                    r[0]: r
                    for r in conn.execute(
                        "SELECT name, name_lower, workspace_path, rec_count, conv_count, total_tokens FROM workspaces"
                    ).fetchall()
                }
                self.assertEqual(ws_rows["work/app"][1], "work/app")
                self.assertEqual(ws_rows["work/app"][3], 2)
                self.assertEqual(ws_rows["work/app"][4], 1)

                conv_lower = dict(conn.execute("SELECT id, title_lower FROM conversations").fetchall())
                self.assertEqual(conv_lower["conv-a"], "work app")
                model_lower = conn.execute("SELECT name, name_lower FROM models").fetchall()
                self.assertTrue(all(n.lower() == nl for n, nl in model_lower))
            finally:
                conn.close()

    def test_cache_truncates_first_user_and_skips_unchanged_rewrite_and_members_reread(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            tr_path = root / "brain" / "conv-long" / ".system_generated" / "logs" / "transcript.jsonl"
            tr_path.parent.mkdir(parents=True)
            huge_prompt = "<USER_REQUEST> " + ("A" * 2000) + " </USER_REQUEST>"
            tr_path.write_text(
                json.dumps({"type": "USER_INPUT", "step_index": 0, "content": huge_prompt})
                + "\n"
                + json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-11-20T10:00:00Z",
                    "model": "gemini-3.8-flash-high",
                    "input_tokens": 500,
                    "cache_read_tokens": 0,
                    "output_tokens": 50,
                })
                + "\n",
                encoding="utf-8",
            )
            sw_path = root / "brain" / "conv-long" / ".system_generated" / "swarm" / "members.json"
            sw_path.parent.mkdir(parents=True)
            sw_path.write_text(json.dumps({"title": "缓存测试标题"}), encoding="utf-8")

            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)

            from collector.cache import CACHE_DB_FILENAME

            cache_db_path = out / CACHE_DB_FILENAME
            self.assertTrue(cache_db_path.is_file())
            cache_doc = collect.load_collect_cache_doc(cache_db_path, root, True)
            self.assertTrue(cache_doc.valid)
            cached_first = cache_doc.entries["conv-long"]["first_user_content"]
            self.assertIsNotNone(cached_first)
            self.assertLessEqual(len(cached_first), collect.MAX_CACHED_FIRST_USER_LEN)
            self.assertTrue(cache_doc.swarm_cache)
            self.assertIsNone(
                collect._cache_entry_to_extracted(
                    "legacy",
                    {
                        "source_kind": "native_db",
                        "step_models": [[1, 1318]],
                        "raw_records": [[1795000000, "Gemini 3.8 Flash (High)", 10, 0, 5, 1, 0]],
                    },
                )
            )

            with mock.patch.object(Path, "read_text", side_effect=AssertionError("should not re-read members.json")):
                artifacts = collect.discover_brain_artifacts(
                    root, is_default_root=False, prev_swarm_cache=cache_doc.swarm_cache
                )
            self.assertEqual(artifacts.swarm_titles["conv-long"], "缓存测试标题")

            sum_db = root / "conversation_summaries.db"
            create_summaries_db(sum_db, rows=[("conv-long", "T", "", "2026-11-20T10:00:00Z", "", "", "")])
            with (
                mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)),
                mock.patch("collector.metadata._read_single_summaries_db_checked", return_value=(False, {}, {})),
            ):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
            with (
                mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)),
                mock.patch("collector.metadata._read_single_summaries_db_checked", return_value=(False, {}, {})),
                mock.patch("collector.pipeline.save_collect_cache") as mock_save,
            ):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertEqual(mock_save.call_count, 0)
