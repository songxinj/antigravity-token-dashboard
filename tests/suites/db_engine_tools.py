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

    def test_parse_slow_tool_call_handles_overflow_error(self) -> None:
        from collector.storage.sqlite_rows import _parse_slow_tool_call, prepare_sqlite_rows

        valid_upper = utc_ts(2027, 1, 1, 0, 0, 0, 0)
        # Huge integer timestamp overflows float() -> must return None cleanly.
        self.assertIsNone(
            _parse_slow_tool_call(
                [10**400, 0, 0, 0, 1.0, 0],
                n_convs=2, n_models=2, n_tools=2, valid_upper=valid_upper,
            )
        )
        # Infinite index/status overflows int() -> must return None cleanly.
        self.assertIsNone(
            _parse_slow_tool_call(
                [utc_ts(2026, 11, 27, 10, 0, 0, 0), float("inf"), 0, 0, 1.0, 0],
                n_convs=2, n_models=2, n_tools=2, valid_upper=valid_upper,
            )
        )
        self.assertIsNone(
            _parse_slow_tool_call(
                [utc_ts(2026, 11, 27, 10, 0, 0, 0), 0, 0, 0, 1.0, float("-inf")],
                n_convs=2, n_models=2, n_tools=2, valid_upper=valid_upper,
            )
        )

        # End-to-end prepare_sqlite_rows drops overflowing slow-path entries while keeping valid ones.
        payload = dict(self.payload)
        payload["tools"] = ["run_command"]
        good_ts = utc_ts(2026, 11, 27, 10, 0, 0, -480)
        payload["tool_calls"] = [
            [10**400, 0, 0, 0, 1.0, 0],
            [good_ts, 0, 0, 0, 2.0, 0, 100, 200, 50],
        ]
        prepared = prepare_sqlite_rows(payload, schema_version=4, data_version="v-overflow")
        self.assertEqual(len(prepared.tool_call_rows), 1)
        self.assertEqual(prepared.tool_call_rows[0][1], good_ts)

    def test_tools_query_uses_group_by_tool_idx_status_and_counts_all_statuses(self) -> None:
        import sqlite3

        from collector.queries.tools import query_detail_tools, query_overview_tools

        tz = -480
        payload = dict(self.payload)
        payload["tools"] = ["alpha_tool", "beta_tool"]
        t0 = utc_ts(2026, 11, 27, 10, 0, 0, tz)
        payload["tool_calls"] = [
            [t0, 0, 0, 0, 1.0, 0, 100, 50, 10],
            [t0 + 1, 0, 0, 0, 2.0, 1, 200, 50, 20],
            [t0 + 2, 1, 0, 0, 3.0, 2, 300, 50, 30],
            [t0 + 3, 1, 0, 0, 4.0, 3, 400, 50, 40],
            [t0 + 4, 0, 0, 1, 0.5, 99, 50, 0, 5],
        ]
        db = self.out_dir / "tools_group_status.sqlite"
        build_dashboard_sqlite(db, payload)

        traced_sql: list[str] = []
        conn = sqlite3.connect(str(db))
        try:
            conn.set_trace_callback(traced_sql.append)
            ov = query_overview_tools(conn, "1 = 1", [])
            det = query_detail_tools(conn, "root_idx", 0, "1 = 1", [])
        finally:
            conn.close()

        group_queries = [s for s in traced_sql if "FROM tool_calls" in s and "GROUP BY" in s]
        self.assertEqual(len(group_queries), 2, msg=group_queries)
        for q in group_queries:
            self.assertIn("GROUP BY tool_idx, status", q)
            self.assertNotIn("CASE WHEN status", q)

        self.assertEqual(ov["total_calls"], 5)
        self.assertEqual(ov["ok_calls"], 1)
        self.assertEqual(ov["error_calls"], 1)
        self.assertEqual(ov["cancelled_calls"], 1)
        self.assertEqual(ov["other_calls"], 2)
        self.assertAlmostEqual(ov["total_dur_s"], 10.5, places=2)
        self.assertEqual(ov["items"][0]["name"], "alpha_tool")
        self.assertEqual(ov["items"][0]["calls"], 4)
        self.assertEqual(ov["items"][1]["name"], "beta_tool")
        self.assertEqual(ov["items"][1]["other_calls"], 1)

        self.assertEqual(det["total_calls"], 5)
        self.assertEqual(det["main_calls"], 3)
        self.assertEqual(det["sub_calls"], 2)

    def test_record_and_tool_parsers_handle_overflow_error_on_fast_and_slow_paths(self) -> None:
        from collector.core.constants import KIND_REGULAR
        from collector.core.records import RawRecord, RawToolCall
        from collector.storage.context_stats import (
            _parse_record_entry,
            _parse_slow_record_fields,
            _sanitize_duration,
        )
        from collector.storage.conv_summary import _filter_and_sort_records, _filter_and_sort_tools
        from collector.storage.sqlite_rows import _aggregate_tool_calls

        valid_upper = utc_ts(2027, 1, 1, 0, 0, 0, 0)
        ts = utc_ts(2026, 11, 27, 10, 0, 0, 0)
        huge_int = 10**400

        self.assertEqual(_sanitize_duration(huge_int), 0.0)
        self.assertEqual(_sanitize_duration(float("inf")), 0.0)
        self.assertEqual(_sanitize_duration(float("nan")), 0.0)

        # Slow record path: huge int ts / inf idx -> None; inf kind -> KIND_REGULAR.
        self.assertIsNone(
            _parse_slow_record_fields(
                [huge_int, 0.0, 0, 10, 0, 5, 1.0, 0],
                n_convs=2, n_models=2, cc_model_idx=-1, valid_upper=valid_upper,
            )
        )
        self.assertIsNone(
            _parse_slow_record_fields(
                [ts, float("inf"), 0, 10, 0, 5, 1.0, 0],
                n_convs=2, n_models=2, cc_model_idx=-1, valid_upper=valid_upper,
            )
        )
        parsed_inf_kind = _parse_slow_record_fields(
            [float(ts), 0, 0, 10, 0, 5, huge_int, float("inf")],
            n_convs=2, n_models=2, cc_model_idx=-1, valid_upper=valid_upper,
        )
        self.assertIsNotNone(parsed_inf_kind)
        assert parsed_inf_kind is not None
        self.assertEqual(parsed_inf_kind[6], 0.0)
        self.assertEqual(parsed_inf_kind[7], KIND_REGULAR)

        # Fast record path: all-int entry with huge int duration -> degrades to 0.0 without OverflowError.
        parsed_fast_rec = _parse_record_entry(
            [ts, 0, 0, 10, 0, 5, huge_int, 0],
            n_convs=2, n_models=2, cc_model_idx=-1, valid_upper=valid_upper,
        )
        self.assertIsNotNone(parsed_fast_rec)
        assert parsed_fast_rec is not None
        self.assertEqual(parsed_fast_rec[6], 0.0)

        # Fast tool-call path: 9-tuple all ints with huge int duration -> degrades to 0.0 without OverflowError.
        _tool_rows, tc_rows = _aggregate_tool_calls(
            [[ts, 0, 0, 0, huge_int, 0, 10, 0, 5]],
            tools=["run_command"], n_convs=1, n_models=1, root_of=[0], conv_ws=["ws"], valid_upper=valid_upper,
        )
        self.assertEqual(len(tc_rows), 1)
        self.assertEqual(tc_rows[0][7], 0.0)

        # ConvSummary record & tool filters: huge int dur_s / ttft_s -> degrade to 0.0.
        filt_recs = _filter_and_sort_records(
            [RawRecord(ts, "M", 10, 0, 5, huge_int, KIND_REGULAR, huge_int)],
            valid_upper,
        )
        self.assertEqual(len(filt_recs), 1)
        self.assertEqual((filt_recs[0][5], filt_recs[0][7]), (0.0, 0.0))

        filt_tools, _totals, _extra = _filter_and_sort_tools(
            [RawToolCall(ts, "M", "run_command", huge_int, 0, 10, 0, 5)],
            valid_upper, {},
        )
        self.assertEqual(len(filt_tools), 1)
        self.assertEqual(filt_tools[0][3], 0.0)
