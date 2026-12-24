"""Unit tests for SQLite schema, overview parity, SQL pagination/search, and drawer/CSV export."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

import tests.helpers  # noqa: F401
from collector.db import (
    DB_FILENAME,
    DB_SCHEMA_VERSION,
    build_dashboard_sqlite,
    is_dashboard_sqlite_fresh,
)
from collector.models import KIND_REGULAR
from collector.query import (
    csv_escape_cell,
    export_conversations_csv,
    parse_query_params,
    query_conversation_detail,
    query_conversations,
    query_meta,
    query_overview,
)
from tests.helpers.db_fixtures import build_rich_payload, utc_ts


class DbEngineCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.out_dir = Path(self.tmp_dir.name) / "data"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.out_dir / DB_FILENAME
        self.payload, self.now_ts = build_rich_payload()
        self.data_version = build_dashboard_sqlite(self.db_path, self.payload)

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_schema_journal_mode_indexes_tree_and_context_stats(self) -> None:
        self.assertTrue(self.db_path.is_file())
        self.assertTrue(is_dashboard_sqlite_fresh(self.db_path, self.data_version))
        self.assertFalse(is_dashboard_sqlite_fresh(self.db_path, "wrong-version"))

        self.assertFalse(Path(f"{self.db_path}-wal").exists())
        self.assertFalse(Path(f"{self.db_path}-shm").exists())

        conn = sqlite3.connect(str(self.db_path))
        try:
            jm = conn.execute("PRAGMA journal_mode").fetchone()[0]
            self.assertEqual(str(jm).lower(), "delete")

            indexes = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='index'"
                ).fetchall()
            }
            for req_idx in (
                "idx_rec_ts_model_ws",
                "idx_rec_model_ts",
                "idx_rec_ws_ts",
                "idx_rec_root_ts",
                "idx_rec_conv_ts",
                "idx_conv_root",
            ):
                self.assertIn(req_idx, indexes)

            meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
            self.assertEqual(meta["schema_version"], str(DB_SCHEMA_VERSION))
            self.assertEqual(meta["data_version"], self.data_version)
            self.assertEqual(meta["total_records"], str(len(self.payload["records"])))

            convs = {
                r[1]: r
                for r in conn.execute(
                    "SELECT idx, id, workspace, is_subagent, root_idx, depth, descendant_count, "
                    "cur_ctx, peak_ctx, just_compacted, compaction_tokens, orphan "
                    "FROM conversations"
                ).fetchall()
            }
            c0 = convs["conv-root-1"]
            self.assertEqual(c0[3], 0)
            self.assertEqual(c0[4], 0)
            self.assertEqual(c0[6], 1)
            self.assertEqual(c0[7], 256_000)
            self.assertEqual(c0[8], 256_000)
            self.assertEqual(c0[9], 0)

            c1 = convs["conv-sub-1"]
            self.assertEqual(c1[2], "demo-workspace")
            self.assertEqual(c1[3], 1)
            self.assertEqual(c1[4], 0)
            self.assertEqual(c1[5], 1)
            self.assertEqual(c1[7], 0)
            self.assertEqual(c1[9], 1)
            self.assertEqual(c1[10], 101_500)

            c2 = convs["conv-human-quote"]
            self.assertEqual(c2[2], "otherProj")
            self.assertEqual(c2[3], 0)
            self.assertEqual(c2[4], 2)

            c3 = convs["conv-orphan"]
            self.assertEqual(c3[2], "(无工作区)")
            self.assertEqual(c3[3], 1)
            self.assertEqual(c3[4], 3)
            self.assertEqual(c3[11], 1)

            ca, cb = convs["conv-cycle-a"], convs["conv-cycle-b"]
            self.assertEqual(ca[4], cb[4])
            self.assertEqual({ca[5], cb[5]}, {0, 1})
        finally:
            conn.close()

    def test_query_meta_and_overview_parity_all_presets(self) -> None:
        meta = query_meta(self.db_path)
        self.assertTrue(meta["ok"])
        self.assertEqual(meta["api_version"], 1)
        self.assertEqual(meta["data_version"], self.data_version)
        self.assertEqual(meta["total_records"], len(self.payload["records"]))
        self.assertEqual(meta["total_convs"], 6)
        self.assertEqual(len(meta["models"]), 4)
        self.assertGreaterEqual(len(meta["workspaces"]), 4)

        p_all = parse_query_params({"preset": ["all"], "tz_offset": ["-480"], "now_ts": [str(self.now_ts)]})
        ov_all = query_overview(self.db_path, p_all)
        expected_inp = sum(r[3] for r in self.payload["records"])
        expected_cch = sum(r[4] for r in self.payload["records"])
        expected_out = sum(r[5] for r in self.payload["records"])
        self.assertEqual(ov_all["kpi"]["input"], expected_inp)
        self.assertEqual(ov_all["kpi"]["cache_read"], expected_cch)
        self.assertEqual(ov_all["kpi"]["output"], expected_out)
        self.assertEqual(ov_all["kpi"]["total"], expected_inp + expected_cch + expected_out)
        self.assertEqual(ov_all["kpi"]["requests"], 11)
        self.assertIsNone(ov_all["prev_kpi"])
        self.assertEqual(ov_all["heatmap"]["total"], ov_all["kpi"]["total"])
        self.assertEqual(len(ov_all["heatmap"]["matrix"]), 7)
        self.assertEqual(len(ov_all["heatmap"]["matrix"][0]), 24)
        self.assertEqual(len(ov_all["heatmap"]["bands"]), 4)
        self.assertEqual(sum(b["total"] for b in ov_all["heatmap"]["bands"]), ov_all["kpi"]["total"])
        self.assertEqual(ov_all["speed"]["valid_samples"], 8)
        self.assertEqual(sum(ov_all["speed"]["histogram"]), 8)

        day_start = utc_ts(2026, 11, 27, 0, 0, 0, -480)
        day_end = utc_ts(2026, 11, 28, 0, 0, 0, -480)
        p_today = parse_query_params(
            {
                "preset": ["today"],
                "start": [str(day_start)],
                "end": [str(day_end)],
                "tz_offset": ["-480"],
                "now_ts": [str(self.now_ts)],
            }
        )
        ov_today = query_overview(self.db_path, p_today)
        self.assertEqual(ov_today["kpi"]["requests"], 5)
        self.assertEqual(ov_today["kpi"]["main_convs"], 2)
        self.assertEqual(ov_today["kpi"]["merged_subagents"], 1)
        self.assertEqual(ov_today["trend"]["mode"], "today")
        self.assertEqual(ov_today["trend"]["step_min"], 60)
        self.assertEqual(len(ov_today["trend"]["labels"]), 16)

        prev = ov_today["prev_kpi"]
        self.assertIsNotNone(prev)
        self.assertEqual(prev["label"], "较昨日同期")
        self.assertIn("2026-11-26 00:00–15:30", prev["period_desc"])
        self.assertEqual(prev["requests"], 2)
        self.assertEqual(prev["total"], (5_000 + 15_000 + 500) + (3_000 + 6_000 + 400))
        self.assertEqual(len(prev["by_model"]), 2)

        p_90d = parse_query_params(
            {"preset": ["90d"], "tz_offset": ["-480"], "now_ts": [str(self.now_ts)]}
        )
        ov_90d = query_overview(self.db_path, p_90d)
        self.assertIsNone(ov_90d["prev_kpi"])

        p_24h = parse_query_params(
            {
                "preset": ["24h"],
                "start": [str(self.now_ts - 86399)],
                "end": [str(self.now_ts + 1)],
                "tz_offset": ["-480"],
                "now_ts": [str(self.now_ts)],
            }
        )
        ov_24h = query_overview(self.db_path, p_24h)
        self.assertEqual(ov_24h["kpi"]["requests"], 6)
        self.assertEqual(ov_24h["trend"]["mode"], "rolling24h")
        self.assertEqual(len(ov_24h["trend"]["labels"]), 25)
        self.assertEqual(ov_24h["trend"]["tooltip_labels"][0], "11-26 15:30–15:59")
        self.assertEqual(ov_24h["trend"]["tooltip_labels"][-1], "11-27 15:00–15:30")
        self.assertIn("11-27", ov_24h["trend"]["labels"])

        p_none = parse_query_params({"preset": ["all"], "models": ["none"], "tz_offset": ["-480"]})
        ov_none = query_overview(self.db_path, p_none)
        self.assertEqual(ov_none["kpi"]["total"], 0)
        self.assertEqual(ov_none["kpi"]["requests"], 0)

        p_ws_none = parse_query_params({"preset": ["all"], "workspaces_none": ["1"], "tz_offset": ["-480"]})
        ov_ws_none = query_overview(self.db_path, p_ws_none)
        self.assertEqual(ov_ws_none["kpi"]["total"], 0)

    def test_true_sql_pagination_sorting_and_subagent_search(self) -> None:
        tz = -480
        base_ts = utc_ts(2026, 11, 27, 10, 0, 0, tz)
        convs = []
        recs = []
        for i in range(25):
            convs.append(
                {
                    "id": f"root-{i:02d}",
                    "title": f"会话任务 {i:02d}",
                    "workspace": "ws-alpha" if i % 2 == 0 else "ws-beta",
                    "workspace_path": f"d:/ws-{i % 2}",
                    "parent": "",
                    "agent": "",
                    "user_msgs": i + 1,
                    "first_ts": base_ts + i * 60,
                    "last_ts": base_ts + i * 60,
                    "ctx_limit": 256_000,
                    "compactions": 0,
                }
            )
            dur = 0.0 if i == 0 else float(i + 1)
            recs.append([base_ts + i * 60, i, i % 2, (i + 1) * 1000, 500, (i + 1) * 100, dur, KIND_REGULAR])

        convs.append(
            {
                "id": "sub-of-03",
                "title": "Cloudflare 边缘缓存排查",
                "workspace": "",
                "workspace_path": "",
                "parent": "root-03",
                "agent": "edge-specialist",
                "user_msgs": 0,
                "first_ts": base_ts + 500,
                "last_ts": base_ts + 500,
                "ctx_limit": 128_000,
                "compactions": 0,
            }
        )
        recs.append([base_ts + 500, 25, 0, 100, 100, 50, 2.0, KIND_REGULAR])

        pag_db = self.out_dir / "pag.sqlite"
        build_dashboard_sqlite(
            pag_db,
            {
                "generated_at": "2026-11-27T15:30:00+08:00",
                "root": "C:/mock",
                "models": ["Model-Alpha", "Model-Beta"],
                "conversations": convs,
                "records": recs,
            },
        )

        p1 = query_conversations(pag_db, parse_query_params({"preset": ["all"], "page": ["1"], "page_size": ["10"]}))
        p2 = query_conversations(pag_db, parse_query_params({"preset": ["all"], "page": ["2"], "page_size": ["10"]}))
        p3 = query_conversations(pag_db, parse_query_params({"preset": ["all"], "page": ["3"], "page_size": ["10"]}))
        self.assertEqual(p1["total"], 25)
        self.assertEqual(p1["total_pages"], 3)
        self.assertEqual(p1["merged_subagents"], 1)
        self.assertEqual(len(p1["items"]), 10)
        self.assertEqual(len(p2["items"]), 10)
        self.assertEqual(len(p3["items"]), 5)
        ids_p1 = {x["id"] for x in p1["items"]}
        ids_p2 = {x["id"] for x in p2["items"]}
        self.assertTrue(ids_p1.isdisjoint(ids_p2))
        self.assertEqual(p1["items"][0]["id"], "root-24")

        p99 = query_conversations(pag_db, parse_query_params({"preset": ["all"], "page": ["99"], "page_size": ["10"]}))
        self.assertEqual(p99["page"], 3)
        self.assertEqual(len(p99["items"]), 5)

        for d in ("asc", "desc"):
            ps = query_conversations(
                pag_db,
                parse_query_params({"preset": ["all"], "sort": ["speed"], "dir": [d], "page": ["1"], "page_size": ["50"]}),
            )
            self.assertIsNone(ps["items"][-1]["weighted_speed"])
            self.assertEqual(ps["items"][-1]["id"], "root-00")

        for kw in ("Cloudflare", "edge-specialist"):
            sr = query_conversations(pag_db, parse_query_params({"preset": ["all"], "search": [kw]}))
            self.assertEqual(sr["total"], 1)
            self.assertEqual(sr["items"][0]["id"], "root-03")
            self.assertEqual(sr["items"][0]["active_subagent_count"], 1)
            self.assertEqual(sr["items"][0]["sub_tokens"], 250)

    def test_lazy_drawer_rollup_drilldown_and_csv_formula_guard(self) -> None:
        p_all = parse_query_params({"preset": ["all"], "tz_offset": ["-480"], "rollup": ["1"]})
        d_root = query_conversation_detail(self.db_path, "conv-root-1", p_all)
        self.assertIsNotNone(d_root)
        assert d_root is not None
        self.assertTrue(d_root["rollup"])
        self.assertEqual(d_root["stats"]["main_requests"], 4)
        self.assertEqual(d_root["stats"]["sub_requests"], 2)
        self.assertEqual(d_root["stats"]["requests"], 6)
        self.assertEqual(d_root["context"]["cur_ctx"], 256_000)
        self.assertAlmostEqual(d_root["context"]["ctx_pct"], 50.0, places=3)
        self.assertFalse(d_root["context"]["just_compacted"])
        self.assertEqual(d_root["context"]["main_compactions"], 1)
        self.assertEqual(d_root["context"]["sub_compactions"], 1)
        self.assertEqual(d_root["context"]["total_compactions"], 2)
        self.assertEqual(len(d_root["subagents"]), 1)
        self.assertEqual(d_root["subagents"][0]["id"], "conv-sub-1")
        self.assertTrue(d_root["subagents"][0]["just_compacted"])
        self.assertEqual(d_root["timeline"]["count"], 6)
        self.assertTrue(any("子代理" in lbl for lbl in d_root["timeline"]["labels"]))

        p_sub = parse_query_params({"preset": ["all"], "tz_offset": ["-480"], "rollup": ["0"]})
        d_sub = query_conversation_detail(self.db_path, "conv-sub-1", p_sub)
        self.assertIsNotNone(d_sub)
        assert d_sub is not None
        self.assertFalse(d_sub["rollup"])
        self.assertEqual(d_sub["stats"]["requests"], 2)
        self.assertTrue(d_sub["context"]["just_compacted"])
        self.assertEqual(d_sub["context"]["cur_ctx"], 0)
        self.assertIsNone(d_sub["context"]["ctx_pct"])
        self.assertEqual(d_sub["conv"]["root_id"], "conv-root-1")
        self.assertEqual(d_sub["conv"]["parent_title"], "主会话：SQLite 架构重构")
        self.assertEqual(d_sub["subagents"], [])

        self.assertIsNone(query_conversation_detail(self.db_path, "does-not-exist", p_all))

        csv_bytes, ver = export_conversations_csv(self.db_path, p_all)
        self.assertEqual(ver, self.data_version)
        self.assertTrue(csv_bytes.startswith(b"\xef\xbb\xbf"))
        csv_text = csv_bytes.decode("utf-8-sig")
        self.assertIn("会话ID,标题,类型,Agent,工作区", csv_text.splitlines()[0])
        self.assertIn("'=CMD|", csv_text)
        for dangerous in ("=1+1", "+SUM(A1)", "-2+3", "@foo", "\tcmd", "  =evil", "＝全角"):
            self.assertTrue(csv_escape_cell(dangerous).lstrip('"').startswith("'"), msg=dangerous)
        self.assertEqual(csv_escape_cell("-12.5%"), "-12.5%")
        self.assertEqual(csv_escape_cell(42), "42")
