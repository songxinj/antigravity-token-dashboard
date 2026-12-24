"""Unit tests for transcript rewind deduplication, checkpoints, and SQLite probe cleanup."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import collect  # noqa: E402


class TranscriptRewindTests(unittest.TestCase):
    def test_rewind_preserves_distinct_step_index_and_consistent_user_msgs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tr = Path(tmp) / "transcript.jsonl"
            lines = [
                {"type": "USER_INPUT", "step_index": 0, "content": "<USER_REQUEST> 第一次提问"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-11-20T10:00:00Z",
                    "model": "claude-sonnet-5-5-low",
                    "input_tokens": 1000,
                    "cache_read_tokens": 0,
                    "output_tokens": 50,
                    "tool_calls": [{"name": "read"}],
                },
                {"type": "GENERIC", "step_index": 2, "created_at": "2026-11-20T10:00:05Z"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-11-20T10:00:00Z",
                    "model": "claude-sonnet-5-5-low",
                    "input_tokens": 1000,
                    "cache_read_tokens": 0,
                    "output_tokens": 50,
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-11-20T10:05:00Z",
                    "model": "gemini-3.8-flash-low",
                    "input_tokens": 2000,
                    "cache_read_tokens": 500,
                    "output_tokens": 80,
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 4,
                    "created_at": "2026-11-20T10:06:00Z",
                    "input_tokens": 300,
                    "cache_read_tokens": 0,
                    "output_tokens": 20,
                },
            ]
            tr.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")

            recs, user_msgs, first_user = collect.collect_transcript_raw(tr)
            self.assertEqual(user_msgs, 1)
            self.assertIn("第一次提问", first_user or "")
            self.assertEqual(len(recs), 3)
            self.assertEqual(recs[0].model, "Claude Sonnet 5.5 (Low)")
            self.assertEqual(recs[0].dur_s, 5)
            self.assertEqual(recs[1].model, "Gemini 3.8 Flash (Low)")
            self.assertEqual(recs[1].inp, 2000)
            self.assertEqual(recs[2].model, collect.LEGACY_UNRECORDED_MODEL)

    def test_single_pass_checkpoint_and_unclosed_user_request(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tr = Path(tmp) / "transcript.jsonl"
            lines = [
                {"type": "USER_INPUT", "step_index": 0, "content": "<USER_REQUEST> 截断未闭合标签的正文内容"},
                {
                    "type": "CHECKPOINT",
                    "step_index": 10,
                    "created_at": "2026-11-20T11:00:00Z",
                    "input_tokens": 1000,
                    "cache_read_tokens": 20000,
                    "output_tokens": 500,
                },
                {
                    "type": "CHECKPOINT",
                    "step_index": 10,
                    "created_at": "2026-11-20T11:00:00Z",
                    "input_tokens": 1000,
                    "cache_read_tokens": 20000,
                    "output_tokens": 500,
                },
                {
                    "type": "CHECKPOINT",
                    "step_index": 10,
                    "created_at": "2026-11-20T11:10:00Z",
                    "input_tokens": 1200,
                    "cache_read_tokens": 22000,
                    "output_tokens": 600,
                },
            ]
            tr.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")

            ckpts, first_user = collect.scan_transcript_checkpoints_and_user(tr, need_first_user=True)
            self.assertEqual(len(ckpts), 2)
            self.assertEqual(ckpts[0].model, collect.CONTEXT_COMPACTION_MODEL)
            self.assertEqual(collect.extract_fallback_title("abcd1234", first_user, ""), "截断未闭合标签的正文内容")

    def test_rewind_user_input_colliding_with_generic_step_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tr = Path(tmp) / "transcript.jsonl"
            lines = [
                {"type": "USER_INPUT", "step_index": 0, "content": "第一问", "created_at": "2026-11-20T10:00:00Z"},
                {"type": "GENERIC", "step_index": 2, "created_at": "2026-11-20T10:00:02Z"},
                {"type": "USER_INPUT", "step_index": 2, "content": "第二问", "created_at": "2026-11-20T10:01:00Z"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 3,
                    "created_at": "2026-11-20T10:01:05Z",
                    "model": "gemini-3.8-flash-high",
                    "input_tokens": 500,
                    "cache_read_tokens": 0,
                    "output_tokens": 50,
                },
            ]
            tr.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
            recs, user_msgs, _ = collect.collect_transcript_raw(tr)
            self.assertEqual(len(recs), 1)
            self.assertEqual(user_msgs, 2)

    def test_truncated_preview_with_ellipsis_superseded_by_swarm_title(self) -> None:
        long_prompt = "这是一个非常非常长的原始用户提示词，超过了八十个字符长度限制所以会被截断并在末尾自动拼接省略号，用于验证 Swarm 干净标题能够正确覆盖它。" * 2
        meta = {"title": "", "preview": long_prompt, "swarm_title": "干净的 Swarm 标题", "agent": ""}
        self.assertEqual(collect.resolve_main_title("conv-ellipsis", meta, long_prompt), "干净的 Swarm 标题")

    def test_connect_sqlite_closes_connection_when_probe_query_fails(self) -> None:
        fake_conn = mock.MagicMock()
        fake_conn.execute.side_effect = sqlite3.OperationalError("database is locked")
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch("sqlite3.connect", return_value=fake_conn),
            mock.patch("time.sleep"),
        ):
            dbp = Path(tmp) / "locked.db"
            dbp.write_bytes(b"")
            with self.assertRaises(sqlite3.OperationalError):
                collect._connect_sqlite_ro_with_retry(dbp)
            self.assertEqual(fake_conn.close.call_count, collect.SQLITE_RETRY_ATTEMPTS)

    def test_transcript_rewind_decreasing_step_and_user_input_not_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tr = Path(tmp) / "transcript.jsonl"
            lines = [
                {"type": "USER_INPUT", "step_index": 0, "content": "第一问", "created_at": "2026-11-20T10:00:00Z"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-11-20T10:00:01Z",
                    "model": "gemini-3.8-flash-high",
                    "input_tokens": 1000,
                    "cache_read_tokens": 0,
                    "output_tokens": 50,
                },
                {"type": "USER_INPUT", "step_index": 5, "content": "第二问", "created_at": "2026-11-20T10:01:00Z"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 5,
                    "created_at": "2026-11-20T10:02:00Z",
                    "model": "gemini-3.8-flash-high",
                    "input_tokens": 2000,
                    "cache_read_tokens": 0,
                    "output_tokens": 80,
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 3,
                    "created_at": "2026-11-20T10:03:00Z",
                    "model": "gemini-4-neon-xhigh",
                    "input_tokens": 3000,
                    "cache_read_tokens": 0,
                    "output_tokens": 100,
                    "tool_calls": [{"name": "read"}],
                },
                {"type": "GENERIC", "step_index": 4, "created_at": "2026-11-20T10:03:04Z"},
            ]
            tr.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
            recs, user_msgs, _ = collect.collect_transcript_raw(tr)
            self.assertEqual(user_msgs, 2)
            self.assertEqual(len(recs), 3)
            self.assertEqual(recs[0].inp, 1000)
            self.assertEqual(recs[1].inp, 2000)
            self.assertEqual(recs[2].inp, 3000)
            self.assertEqual(recs[2].dur_s, 4)
