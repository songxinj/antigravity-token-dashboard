"""Unit tests for adaptive time buckets, IANA DST/timezone handling, and PoP parity."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
from collector.db import DB_FILENAME, build_dashboard_sqlite
from collector.models import KIND_REGULAR
from collector.query import (
    parse_query_params,
    query_conversation_detail,
    query_meta,
    query_overview,
)
from tests.helpers.db_fixtures import build_rich_payload, utc_ts


class DbEngineTimeAndToolsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.out_dir = Path(self.tmp_dir.name) / "data"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.out_dir / DB_FILENAME
        self.payload, self.now_ts = build_rich_payload()
        self.data_version = build_dashboard_sqlite(self.db_path, self.payload)

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_today_adaptive_buckets_and_weekly_thresholds(self) -> None:
        tz = -480
        early_now = utc_ts(2026, 11, 27, 0, 15, 0, tz)
        early_db = self.out_dir / "early.sqlite"
        build_dashboard_sqlite(
            early_db,
            {
                "generated_at": "2026-11-27T00:15:00+08:00",
                "root": "C:/mock",
                "models": ["M0"],
                "conversations": [{"id": "c0", "title": "Early", "workspace": "ws"}],
                "records": [
                    [utc_ts(2026, 11, 27, 0, 5, 0, tz), 0, 0, 100, 200, 50, 1.0, KIND_REGULAR],
                    [utc_ts(2026, 11, 27, 0, 14, 0, tz), 0, 0, 100, 200, 50, 1.0, KIND_REGULAR],
                ],
            },
        )
        ov_early = query_overview(
            early_db,
            parse_query_params(
                {
                    "preset": ["today"],
                    "start": [str(utc_ts(2026, 11, 27, 0, 0, 0, tz))],
                    "end": [str(utc_ts(2026, 11, 28, 0, 0, 0, tz))],
                    "tz_offset": [str(tz)],
                    "now_ts": [str(early_now)],
                }
            ),
        )
        self.assertEqual(ov_early["trend"]["mode"], "today")
        self.assertEqual(ov_early["trend"]["step_min"], 2)
        self.assertEqual(ov_early["trend"]["labels"][0], "00:00")
        self.assertEqual(ov_early["trend"]["labels"][-1], "00:14")

        span_db = self.out_dir / "span.sqlite"
        build_dashboard_sqlite(
            span_db,
            {
                "generated_at": "2026-11-27T12:00:00+08:00",
                "root": "C:/mock",
                "models": ["M0"],
                "conversations": [{"id": "c0", "title": "Long", "workspace": "ws"}],
                "records": [
                    [utc_ts(2026, 6, 1, 10, 0, 0, tz), 0, 0, 100, 200, 50, 1.0, KIND_REGULAR],
                    [utc_ts(2026, 8, 25, 10, 0, 0, tz), 0, 0, 100, 200, 50, 1.0, KIND_REGULAR],
                    [utc_ts(2026, 11, 20, 10, 0, 0, tz), 0, 0, 100, 200, 50, 1.0, KIND_REGULAR],
                ],
            },
        )
        ov_90 = query_overview(
            span_db,
            parse_query_params(
                {
                    "preset": ["custom"],
                    "start": [str(utc_ts(2026, 8, 25, 0, 0, 0, tz))],
                    "end": [str(utc_ts(2026, 11, 21, 0, 0, 0, tz))],
                    "tz_offset": [str(tz)],
                    "now_ts": [str(self.now_ts)],
                }
            ),
        )
        self.assertEqual(ov_90["trend"]["mode"], "daily")
        self.assertEqual(ov_90["speed"]["trend"]["mode"], "weekly")

        ov_long = query_overview(
            span_db,
            parse_query_params({"preset": ["all"], "tz_offset": [str(tz)], "now_ts": [str(self.now_ts)]}),
        )
        self.assertEqual(ov_long["trend"]["mode"], "weekly")
        self.assertEqual(ov_long["speed"]["trend"]["mode"], "weekly")

    def test_browser_offset_fallback_when_iana_timezone_data_is_missing(self) -> None:
        from zoneinfo import ZoneInfoNotFoundError

        from collector.query_common import _has_iana_timezone_data

        self.addCleanup(_has_iana_timezone_data.cache_clear)
        _has_iana_timezone_data.cache_clear()
        offset = {"tz_offset": ["-480"], "preset": ["all"]}
        with mock.patch("collector.query_common._load_zoneinfo_cached", side_effect=ZoneInfoNotFoundError):
            params = parse_query_params({**offset, "tz": ["Asia/Shanghai"]}, now_ts_override=self.now_ts)
            self.assertEqual(params.tz, "")
            self.assertEqual(params.tz_offset, -480)
            self.assertEqual(
                query_overview(self.db_path, params),
                query_overview(self.db_path, parse_query_params(offset, now_ts_override=self.now_ts)),
            )
            for bad_qs, err_re in (
                ({**offset, "tz": ["../UTC"]}, "无效的 tz 参数"),
                ({**offset, "tz": ["Asia/Shanghai;bad"]}, "无效的 tz 参数"),
                ({"tz": ["Asia/Shanghai"]}, "无效的 tz 参数"),
                ({"tz": ["Asia/Shanghai"], "tz_offset": ["9999"]}, "tz_offset"),
            ):
                with self.assertRaisesRegex(ValueError, err_re):
                    parse_query_params(bad_qs)

    def test_rolling_24h_drops_empty_zero_minute_tail_slot_and_preserves_active_one(self) -> None:
        from collector.query_timelines import _build_rolling_24h_timeline

        end_sec = utc_ts(2026, 11, 27, 11, 0, 0, -480)
        hit_prev = (utc_ts(2026, 11, 27, 10, 59, 10, -480), 0, 100, 0, 20, 120, None)
        tl_empty_tail = _build_rolling_24h_timeline([hit_prev], end_sec, -480)
        self.assertEqual(len(tl_empty_tail["slots"]), 24)
        self.assertEqual(tl_empty_tail["labels"][-1], "10:00")
        self.assertEqual(tl_empty_tail["slots"][-1][3], 120)

        hit_exact = (end_sec, 0, 50, 0, 10, 60, None)
        tl_active_tail = _build_rolling_24h_timeline([hit_prev, hit_exact], end_sec, -480)
        self.assertEqual(len(tl_active_tail["slots"]), 25)
        self.assertEqual(tl_active_tail["labels"][-1], "11:00")
        self.assertEqual(tl_active_tail["slots"][-1][3], 60)

    def test_dst_iana_zoneinfo_cross_boundary_and_pop_parity(self) -> None:
        """America/New_York querying Oct EDT single day from Nov EST must not shift day/hour or double PoP."""
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ny = ZoneInfo("America/New_York")
        except ZoneInfoNotFoundError:
            self.skipTest("IANA tzdata unavailable in this Python environment")
        ts_oct14_10 = int(datetime(2026, 10, 14, 10, 0, 0, tzinfo=ny).timestamp())
        ts_oct15_00 = int(datetime(2026, 10, 15, 0, 0, 0, tzinfo=ny).timestamp())
        ts_oct15_09 = int(datetime(2026, 10, 15, 9, 30, 0, tzinfo=ny).timestamp())
        ts_oct16_00 = int(datetime(2026, 10, 16, 0, 0, 0, tzinfo=ny).timestamp())
        ts_oct31_22 = int(datetime(2026, 10, 31, 22, 0, 0, tzinfo=ny).timestamp())
        ts_nov01_22 = int(datetime(2026, 11, 1, 22, 0, 0, tzinfo=ny).timestamp())
        nov_now = int(datetime(2026, 11, 15, 12, 0, 0, tzinfo=ny).timestamp())

        dst_db = self.out_dir / "dst.sqlite"
        build_dashboard_sqlite(
            dst_db,
            {
                "generated_at": "2026-11-15T12:00:00-05:00",
                "root": "C:/mock",
                "models": ["M0"],
                "conversations": [{"id": "c0", "title": "DST", "workspace": "ws"}],
                "records": [
                    [ts_oct14_10, 0, 0, 1000, 0, 100, 1.0, KIND_REGULAR],
                    [ts_oct15_09, 0, 0, 2000, 0, 200, 2.0, KIND_REGULAR],
                    [ts_oct31_22, 0, 0, 3000, 0, 300, 3.0, KIND_REGULAR],
                    [ts_nov01_22, 0, 0, 4000, 0, 400, 4.0, KIND_REGULAR],
                ],
            },
        )

        p_oct15 = parse_query_params(
            {
                "preset": ["custom"],
                "start": [str(ts_oct15_00)],
                "end": [str(ts_oct16_00)],
                "tz": ["America/New_York"],
                "tz_offset": ["300"],
                "now_ts": [str(nov_now)],
            }
        )
        ov_oct15 = query_overview(dst_db, p_oct15)
        self.assertEqual(ov_oct15["trend"]["mode"], "pastDay")
        self.assertEqual(len(ov_oct15["trend"]["labels"]), 24)
        self.assertEqual(ov_oct15["kpi"]["requests"], 1)
        self.assertEqual(ov_oct15["kpi"]["active_hours"], 1)
        self.assertEqual(ov_oct15["active_hours"], 1)
        self.assertEqual(ov_oct15["heatmap"]["matrix"][3][9], 2200)
        self.assertEqual(ov_oct15["heatmap"]["matrix"][3][8], 0)
        self.assertIsNotNone(ov_oct15["prev_kpi"])
        self.assertEqual(ov_oct15["prev_kpi"]["label"], "较前 1 日")
        self.assertEqual(ov_oct15["prev_kpi"]["period_desc"], "2026-10-14")
        self.assertEqual(ov_oct15["prev_kpi"]["total"], 1100)

        ov_all_ny = query_overview(
            dst_db,
            parse_query_params({"preset": ["all"], "tz": ["America/New_York"], "now_ts": [str(nov_now)]}),
        )
        self.assertEqual(ov_all_ny["heatmap"]["matrix"][5][22], 3300)
        self.assertEqual(ov_all_ny["heatmap"]["matrix"][6][22], 4400)

    def test_cross_midnight_pop_24h_parity_heatmap_peak_and_subagent_detail_parity(self) -> None:
        tz = -480
        nov27_0005 = utc_ts(2026, 11, 27, 0, 5, 0, tz)
        p_stale_today = parse_query_params(
            {
                "preset": ["today"],
                "start": [str(utc_ts(2026, 11, 26, 0, 0, 0, tz))],
                "end": [str(utc_ts(2026, 11, 27, 0, 0, 0, tz))],
                "tz_offset": [str(tz)],
                "now_ts": [str(nov27_0005)],
            }
        )
        ov_stale = query_overview(self.db_path, p_stale_today)
        self.assertIsNotNone(ov_stale["prev_kpi"])
        self.assertEqual(ov_stale["prev_kpi"]["label"], "较前 1 日")
        self.assertEqual(ov_stale["prev_kpi"]["period_desc"], "2026-11-25")
        self.assertEqual(ov_stale["prev_kpi"]["requests"], 2)

        from collector.query_time import _resolve_prev_bounds, _resolve_time_bounds

        p_24h_auto = parse_query_params({"preset": ["24h"], "tz_offset": [str(tz)], "now_ts": [str(self.now_ts)]})
        b24 = _resolve_time_bounds(p_24h_auto)
        pb24 = _resolve_prev_bounds(p_24h_auto, b24, utc_ts(2026, 11, 20, 10, 0, 0, tz))
        self.assertIsNotNone(pb24)
        assert b24.start_ts is not None and b24.end_ts is not None and pb24 is not None
        self.assertEqual(b24.end_ts - b24.start_ts, 86400)
        self.assertEqual(pb24.end_ts - pb24.start_ts, 86400)
        self.assertEqual(pb24.end_ts, b24.start_ts)

        from collector.query_summaries import _build_heatmap_summary

        mat = [[0] * 24 for _ in range(7)]
        mat[0][10] = 5000
        for wd in range(5):
            mat[wd][14] = 2000
        hm = _build_heatmap_summary(mat)
        self.assertEqual(hm["peak_hour"], 14)
        self.assertEqual(hm["peak_hour_total"], 10000)
        self.assertEqual(hm["max_cell_day"], 0)
        self.assertEqual(hm["max_cell_hour"], 10)
        self.assertEqual(hm["max_val"], 5000)

        p_filt = parse_query_params({"preset": ["all"], "models": ["3"], "tz_offset": [str(tz)], "now_ts": [str(self.now_ts)]})
        ov_filt = query_overview(self.db_path, p_filt)
        self.assertEqual(ov_filt["kpi"]["active_hours"], 1)
        self.assertEqual(ov_filt["active_hours"], 1)
        self.assertEqual(ov_filt["trend"]["mode"], "today")

        p_all = parse_query_params({"preset": ["all"], "tz_offset": [str(tz)], "rollup": ["1"]})
        det_root = query_conversation_detail(self.db_path, "conv-root-1", p_all)
        self.assertIsNotNone(det_root)
        assert det_root is not None
        self.assertIn("sub_max_ctx_pct", det_root["context"])
        self.assertIn("max_ctx_pct", det_root["context"])
        self.assertAlmostEqual(det_root["context"]["max_ctx_pct"], 50.0, places=3)
        sub0 = det_root["subagents"][0]
        self.assertEqual(sub0["peak_ctx"], 40_000)
        self.assertEqual(sub0["all_peak_ctx"], 100_000)
        self.assertEqual(sub0["compaction_tokens"], 101_500)
        self.assertTrue(sub0["has_regular"])
        self.assertAlmostEqual(sub0["max_ctx_pct"], (100_000 / 256_000) * 100.0, places=3)

        det_sub = query_conversation_detail(
            self.db_path, "conv-sub-1", parse_query_params({"preset": ["all"], "tz_offset": [str(tz)], "rollup": ["0"]})
        )
        self.assertIsNotNone(det_sub)
        assert det_sub is not None
        self.assertEqual(det_sub["conv"]["workspace_path"], "d:/demo-workspace")

        meta_db = self.out_dir / "meta_sync.sqlite"
        p_with_sync = dict(self.payload)
        p_with_sync["summary"] = {"collect_elapsed_ms": 182}
        build_dashboard_sqlite(meta_db, p_with_sync)
        m = query_meta(meta_db)
        self.assertEqual(m["last_sync_ms"], 182)
        self.assertGreaterEqual(len(m["workspaces"]), 4)

    def test_merged_multiday_speed_ttft_single_scan_sparklines_and_ttft_pop(self) -> None:
        import sqlite3

        from collector.core import sqlite_io

        tz = -480
        db = self.out_dir / "merged_speed_ttft.sqlite"
        # Prev period: 2026-11-22..2026-11-24 (3 days); Current period: 2026-11-25..2026-11-27 (3 days, 11-26 is empty gap).
        t_prev1 = utc_ts(2026, 11, 22, 10, 0, 0, tz)
        t_prev2 = utc_ts(2026, 11, 23, 10, 0, 0, tz)
        t_prev3 = utc_ts(2026, 11, 24, 10, 0, 0, tz)
        t_d1_a = utc_ts(2026, 11, 25, 9, 0, 0, tz)
        t_d1_b = utc_ts(2026, 11, 25, 11, 0, 0, tz)
        t_d3_a = utc_ts(2026, 11, 27, 9, 0, 0, tz)
        t_d3_b = utc_ts(2026, 11, 27, 10, 0, 0, tz)
        t_d3_bad = utc_ts(2026, 11, 27, 11, 0, 0, tz)

        build_dashboard_sqlite(
            db,
            {
                "generated_at": "2026-11-27T15:30:00+08:00",
                "root": "C:/mock",
                "models": ["M0"],
                "conversations": [{"id": "c0", "title": "Merged", "workspace": "ws"}],
                "records": [
                    [t_prev1, 0, 0, 100, 0, 100, 2.0, KIND_REGULAR, 0.5],
                    [t_prev2, 0, 0, 100, 0, 200, 4.0, KIND_REGULAR, 1.5],
                    [t_prev3, 0, 0, 100, 0, 300, 5.0, KIND_REGULAR, 2.5],
                    # Day 1 (2026-11-25): speeds 50 & 150 -> P50 = 100; TTFTs 1.0 & 3.0 -> P50 = 2.0
                    [t_d1_a, 0, 0, 100, 0, 100, 2.0, KIND_REGULAR, 1.0],
                    [t_d1_b, 0, 0, 100, 0, 600, 4.0, KIND_REGULAR, 3.0],
                    # Day 3 (2026-11-27): speeds 100, 200, 50 -> P50 = 100; valid TTFTs: 0.4, 0 (excluded), 9.0 (>dur, excluded)
                    [t_d3_a, 0, 0, 100, 0, 200, 2.0, KIND_REGULAR, 0.4],
                    [t_d3_b, 0, 0, 100, 0, 400, 2.0, KIND_REGULAR, 0.0],
                    [t_d3_bad, 0, 0, 100, 0, 100, 2.0, KIND_REGULAR, 9.0],
                ],
            },
        )

        traced_sql: list[str] = []
        real_ro = sqlite_io.connect_dashboard_ro_with_retry

        def tracing_ro(p: Path, **kw: object) -> sqlite3.Connection:
            c = real_ro(p, **kw)
            c.set_trace_callback(traced_sql.append)
            return c

        p_multi = parse_query_params(
            {
                "preset": ["custom"],
                "start": [str(utc_ts(2026, 11, 25, 0, 0, 0, tz))],
                "end": [str(utc_ts(2026, 11, 28, 0, 0, 0, tz))],
                "tz_offset": [str(tz)],
                "now_ts": [str(self.now_ts)],
            }
        )
        with mock.patch("collector.queries.db_snapshot.connect_dashboard_ro_with_retry", side_effect=tracing_ro):
            ov = query_overview(db, p_multi)

        # Merged multi-day speed+TTFT scan: exactly 1 scan combining output_tokens/dur_s and ttft_s, 0 separate SELECT ts, ttft_s.
        merged_scans = [s for s in traced_sql if "CAST(output_tokens AS REAL) / dur_s" in s and "ttft_s" in s]
        self.assertEqual(len(merged_scans), 1, msg=traced_sql)
        self.assertFalse(any("SELECT ts, ttft_s FROM records" in s for s in traced_sql), msg=traced_sql)

        # TTFT PoP in prev_kpi.
        self.assertIsNotNone(ov["prev_kpi"])
        self.assertEqual(ov["prev_kpi"]["ttft_samples"], 3)
        self.assertAlmostEqual(ov["prev_kpi"]["ttft_p50_s"], 1.5, places=4)

        # Daily sparklines + speed.trend.tooltip_labels + speed.ttft_trend alignment.
        expected_days = ["2026-11-25", "2026-11-26", "2026-11-27"]
        self.assertEqual(ov["sparklines"]["labels"], expected_days)
        self.assertEqual(ov["sparklines"]["tooltip_labels"], expected_days)
        self.assertEqual(ov["sparklines"]["speed"], [100.0, None, 100.0])
        self.assertEqual(ov["sparklines"]["ttft"], [2.0, None, 0.4])
        self.assertEqual(ov["speed"]["trend"]["tooltip_labels"], expected_days)
        self.assertEqual(ov["speed"]["ttft_samples"], 3)
        self.assertAlmostEqual(ov["speed"]["ttft_p50_s"], 1.0, places=4)
        self.assertAlmostEqual(ov["speed"]["ttft_avg_s"], (1.0 + 3.0 + 0.4) / 3.0, places=4)
        self.assertAlmostEqual(ov["speed"]["ttft_valid_sum_s"], 4.4, places=4)
        self.assertEqual(ov["speed"]["ttft_bins"], [1, 1, 1, 0, 0, 0])
        ttft_tr = ov["speed"]["ttft_trend"]
        self.assertEqual(ttft_tr["mode"], "daily")
        self.assertIn("中位数 / P90", ttft_tr["subtitle"])
        self.assertNotIn("P50", ttft_tr["subtitle"])
        self.assertIn("中位数 / P90", ov["speed"]["trend"]["subtitle"])
        self.assertNotIn("P50", ov["speed"]["trend"]["subtitle"])
        self.assertEqual(ttft_tr["labels"], ["11-25", "11-26", "11-27"])
        self.assertEqual(ttft_tr["tooltip_labels"], expected_days)
        self.assertEqual(ttft_tr["p50"], [2.0, None, 0.4])
        self.assertEqual(len(ttft_tr["p90"]), 3)
        self.assertAlmostEqual(ttft_tr["p90"][0], 2.8, places=4)
        self.assertIsNone(ttft_tr["p90"][1])
        self.assertAlmostEqual(ttft_tr["p90"][2], 0.4, places=4)

        # Per-model TTFT stats in models_summary (zero extra scan).
        m0 = ov["models_summary"][0]
        self.assertEqual(m0["ttft_samples"], 3)
        self.assertAlmostEqual(m0["p50_ttft_s"], 1.0, places=4)
        self.assertAlmostEqual(m0["p90_ttft_s"], 2.6, places=4)
        self.assertAlmostEqual(m0["avg_ttft_s"], 4.4 / 3.0, places=4)

        # Intraday (today) mode also merges speed+TTFT in a single scan and aligns sparklines.
        traced_sql.clear()
        p_today = parse_query_params(
            {
                "preset": ["today"],
                "start": [str(utc_ts(2026, 11, 27, 0, 0, 0, tz))],
                "end": [str(utc_ts(2026, 11, 28, 0, 0, 0, tz))],
                "tz_offset": [str(tz)],
                "now_ts": [str(self.now_ts)],
            }
        )
        with mock.patch("collector.queries.db_snapshot.connect_dashboard_ro_with_retry", side_effect=tracing_ro):
            ov_today = query_overview(db, p_today)
        self.assertFalse(any("SELECT ts, ttft_s FROM records" in s for s in traced_sql), msg=traced_sql)
        self.assertEqual(ov_today["speed"]["ttft_samples"], 1)
        self.assertAlmostEqual(ov_today["speed"]["ttft_p50_s"], 0.4, places=4)
        self.assertAlmostEqual(ov_today["speed"]["ttft_avg_s"], 0.4, places=4)
        self.assertAlmostEqual(ov_today["speed"]["ttft_valid_sum_s"], 0.4, places=4)
        self.assertEqual(ov_today["speed"]["ttft_bins"], [1, 0, 0, 0, 0, 0])
        self.assertEqual(len(ov_today["sparklines"]["speed"]), len(ov_today["sparklines"]["labels"]))
        self.assertEqual(len(ov_today["sparklines"]["ttft"]), len(ov_today["sparklines"]["labels"]))
        self.assertEqual(ov_today["speed"]["ttft_trend"]["mode"], "today")
        self.assertEqual(ov_today["speed"]["ttft_trend"]["p50"], ov_today["sparklines"]["ttft"])
        self.assertEqual(ov_today["speed"]["ttft_trend"]["p90"], ov_today["sparklines"]["ttft"])
        self.assertEqual(ov_today["models_summary"][0]["ttft_samples"], 1)
        self.assertAlmostEqual(ov_today["models_summary"][0]["avg_ttft_s"], 0.4, places=4)

        # Legacy schema v3 DB (without ttft_s column) degrades safely without error.
        v3_db = self.out_dir / "legacy_v3.sqlite"
        build_dashboard_sqlite(v3_db, self.payload)
        conn = sqlite3.connect(str(v3_db))
        try:
            conn.execute("UPDATE meta SET value = '3' WHERE key = 'schema_version'")
            conn.commit()
        finally:
            conn.close()
        ov_v3 = query_overview(v3_db, p_multi)
        self.assertEqual(ov_v3["speed"]["ttft_samples"], 0)
        self.assertIsNone(ov_v3["speed"]["ttft_p50_s"])
        self.assertIsNone(ov_v3["speed"]["ttft_avg_s"])
        self.assertEqual(ov_v3["speed"]["ttft_valid_sum_s"], 0.0)
        self.assertEqual(ov_v3["speed"]["ttft_bins"], [0, 0, 0, 0, 0, 0])
        self.assertEqual(ov_v3["speed"]["ttft_trend"]["labels"], [])
        self.assertIsNone(ov_v3["speed"]["ttft_trend"]["tooltip_labels"])
        self.assertEqual(ov_v3["speed"]["ttft_trend"]["p50"], [])
        self.assertEqual(ov_v3["speed"]["ttft_trend"]["p90"], [])
        for ms in ov_v3["models_summary"]:
            self.assertEqual(ms["ttft_samples"], 0)
            self.assertIsNone(ms["p50_ttft_s"])
            self.assertIsNone(ms["p90_ttft_s"])
            self.assertIsNone(ms["avg_ttft_s"])
        self.assertEqual(ov_v3["prev_kpi"]["ttft_samples"], 0)
        self.assertIsNone(ov_v3["prev_kpi"]["ttft_p50_s"])

    def test_ttft_histogram_boundaries_per_model_and_weekly_trend_mode(self) -> None:
        tz = -480
        db = self.out_dir / "ttft_hist_weekly.sqlite"
        # Span > 60 days (2026-08-01..2026-11-27) so ttft_trend switches to weekly while sparklines.ttft stays daily.
        # Cover all 6 histogram boundaries: [0,1), [1,2), [2,5), [5,10), [10,20), [20,+inf) across 2 models.
        t_aug = utc_ts(2026, 8, 1, 10, 0, 0, tz)
        t_sep = utc_ts(2026, 9, 15, 10, 0, 0, tz)
        t_nov = utc_ts(2026, 11, 27, 10, 0, 0, tz)
        build_dashboard_sqlite(
            db,
            {
                "generated_at": "2026-11-27T12:00:00+08:00",
                "root": "C:/mock",
                "models": ["Fast-Model", "Slow-Model"],
                "conversations": [{"id": "c0", "title": "Weekly TTFT", "workspace": "ws"}],
                "records": [
                    [t_aug, 0, 0, 100, 0, 100, 30.0, KIND_REGULAR, 0.99],
                    [t_aug + 10, 0, 0, 100, 0, 100, 30.0, KIND_REGULAR, 1.0],
                    [t_sep, 0, 0, 100, 0, 100, 30.0, KIND_REGULAR, 2.0],
                    [t_sep + 10, 0, 1, 100, 0, 100, 30.0, KIND_REGULAR, 5.0],
                    [t_nov, 0, 1, 100, 0, 100, 30.0, KIND_REGULAR, 10.0],
                    [t_nov + 10, 0, 1, 100, 0, 100, 30.0, KIND_REGULAR, 20.0],
                    # Extra record for Slow-Model without TTFT (ttft_s=0) must not dilute ttft_samples/avg.
                    [t_nov + 20, 0, 1, 100, 0, 100, 5.0, KIND_REGULAR, 0.0],
                ],
            },
        )
        ov = query_overview(
            db,
            parse_query_params({"preset": ["all"], "tz_offset": [str(tz)], "now_ts": [str(self.now_ts)]}),
        )
        spd = ov["speed"]
        self.assertEqual(spd["ttft_samples"], 6)
        self.assertEqual(spd["ttft_bins"], [1, 1, 1, 1, 1, 1])
        self.assertAlmostEqual(spd["ttft_valid_sum_s"], 38.99, places=4)
        self.assertAlmostEqual(spd["ttft_avg_s"], 38.99 / 6.0, places=4)
        self.assertEqual(spd["ttft_trend"]["mode"], "weekly")
        self.assertIsNone(spd["ttft_trend"]["tooltip_labels"])
        self.assertEqual(len(spd["ttft_trend"]["p50"]), len(spd["ttft_trend"]["labels"]))
        self.assertEqual(len(spd["ttft_trend"]["p90"]), len(spd["ttft_trend"]["labels"]))
        self.assertTrue(all(lbl.endswith(" 周") for lbl in spd["ttft_trend"]["labels"]))
        # sparklines.ttft remains strictly daily aligned with daily_keys.
        self.assertEqual(len(ov["sparklines"]["ttft"]), len(ov["sparklines"]["labels"]))
        self.assertEqual(ov["sparklines"]["labels"][0], "2026-08-01")

        by_name = {m["name"]: m for m in ov["models_summary"]}
        fast = by_name["Fast-Model"]
        self.assertEqual(fast["ttft_samples"], 3)
        self.assertAlmostEqual(fast["p50_ttft_s"], 1.0, places=4)
        self.assertAlmostEqual(fast["p90_ttft_s"], 1.8, places=4)
        self.assertAlmostEqual(fast["avg_ttft_s"], 3.99 / 3.0, places=4)
        slow = by_name["Slow-Model"]
        self.assertEqual(slow["ttft_samples"], 3)
        self.assertAlmostEqual(slow["p50_ttft_s"], 10.0, places=4)
        self.assertAlmostEqual(slow["p90_ttft_s"], 18.0, places=4)
        self.assertAlmostEqual(slow["avg_ttft_s"], 35.0 / 3.0, places=4)
