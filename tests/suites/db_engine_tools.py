"""Unit tests for SQLite tool_calls aggregation, filter restriction, and conversation detail rollup."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import tests.helpers  # noqa: F401
from collector.db import build_dashboard_sqlite
from collector.query import (
    parse_query_params,
    query_conversation_detail,
    query_meta,
    query_overview,
)
from tests.helpers.db_fixtures import build_rich_payload, utc_ts


class DbEngineToolsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.out_dir = Path(self.tmp_dir.name) / "data"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.payload, self.now_ts = build_rich_payload()

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_tools_aggregation_overview_filters_and_conversation_rollup(self) -> None:
        tz = -480
        payload = dict(self.payload)
        payload["tools"] = ["run_command", "read_file", "edit_file"]
        t0 = utc_ts(2026, 11, 27, 10, 0, 0, tz)
        t1 = utc_ts(2026, 11, 27, 10, 5, 0, tz)
        t2 = utc_ts(2026, 11, 27, 11, 0, 0, tz)
        payload["tool_calls"] = [
            [t0, 0, 0, 0, 2.5, 0, 1000, 2000, 300],
            [t0 + 1, 0, 0, 1, 0.2, 0, 500, 1000, 100],
            [t1, 1, 1, 0, 4.0, 1, 800, 1200, 200],
            [t2, 2, 0, 2, 1.5, 2, 400, 600, 100],
        ]
        tool_db = self.out_dir / "tools_test.sqlite"
        build_dashboard_sqlite(tool_db, payload)

        m = query_meta(tool_db)
        self.assertEqual(m["total_tool_calls"], 4)
        self.assertEqual(len(m["tools"]), 3)

        ov_all = query_overview(
            tool_db,
            parse_query_params({"preset": ["all"], "tz_offset": [str(tz)], "now_ts": [str(self.now_ts)]}),
        )
        t_all = ov_all["tools"]
        self.assertEqual(t_all["total_calls"], 4)
        self.assertEqual(t_all["ok_calls"], 2)
        self.assertEqual(t_all["error_calls"], 1)
        self.assertEqual(t_all["cancelled_calls"], 1)
        self.assertAlmostEqual(t_all["success_rate"], 0.5, places=4)
        self.assertAlmostEqual(t_all["total_dur_s"], 8.2, places=2)
        self.assertEqual(t_all["total_tokens"], 3300 + 1600 + 2200 + 1100)
        self.assertEqual(t_all["items"][0]["name"], "run_command")
        self.assertEqual(t_all["items"][0]["calls"], 2)

        ov_ws = query_overview(
            tool_db,
            parse_query_params({
                "preset": ["all"],
                "workspace": ["demo-workspace"],
                "models": ["0"],
                "tz_offset": [str(tz)],
                "now_ts": [str(self.now_ts)],
            }),
        )
        self.assertEqual(ov_ws["tools"]["total_calls"], 2)
        self.assertEqual(ov_ws["tools"]["ok_calls"], 2)
        self.assertAlmostEqual(ov_ws["tools"]["success_rate"], 1.0, places=4)

        det_root = query_conversation_detail(
            tool_db, "conv-root-1", parse_query_params({"preset": ["all"], "tz_offset": [str(tz)], "rollup": ["1"]})
        )
        assert det_root is not None
        self.assertEqual(det_root["tools"]["total_calls"], 3)
        self.assertEqual(det_root["tools"]["main_calls"], 2)
        self.assertEqual(det_root["tools"]["sub_calls"], 1)
        self.assertEqual(det_root["tools"]["error_calls"], 1)

        det_sub = query_conversation_detail(
            tool_db, "conv-sub-1", parse_query_params({"preset": ["all"], "tz_offset": [str(tz)], "rollup": ["0"]})
        )
        assert det_sub is not None
        self.assertEqual(det_sub["tools"]["total_calls"], 1)
        self.assertEqual(det_sub["tools"]["items"][0].get("name"), "run_command")
        self.assertEqual(det_sub["tools"]["error_calls"], 1)
