#!/usr/bin/env python3
"""Round 2 collector regression tests: [H1] tool fallback, [H2] lock errors, [H3] O(N) prompt, [M6-M9], [L6-L9]."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import collect
from collector.db import DB_FILENAME
from collector.ingest import summaries_db as sdb
from collector.ingest.titles import clean_prompt_text
from collector.query import parse_query_params, query_conversation_detail
from collector.queries import tools as qtools
from tests.helpers.collect_fixtures import (
    build_gen_blob,
    create_conv_db,
    create_summaries_db,
    enc_checkpoint_meta,
    enc_field_bytes,
    enc_timestamp,
)


def _enc_tool_step_meta(tool_name: str, start_ts: int, end_ts: int) -> bytes:
    tool_call_msg = enc_field_bytes(2, tool_name.encode("utf-8"))
    return (
        enc_field_bytes(4, tool_call_msg)
        + enc_field_bytes(6, enc_timestamp(start_ts))
        + enc_field_bytes(8, enc_timestamp(end_ts))
    )


class CollectorHighPriorityRegressionTests(unittest.TestCase):
    def test_h1_empty_gen_metadata_with_tool_steps_preserves_transcript_tokens_and_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            cid = "conv-h1-fallback"
            ts0 = 1795000100

            # Native DB has NO gen_metadata rows, only 2 tool steps with real durations & statuses
            create_conv_db(
                root / "conversations" / f"{cid}.db",
                steps=[
                    (0, 14, 3, None),
                    (2, 20, 3, _enc_tool_step_meta("run_command", ts0 + 1, ts0 + 4)),
                    (3, 20, 7, _enc_tool_step_meta("read_file", ts0 + 4, ts0 + 5)),
                ],
                gen_blobs=[],
            )
            tr_file = root / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl"
            tr_file.parent.mkdir(parents=True)
            tr_lines = [
                {"type": "USER_INPUT", "step_index": 0, "content": "排查工具归因"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-11-18T11:08:20Z",
                    "model": "gemini-4-neon-xhigh",
                    "input_tokens": 1000,
                    "cache_read_tokens": 2000,
                    "output_tokens": 200,
                    "tool_calls": [{"name": "run_command"}, {"name": "read_file"}],
                },
            ]
            tr_file.write_text("\n".join(json.dumps(x) for x in tr_lines) + "\n", encoding="utf-8")

            with mock.patch("os.path.expanduser", return_value=str(root)):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=False)

            conn = sqlite3.connect(str(out / collect.DB_FILENAME))
            try:
                rows = conn.execute(
                    "SELECT t.name, m.name, tc.dur_s, tc.status, tc.input_tokens, tc.cache_read_tokens, tc.output_tokens "
                    "FROM tool_calls tc JOIN tools t ON tc.tool_idx = t.idx JOIN models m ON tc.model_idx = m.idx"
                ).fetchall()
            finally:
                conn.close()
            self.assertEqual(len(rows), 2)
            by_tool = {str(r[0]): r for r in rows}

            rc = by_tool["run_command"]
            rf = by_tool["read_file"]
            self.assertEqual(rc[1], "Gemini 4 Neon (XHigh)")
            self.assertEqual(rf[1], "Gemini 4 Neon (XHigh)")
            self.assertEqual(rc[2], 3.0)
            self.assertEqual(rc[3], 0)  # OK status from native DB step
            self.assertEqual(rf[2], 1.0)
            self.assertEqual(rf[3], 1)  # Error status from native DB step
            total_tool_tokens = sum(int(r[4]) + int(r[5]) + int(r[6]) for r in rows)
            self.assertEqual(total_tool_tokens, 3200)

    def test_h2_locked_conversation_parents_and_tools_table_not_swallowed_as_missing(self) -> None:
        # 1. Missing table degrades cleanly, whereas SQLITE_BUSY/locked raises and marks metadata_ok=False
        fake_missing_cur = mock.MagicMock()
        fake_missing_cur.execute.side_effect = sqlite3.OperationalError("no such table: conversation_parents")
        self.assertEqual(sdb._read_parents_table(fake_missing_cur), {})

        fake_locked_cur = mock.MagicMock()
        fake_locked_cur.execute.side_effect = sqlite3.OperationalError("database is locked")
        with self.assertRaises(sqlite3.OperationalError):
            sdb._read_parents_table(fake_locked_cur)

        # 2. Query layer: missing tools table returns empty summary, locked tools table raises OperationalError
        conn_missing = sqlite3.connect(":memory:")
        try:
            self.assertEqual(qtools.query_tools_meta(conn_missing), ([], 0))
            self.assertEqual(qtools.query_overview_tools(conn_missing, "1=1", [])["total_calls"], 0)
        finally:
            conn_missing.close()

        conn_locked = mock.MagicMock()
        conn_locked.execute.side_effect = sqlite3.OperationalError("database table is locked")
        with self.assertRaises(sqlite3.OperationalError):
            qtools.query_tools_meta(conn_locked)
        with self.assertRaises(sqlite3.OperationalError):
            qtools.query_overview_tools(conn_locked, "1=1", [])

    def test_h3_50kb_unclosed_user_request_linear_time_under_50ms(self) -> None:
        raw_adversarial = "<USER_REQUEST>" + ("   word" * 9000) + " 尾部有效正文"
        self.assertGreater(len(raw_adversarial), 50_000)
        t0 = time.perf_counter()
        cleaned = clean_prompt_text(raw_adversarial, max_len=120)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(elapsed_ms, 50.0, f"clean_prompt_text took {elapsed_ms:.2f}ms (expected <50ms)")
        self.assertTrue(cleaned.startswith("word word"))
        self.assertNotIn("<USER_REQUEST>", cleaned)


class CollectorMediumAndLowRegressionTests(unittest.TestCase):
    def test_m6_single_layer_sqlite_retry_and_m7_no_n_plus_1_on_checkpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            locked_db = Path(tmp) / "locked.db"
            locked_db.write_bytes(b"")
            connect_calls = {"n": 0}

            def always_locked(*_a, **_kw):
                connect_calls["n"] += 1
                raise sqlite3.OperationalError("database is locked")

            with (
                mock.patch("sqlite3.connect", side_effect=always_locked),
                mock.patch("time.sleep"),
            ):
                res = collect.collect_native_db_raw(locked_db, "c-lock", None)
            self.assertFalse(res[0])
            self.assertLessEqual(connect_calls["n"], collect.SQLITE_RETRY_ATTEMPTS)

            # [M7] 25 low-token step_type=23 checkpoints must execute in 1 steps SELECT (no N+1 per-row SELECT)
            ckpt_db = Path(tmp) / "ckpt25.db"
            steps = [(i + 1, 23, 3, enc_checkpoint_meta(ts=1795000000 + i, model_enum=1050, inp=50, out=5)) for i in range(25)]
            payloads = {i + 1: b"title init" for i in range(25)}
            create_conv_db(ckpt_db, steps=steps, step_payloads=payloads, gen_blobs=[build_gen_blob(emb_ts=1795000100)])

            executed_sqls: list[str] = []
            real_connect = sqlite3.connect

            def tracing_connect(*args, **kwargs):
                conn = real_connect(*args, **kwargs)
                conn.set_trace_callback(executed_sqls.append)
                return conn

            with mock.patch("sqlite3.connect", side_effect=tracing_connect):
                res_ok = collect.collect_native_db_raw(ckpt_db, "c-ckpt", None)
            self.assertTrue(res_ok[0])
            step_selects = [s for s in executed_sqls if "FROM steps" in s]
            self.assertLessEqual(len(step_selects), 2, f"expected <=2 steps queries (main + tools), got {len(step_selects)}")

    def test_m8_same_second_compaction_causal_order_and_m9_cross_model_ctx_pct_cap(self) -> None:
        from collector.core.constants import KIND_COMPACTION, KIND_REGULAR
        from collector.core.records import RawRecord
        from collector.ingest.sources import merge_special_and_transcript_records

        # [M8] Same-second stepless compaction + post-compaction regular turn -> compaction ordered BEFORE regular!
        same_ts = 1795000500
        fb_recs = [RawRecord(same_ts, "Gemini 4 Neon (High)", 20_000, 80_000, 1_000, 2.0, KIND_REGULAR)]
        sp_recs = [RawRecord(same_ts, "Gemini Flash (Compaction)", 50_000, 400_000, 2_000, 0.0, KIND_COMPACTION)]
        _, merged = merge_special_and_transcript_records(fb_recs, [None], sp_recs, (None,))
        self.assertEqual(merged[0].kind, KIND_COMPACTION)
        self.assertEqual(merged[1].kind, KIND_REGULAR)

        # [M9] Switching from 1M-window Gemini (600K prompt = 60%) to 200K-window Claude (100K prompt = 50%)
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / DB_FILENAME
            payload = {
                "generated_at": "2026-11-27T15:00:00+08:00",
                "root": tmp,
                "models": ["Gemini 4 Neon (High)", "Claude Sonnet 4.6"],
                "conversations": [
                    {
                        "id": "conv-switch-m9",
                        "title": "跨模型窗口切换",
                        "workspace": "ws",
                        "ctx_limit": 200_000,
                        "model_ctx_limits": {"Gemini 4 Neon (High)": 1_000_000, "Claude Sonnet 4.6": 200_000},
                    }
                ],
                "records": [
                    [same_ts, 0, 0, 100_000, 500_000, 2_000, 3.0, 0],
                    [same_ts + 10, 0, 1, 20_000, 80_000, 1_000, 2.0, 0],
                ],
            }
            collect.build_dashboard_sqlite(db_path, payload)
            det = query_conversation_detail(db_path, "conv-switch-m9", parse_query_params({"preset": ["all"]}))
            assert det is not None
            self.assertAlmostEqual(det["context"]["ctx_pct"], 50.0, places=2)
            self.assertAlmostEqual(det["context"]["max_ctx_pct"], 60.0, places=2)
            self.assertLessEqual(det["context"]["max_ctx_pct"], 100.0)

    def test_l6_varint_overflow_l8_orchestrator_claude_46_and_l9_local_zero_token_parent(self) -> None:
        # [L6] 10th byte > 0x01 overflows uint64 and must be rejected; 0x01 (= 1<<63) is valid
        overflow_64 = b"\x08" + (b"\x80" * 9) + b"\x02"
        valid_max_64 = b"\x08" + (b"\x80" * 9) + b"\x01"
        self.assertEqual(collect.parse_fields(overflow_64), {})
        self.assertEqual(collect.parse_fields(valid_max_64), {1: 1 << 63})

        # [L8] Orchestrator parent UI label rejected on Claude; Claude 4.6 IDs mapped cleanly
        self.assertEqual(
            collect.normalize_model_name("claude-sonnet-4-6-thinking", "Gemini 4 Neon (Orchestrator)", 0),
            "Claude Sonnet 4.6 (Thinking)",
        )
        self.assertEqual(collect.normalize_model_name("claude-opus-4-6", "", 0), "Claude Opus 4.6 (Thinking)")

        # [L9] Local 0-token parent .db missing from conversation_summaries.db synthesized so child is NOT orphan
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            create_conv_db(root / "conversations" / "parent-zero.db", steps=[(0, 14, 3, None)], gen_blobs=[])
            create_conv_db(
                root / "conversations" / "child-sub.db",
                steps=[],
                gen_blobs=[build_gen_blob(emb_ts=1795000200, inp=500, out=50)],
            )
            create_summaries_db(
                root / "conversation_summaries.db",
                rows=[("child-sub", "子任务", "", "2026-11-20T10:00:00Z", "", "worker", "parent-zero")],
            )
            with mock.patch("os.path.expanduser", return_value=str(root)):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=False)

            conn = sqlite3.connect(str(out / DB_FILENAME))
            try:
                rows = {
                    r[0]: r
                    for r in conn.execute("SELECT id, is_subagent, orphan, root_id FROM conversations").fetchall()
                }
                self.assertIn("parent-zero", rows)
                self.assertEqual(rows["child-sub"][1], 1)
                self.assertEqual(rows["child-sub"][2], 0, "child with local 0-token parent must NOT be orphan=1")
                self.assertEqual(rows["child-sub"][3], "parent-zero")
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
