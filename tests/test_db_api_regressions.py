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
from collector.query import (
    parse_query_params,
    query_conversation_detail,
    query_heatmap,
    query_overview,
)
from collector.queries import heatmap_cache as hcache
from collector.queries.overview_cells import _bucket_multiday_speeds
from collector.queries.params import normalize_http_query_params
from collector.queries.pop_bounds import _resolve_prev_bounds, _resolve_time_bounds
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

        # 1a. Explicit now_ts preserves exact timestamp on BOTH eff_params and canonical cache key (P1-13)
        raw_p = parse_query_params({"preset": ["today"], "tz_offset": [str(tz)], "now_ts": [str(exact_now)]})
        self.assertTrue(raw_p.now_ts_explicit)
        eff_p, canon_key = normalize_http_query_params("overview", raw_p)
        assert eff_p is not None
        self.assertEqual(eff_p.now_ts, exact_now)
        self.assertEqual(json.loads(canon_key)["now"], exact_now)
        raw_p2 = parse_query_params({"preset": ["today"], "tz_offset": [str(tz)], "now_ts": [str(exact_now + 10)]})
        _, canon_key2 = normalize_http_query_params("overview", raw_p2)
        self.assertNotEqual(canon_key, canon_key2)

        # 1b. Implicit now_ts quantizes both eff_params and canonical key to 60s bucket
        imp_p = parse_query_params({"preset": ["today"], "tz_offset": [str(tz)]}, now_ts_override=exact_now)
        self.assertFalse(imp_p.now_ts_explicit)
        eff_imp, canon_imp = normalize_http_query_params("overview", imp_p)
        assert eff_imp is not None
        self.assertEqual(eff_imp.now_ts, q_now)
        self.assertEqual(json.loads(canon_imp)["now"], q_now)

        # 1c. Cross-today custom sub-day range straddling now_ts (end_day > today_str) includes "now" in cache key
        straddle_s = utc_ts(2026, 11, 26, 12, 0, 0, tz)
        straddle_e = utc_ts(2026, 11, 28, 12, 0, 0, tz)
        p_straddle = parse_query_params(
            {"preset": ["custom"], "start": [str(straddle_s)], "end": [str(straddle_e)], "tz_offset": [str(tz)]},
            now_ts_override=exact_now,
        )
        _, key_straddle = normalize_http_query_params("overview", p_straddle)
        self.assertEqual(json.loads(key_straddle)["now"], q_now)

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
            for expected in ("idx_tc_model_ts", "idx_tc_ws_ts", "idx_conv_sub_orphan", "idx_rec_sub_ts"):
                self.assertIn(expected, indexes)
            self.assertNotIn("idx_tc_tool_ts", indexes)
        finally:
            conn.close()

    def test_p0_2_ro_snapshot_isolation_and_multiday_speed_bounds_guard(self) -> None:
        from collector.queries.db_snapshot import open_ro_snapshot

        with open_ro_snapshot(self.db_path) as conn:
            self.assertTrue(conn.in_transaction)
            self.assertIsNotNone(conn.execute("SELECT COUNT(*) FROM records").fetchone())
        # Out-of-bounds day_num values must not raise IndexError or wrap negative indices.
        m_speeds: list[list[float]] = [[]]
        valid, daily_map = _bucket_multiday_speeds(
            [(99, 0, 10.0), (100, 0, 20.0), (105, 0, 30.0)],
            n_models=1,
            m_speeds=m_speeds,
            min_day_num=100,
            max_day_num=102,
        )
        self.assertEqual(sorted(valid), [10.0, 20.0, 30.0])
        self.assertEqual(len(daily_map), 3)

    def test_heatmap_standalone_query_parity_lru_sharing_and_cache_key(self) -> None:
        hcache.clear_heatmap_cache()
        for scope in ("follow", "7d", "30d", "all"):
            p = parse_query_params({
                "preset": ["today"],
                "heatmap_scope": [scope],
                "tz_offset": ["-480"],
                "now_ts": [str(self.now_ts)],
            })
            hm_res = query_heatmap(self.db_path, p)
            ov_res = query_overview(self.db_path, p)
            self.assertTrue(hm_res["ok"])
            self.assertEqual(hm_res["data_version"], ov_res["data_version"])
            self.assertEqual(hm_res["generated_at"], ov_res["generated_at"])
            self.assertEqual(hm_res["heatmap"], ov_res["heatmap"])

        # Independent heatmap_scope="all" cache key must ignore overview preset differences.
        p1 = parse_query_params({"preset": ["today"], "heatmap_scope": ["all"], "tz_offset": ["-480"]}, now_ts_override=self.now_ts)
        p2 = parse_query_params({"preset": ["30d"], "heatmap_scope": ["all"], "tz_offset": ["-480"]}, now_ts_override=self.now_ts)
        _, k1 = normalize_http_query_params("heatmap", p1)
        _, k2 = normalize_http_query_params("heatmap", p2)
        self.assertEqual(k1, k2)

    def test_p2_p3_tools_dur_share_pop_bounds_multilevel_tree_and_csv_edges(self) -> None:
        tz = -480
        # 1. Tiny tool duration dur_share must never exceed 1.0 or collapse to 0.0
        with tempfile.TemporaryDirectory() as tmp:
            tdb = Path(tmp) / DB_FILENAME
            ts0 = utc_ts(2026, 11, 27, 10, 0, 0, tz)
            build_dashboard_sqlite(
                tdb,
                {
                    "generated_at": "2026-11-27T12:00:00+08:00",
                    "root": tmp,
                    "models": ["M0", "M1"],
                    "tools": ["fast_tool"],
                    "conversations": [
                        {"id": "r0", "title": "Root", "workspace": "ws", "first_ts": 0, "last_ts": 0},
                        {"id": "s1", "title": "Sub1", "workspace": "ws", "parent": "r0", "agent": "worker", "user_msgs": 0},
                        {"id": "s2", "title": "Sub2", "workspace": "ws", "parent": "s1", "agent": "helper", "user_msgs": 0},
                        {"id": "s_sib", "title": "Sibling", "workspace": "ws", "parent": "r0", "agent": "other", "user_msgs": 0},
                    ],
                    "records": [
                        [ts0, 0, 0, 100, 0, 50, 1.0, 0],
                        [ts0 + 1, 1, 0, 100, 0, 50, 1.0, 0],
                        [ts0 + 2, 2, 0, 200, 0, 50, 1.0, 0],
                        [ts0 + 3, 3, 1, 900, 0, 50, 1.0, 0],
                    ],
                    "tool_calls": [
                        [ts0, 0, 0, 0, 0.006, 0, 10, 0, 5],
                        [ts0 + 2, 2, 0, 0, 0.004, 0, 10, 0, 5],
                    ],
                },
            )
            ov = query_overview(tdb, parse_query_params({"preset": ["all"], "tz_offset": [str(tz)]}))
            self.assertAlmostEqual(ov["tools"]["items"][0]["dur_share"], 1.0, places=6)

            # 2. Multi-level subagent tree: depth-1 node tracks depth-2 child & subtree rollup excludes sibling
            det_s1 = query_conversation_detail(
                tdb, "s1", parse_query_params({"preset": ["all"], "tz_offset": [str(tz)], "rollup": ["1"]})
            )
            assert det_s1 is not None
            self.assertTrue(det_s1["rollup"])
            self.assertEqual(det_s1["conv"]["descendant_count"], 1)
            self.assertEqual(det_s1["stats"]["requests"], 2)
            self.assertEqual(det_s1["stats"]["main_requests"], 1)
            self.assertEqual(det_s1["stats"]["sub_requests"], 1)
            self.assertEqual([s["id"] for s in det_s1["subagents"]], ["s2"])
            self.assertEqual(det_s1["tools"]["total_calls"], 1)

        # 3. preset=24h with custom span > 26h degrades cleanly to non-rolling range
        p_long_24h = parse_query_params({
            "preset": ["24h"],
            "start": [str(utc_ts(2026, 11, 20, 0, 0, 0, tz))],
            "end": [str(utc_ts(2026, 11, 27, 0, 0, 0, tz))],
            "tz_offset": [str(tz)],
            "now_ts": [str(self.now_ts)],
        })
        self.assertFalse(_resolve_time_bounds(p_long_24h).is_rolling_24h)

        # 4. Whole-day range spanning today..future aligns PoP to elapsed days + time-of-day
        now_wed = utc_ts(2026, 11, 25, 14, 30, 0, tz)
        p_week = parse_query_params({
            "preset": ["custom"],
            "start": [str(utc_ts(2026, 11, 23, 0, 0, 0, tz))],
            "end": [str(utc_ts(2026, 11, 30, 0, 0, 0, tz))],
            "tz_offset": [str(tz)],
            "now_ts": [str(now_wed)],
        })
        pb_week = _resolve_prev_bounds(p_week, _resolve_time_bounds(p_week), utc_ts(2026, 11, 1, 0, 0, 0, tz))
        assert pb_week is not None
        self.assertEqual(pb_week.label, "较前 7 天同期")
        self.assertIn("2026-11-16 ~ 2026-11-18 14:30", pb_week.period_desc)


if __name__ == "__main__":
    unittest.main()
