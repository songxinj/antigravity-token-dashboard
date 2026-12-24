#!/usr/bin/env python3
"""Round 2 SQLite DB & HTTP API regression tests: [M2] single-day today cache/304, [L1] PoP/now_ts, [L10] indexes."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import server
from collector.db import DB_FILENAME, build_dashboard_sqlite
from collector.query import parse_query_params, query_overview
from collector.queries.params import normalize_http_query_params
from tests.helpers.db_fixtures import utc_ts
from tests.suites.db_http_routes import SqliteHttpApiBase


class DbApiPhase2RegressionTests(SqliteHttpApiBase):
    def test_m2_single_day_today_preset_all_hits_api_cache_and_pre_query_304_in_same_minute(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            single_db = Path(tmp) / DB_FILENAME
            today_ts = utc_ts(2026, 11, 27, 9, 15, 0, -480)
            build_dashboard_sqlite(
                single_db,
                {
                    "generated_at": "2026-11-27T10:00:00+08:00",
                    "root": tmp,
                    "models": ["Gemini 4 Neon (High)"],
                    "tools": [],
                    "conversations": [{"id": "c-today", "title": "Single Today", "workspace": "ws-a"}],
                    "records": [[today_ts, 0, 0, 1000, 2000, 300, 2.0, 0]],
                    "tool_calls": [],
                },
            )
            orig_out = self.httpd.out_dir
            self.httpd.out_dir = Path(tmp)
            server.API_RESPONSE_CACHE.clear()
            try:
                t_bucket = (utc_ts(2026, 11, 27, 9, 30, 0, -480) // 60) * 60
                st1, h1, b1 = self._req("GET", f"/api/overview?preset=all&tz_offset=-480&now_ts={t_bucket + 5}")
                self.assertEqual(st1, 200)
                self.assertEqual(json.loads(b1.decode("utf-8"))["trend"]["mode"], "today")
                etag1 = h1.get("etag") or ""
                self.assertTrue(etag1)

                # Second request in SAME 60s bucket MUST hit API_RESPONSE_CACHE without calling query_overview!
                with mock.patch.object(
                    server._COLLECT_MODULE, "query_overview", side_effect=AssertionError("must hit LRU cache")
                ):
                    st2, h2, b2 = self._req("GET", f"/api/overview?preset=all&tz_offset=-480&now_ts={t_bucket + 45}")
                    self.assertEqual(st2, 200)
                    self.assertEqual(h2.get("etag"), etag1)
                    self.assertEqual(b1, b2)

                    # Pre-query If-None-Match in SAME 60s bucket MUST return 304 without calling query_overview!
                    st304, _, b304 = self._req(
                        "GET",
                        f"/api/overview?preset=all&tz_offset=-480&now_ts={t_bucket + 55}",
                        headers={"If-None-Match": etag1},
                    )
                    self.assertEqual(st304, 304)
                    self.assertEqual(b304, b"")
            finally:
                self.httpd.out_dir = orig_out
                server.API_RESPONSE_CACHE.clear()

    def test_l1_explicit_now_ts_precision_and_subday_custom_pop_bounds(self) -> None:
        tz = -480
        exact_now = utc_ts(2026, 11, 27, 15, 30, 37, tz)
        q_now = (exact_now // 60) * 60

        # 1. Explicit now_ts preserved on eff_params while canonical cache key quantizes to 60s bucket
        raw_p = parse_query_params({"preset": ["today"], "tz_offset": [str(tz)], "now_ts": [str(exact_now)]})
        self.assertTrue(raw_p.now_ts_explicit)
        eff_p, canon_key = normalize_http_query_params("overview", raw_p)
        assert eff_p is not None
        self.assertEqual(eff_p.now_ts, exact_now)
        self.assertEqual(json.loads(canon_key)["now"], q_now)

        # 2. Sub-day custom [start, end) computes equal-width preceding PoP window ("较前一时段")
        sub_start = utc_ts(2026, 11, 27, 8, 0, 0, tz)
        sub_end = utc_ts(2026, 11, 27, 15, 0, 0, tz)
        ov_sub = query_overview(
            self.db_path,
            parse_query_params({
                "preset": ["custom"],
                "start": [str(sub_start)],
                "end": [str(sub_end)],
                "tz_offset": [str(tz)],
                "now_ts": [str(exact_now)],
            }),
        )
        self.assertIsNotNone(ov_sub["prev_kpi"])
        self.assertEqual(ov_sub["prev_kpi"]["label"], "较前一时段")

        # 3. Open-ended [start, None) from local midnight computes calendar-day PoP
        day_start = utc_ts(2026, 11, 27, 0, 0, 0, tz)
        ov_open = query_overview(
            self.db_path,
            parse_query_params({
                "preset": ["custom"],
                "start": [str(day_start)],
                "tz_offset": [str(tz)],
                "now_ts": [str(exact_now)],
            }),
        )
        self.assertIsNotNone(ov_open["prev_kpi"])
        self.assertEqual(ov_open["prev_kpi"]["label"], "较昨日同期")

    def test_l10_tool_calls_and_subagent_covering_indexes_present(self) -> None:
        conn = sqlite3.connect(str(self.db_path))
        try:
            indexes = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
            }
            for expected in ("idx_tc_model_ts", "idx_tc_ws_ts", "idx_conv_sub_orphan"):
                self.assertIn(expected, indexes)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
