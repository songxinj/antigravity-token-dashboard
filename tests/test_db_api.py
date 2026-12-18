#!/usr/bin/env python3
"""Unit & integration tests for collector/db.py, collector/query.py, and SQLite HTTP APIs."""

from __future__ import annotations

import gzip
import http.client
import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import collect  # noqa: E402
import server  # noqa: E402
from collector.db import (  # noqa: E402
    DB_FILENAME,
    DB_SCHEMA_VERSION,
    build_dashboard_sqlite,
    is_dashboard_sqlite_fresh,
)
from collector.models import (  # noqa: E402
    KIND_BROWSER_SUBAGENT,
    KIND_COMPACTION,
    KIND_REGULAR,
)
from collector.query import (  # noqa: E402
    QueryParamError,
    csv_escape_cell,
    export_conversations_csv,
    parse_query_params,
    query_conversation_detail,
    query_conversations,
    query_meta,
    query_overview,
)


def _utc_ts(y: int, m: int, d: int, hh: int = 0, mm: int = 0, ss: int = 0, tz_offset: int = -480) -> int:
    """Convert local wall-clock time (default UTC+8, tz_offset=-480) to UTC epoch seconds."""
    return int(datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc).timestamp()) + tz_offset * 60


def _build_rich_payload() -> tuple[dict, int]:
    """Construct a rich multi-day, multi-subagent, D1/D2/D3/D4/D6/D7 test payload."""
    tz = -480  # UTC+8
    now_ts = _utc_ts(2026, 11, 27, 15, 30, 0, tz)

    models = [
        "Gemini 4 Hydrogen (High)",
        "Gemini 3.8 Flash (High)",
        "Gemini Flash (Compaction)",
        "Gemini Browser Subagent",
    ]
    conversations = [
        # 0: Root main conv with 2 subagents (one direct, one grandchild)
        {
            "id": "conv-root-1",
            "title": "主会话：SQLite 架构重构",
            "workspace": "demo-workspace",
            "workspace_path": "d:/demo-workspace",
            "parent": "",
            "agent": "",
            "user_msgs": 5,
            "first_ts": _utc_ts(2026, 11, 20, 10, 0, 0, tz),
            "last_ts": _utc_ts(2026, 11, 27, 14, 20, 0, tz),
            "ctx_limit": 512_000,
            "compactions": 1,
        },
        # 1: Direct subagent of conv-root-1 (has Cloudflare in title for subagent search test)
        {
            "id": "conv-sub-1",
            "title": "Cloudflare Worker 专项排查",
            "workspace": "ignored-sub-ws",
            "workspace_path": "",
            "parent": "conv-root-1",
            "agent": "cf-auditor",
            "user_msgs": 0,
            "first_ts": _utc_ts(2026, 11, 27, 11, 10, 0, tz),
            "last_ts": _utc_ts(2026, 11, 27, 14, 15, 0, tz),
            "ctx_limit": 256_000,
            "compactions": 1,
        },
        # 2: Human @[Quote] conv pointing to conv-root-1 (D3: MUST stay standalone!)
        {
            "id": "conv-human-quote",
            "title": "=CMD|' /C calc'!A0 人类引用会话",
            "workspace": "otherProj",
            "workspace_path": "d:/otherProj",
            "parent": "conv-root-1",
            "agent": "",
            "user_msgs": 3,
            "first_ts": _utc_ts(2026, 11, 26, 9, 0, 0, tz),
            "last_ts": _utc_ts(2026, 11, 27, 10, 0, 0, tz),
            "ctx_limit": 256_000,
            "compactions": 0,
        },
        # 3: Orphan subagent (parent missing -> standalone with is_subagent=True)
        {
            "id": "conv-orphan",
            "title": "孤立子代理任务",
            "workspace": "",
            "workspace_path": "",
            "parent": "missing-parent-999",
            "agent": "orphan-worker",
            "user_msgs": 0,
            "first_ts": _utc_ts(2026, 11, 26, 14, 0, 0, tz),
            "last_ts": _utc_ts(2026, 11, 26, 14, 5, 0, tz),
            "ctx_limit": 128_000,
            "compactions": 0,
        },
        # 4 & 5: Cycle A <-> B (must break cleanly without infinite recursion)
        {
            "id": "conv-cycle-a",
            "title": "循环节点 A",
            "workspace": "cycleWs",
            "workspace_path": "d:/cycleWs",
            "parent": "conv-cycle-b",
            "agent": "loop-a",
            "user_msgs": 0,
            "first_ts": _utc_ts(2026, 11, 25, 10, 0, 0, tz),
            "last_ts": _utc_ts(2026, 11, 25, 10, 0, 0, tz),
            "ctx_limit": 0,
            "compactions": 0,
        },
        {
            "id": "conv-cycle-b",
            "title": "循环节点 B",
            "workspace": "cycleWs",
            "workspace_path": "d:/cycleWs",
            "parent": "conv-cycle-a",
            "agent": "loop-b",
            "user_msgs": 0,
            "first_ts": _utc_ts(2026, 11, 25, 11, 0, 0, tz),
            "last_ts": _utc_ts(2026, 11, 25, 11, 0, 0, tz),
            "ctx_limit": 0,
            "compactions": 0,
        },
    ]

    # Records: [ts, convIdx, modelIdx, input, cache_read, output, dur_s, kind]
    records = [
        # 2026-11-20 (earliest date in dataset -> establishes dataMinDayStart = 2026-11-20 00:00)
        [_utc_ts(2026, 11, 20, 10, 0, 0, tz), 0, 0, 10_000, 20_000, 1_000, 10.0, KIND_REGULAR],
        # 2026-11-25 (cycle nodes)
        [_utc_ts(2026, 11, 25, 10, 0, 0, tz), 4, 1, 2_000, 1_000, 300, 3.0, KIND_REGULAR],
        [_utc_ts(2026, 11, 25, 11, 0, 0, tz), 5, 1, 1_500, 500, 200, 0.0, KIND_REGULAR],
        # 2026-11-26 09:00 (BEFORE today's 15:30 cutoff -> included in D4 较昨日同期!)
        [_utc_ts(2026, 11, 26, 9, 0, 0, tz), 2, 0, 5_000, 15_000, 500, 5.0, KIND_REGULAR],
        # 2026-11-26 14:00 (BEFORE 15:30 -> included in D4 较昨日同期, orphan)
        [_utc_ts(2026, 11, 26, 14, 0, 0, tz), 3, 1, 3_000, 6_000, 400, 4.0, KIND_REGULAR],
        # 2026-11-26 20:00 (AFTER 15:30 -> excluded from D4 较昨日同期, INCLUDED in 24h & yesterday!)
        [_utc_ts(2026, 11, 26, 20, 15, 0, tz), 0, 0, 20_000, 80_000, 2_000, 20.0, KIND_REGULAR],
        # 2026-11-27 10:00 (today, human quote conv)
        [_utc_ts(2026, 11, 27, 10, 0, 0, tz), 2, 1, 4_000, 12_000, 800, 8.0, KIND_REGULAR],
        # 2026-11-27 11:10 (today, subagent regular turn)
        [_utc_ts(2026, 11, 27, 11, 10, 0, tz), 1, 1, 8_000, 32_000, 1_200, 12.0, KIND_REGULAR],
        # 2026-11-27 14:15 (today, subagent compaction AFTER regular -> just_compacted=True!)
        [_utc_ts(2026, 11, 27, 14, 15, 0, tz), 1, 2, 60_000, 40_000, 1_500, 0.0, KIND_COMPACTION],
        # 2026-11-27 14:18 (today, main conv regular turn -> cur_ctx = 100k + 156k = 256k = 50% of 512k)
        [_utc_ts(2026, 11, 27, 14, 18, 0, tz), 0, 0, 100_000, 156_000, 3_000, 30.0, KIND_REGULAR],
        # 2026-11-27 14:20 (today, browser subagent kind=2 on main conv -> MUST NOT overwrite cur_ctx!)
        [_utc_ts(2026, 11, 27, 14, 20, 0, tz), 0, 3, 2_000, 3_000, 500, 0.0, KIND_BROWSER_SUBAGENT],
    ]

    payload = {
        "generated_at": "2026-11-27T15:30:00+08:00",
        "root": "C:/mock-root",
        "models": models,
        "conversations": conversations,
        "records": records,
    }
    return payload, now_ts


class DbAndQueryEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.out_dir = Path(self.tmp_dir.name) / "data"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.out_dir / DB_FILENAME
        self.payload, self.now_ts = _build_rich_payload()
        self.data_version = build_dashboard_sqlite(self.db_path, self.payload)

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_schema_journal_mode_indexes_tree_and_context_stats(self) -> None:
        self.assertTrue(self.db_path.is_file())
        self.assertTrue(is_dashboard_sqlite_fresh(self.db_path, self.data_version))
        self.assertFalse(is_dashboard_sqlite_fresh(self.db_path, "wrong-version"))

        # No leftover -wal or -shm files (journal_mode=DELETE)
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
            # Root conv: cur_ctx = 256,000 (kind=2 browser subagent ignored!)
            c0 = convs["conv-root-1"]
            self.assertEqual(c0[3], 0)
            self.assertEqual(c0[4], 0)
            self.assertEqual(c0[6], 1)  # 1 true subagent (conv-sub-1)
            self.assertEqual(c0[7], 256_000)
            self.assertEqual(c0[8], 256_000)
            self.assertEqual(c0[9], 0)

            # Subagent: inherits root workspace, just_compacted=1, cur_ctx=0, compaction_tokens=101,500
            c1 = convs["conv-sub-1"]
            self.assertEqual(c1[2], "demo-workspace")
            self.assertEqual(c1[3], 1)
            self.assertEqual(c1[4], 0)
            self.assertEqual(c1[5], 1)
            self.assertEqual(c1[7], 0)
            self.assertEqual(c1[9], 1)
            self.assertEqual(c1[10], 101_500)

            # D3 human @[Quote] conv: NOT subagent, keeps own workspace
            c2 = convs["conv-human-quote"]
            self.assertEqual(c2[2], "otherProj")
            self.assertEqual(c2[3], 0)
            self.assertEqual(c2[4], 2)

            # Orphan subagent: standalone root with is_subagent=1 & orphan=1
            c3 = convs["conv-orphan"]
            self.assertEqual(c3[2], "(无工作区)")
            self.assertEqual(c3[3], 1)
            self.assertEqual(c3[4], 3)
            self.assertEqual(c3[11], 1)

            # Cycle A <-> B: broken safely (one becomes orphan root, other child depth=1)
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

        # 1. preset=all: exact sums across all 11 records, prev_kpi=None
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
        # Heatmap total matches grand total
        self.assertEqual(ov_all["heatmap"]["total"], ov_all["kpi"]["total"])
        self.assertEqual(len(ov_all["heatmap"]["matrix"]), 7)
        self.assertEqual(len(ov_all["heatmap"]["matrix"][0]), 24)
        self.assertEqual(len(ov_all["heatmap"]["bands"]), 4)
        self.assertEqual(sum(b["total"] for b in ov_all["heatmap"]["bands"]), ov_all["kpi"]["total"])
        # Speed histogram counts valid samples (8 records have dur > 0)
        self.assertEqual(ov_all["speed"]["valid_samples"], 8)
        self.assertEqual(sum(ov_all["speed"]["histogram"]), 8)

        # 2. preset=today + D4 elapsed-time alignment (较昨日同期 excludes 2026-11-26 20:15!)
        day_start = _utc_ts(2026, 11, 27, 0, 0, 0, -480)
        day_end = _utc_ts(2026, 11, 28, 0, 0, 0, -480)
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
        self.assertEqual(ov_today["kpi"]["main_convs"], 2)  # conv-root-1 & conv-human-quote
        self.assertEqual(ov_today["kpi"]["merged_subagents"], 1)  # conv-sub-1
        self.assertEqual(ov_today["trend"]["mode"], "today")
        self.assertEqual(ov_today["trend"]["step_min"], 60)  # 15.5h elapsed -> 60m buckets
        self.assertEqual(len(ov_today["trend"]["labels"]), 16)  # 00:00..15:00

        # D4 PoP: 2026-11-26 00:00..15:30 has ONLY 2 records (09:00 & 14:00), NOT 20:15!
        prev = ov_today["prev_kpi"]
        self.assertIsNotNone(prev)
        self.assertEqual(prev["label"], "较昨日同期")
        self.assertIn("2026-11-26 00:00–15:30", prev["period_desc"])
        self.assertEqual(prev["requests"], 2)
        self.assertEqual(prev["total"], (5_000 + 15_000 + 500) + (3_000 + 6_000 + 400))
        self.assertEqual(len(prev["by_model"]), 2)

        # 3. #108 full-history guard: preset=90d has prevStart well before 2026-11-20 -> prev_kpi=None!
        p_90d = parse_query_params(
            {"preset": ["90d"], "tz_offset": ["-480"], "now_ts": [str(self.now_ts)]}
        )
        ov_90d = query_overview(self.db_path, p_90d)
        self.assertIsNone(ov_90d["prev_kpi"])

        # 4. D6 rolling 24h: exact 86400s window & 25 clock-hour slots covering [11-26 15:30:01, 11-27 15:30:00]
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
        self.assertEqual(ov_24h["kpi"]["requests"], 6)  # 5 today + 1 at 2026-11-26 20:15
        self.assertEqual(ov_24h["trend"]["mode"], "rolling24h")
        self.assertEqual(len(ov_24h["trend"]["labels"]), 25)
        self.assertEqual(ov_24h["trend"]["tooltip_labels"][0], "11-26 15:30–15:59")
        self.assertEqual(ov_24h["trend"]["tooltip_labels"][-1], "11-27 15:00–15:30")
        self.assertIn("11-27", ov_24h["trend"]["labels"])  # Midnight tick shows MM-DD

        # 5. Empty filters (models=none & workspaces_none=1) return clean zeros
        p_none = parse_query_params({"preset": ["all"], "models": ["none"], "tz_offset": ["-480"]})
        ov_none = query_overview(self.db_path, p_none)
        self.assertEqual(ov_none["kpi"]["total"], 0)
        self.assertEqual(ov_none["kpi"]["requests"], 0)

        p_ws_none = parse_query_params({"preset": ["all"], "workspaces_none": ["1"], "tz_offset": ["-480"]})
        ov_ws_none = query_overview(self.db_path, p_ws_none)
        self.assertEqual(ov_ws_none["kpi"]["total"], 0)

    def test_true_sql_pagination_sorting_and_subagent_search(self) -> None:
        # Build a 25-root-conversation dataset to verify real pagination & sorting
        tz = -480
        base_ts = _utc_ts(2026, 11, 27, 10, 0, 0, tz)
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
            # Even indices get valid dur; index 0 gets dur=0 (null speed -> must sort LAST!)
            dur = 0.0 if i == 0 else float(i + 1)
            recs.append([base_ts + i * 60, i, i % 2, (i + 1) * 1000, 500, (i + 1) * 100, dur, KIND_REGULAR])

        # Add a subagent under root-03 with unique keyword "Cloudflare"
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

        # Page 1 vs Page 2 (page_size=10)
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
        self.assertEqual(p1["items"][0]["id"], "root-24")  # Highest total DESC

        # Page out-of-range clamps to total_pages
        p99 = query_conversations(pag_db, parse_query_params({"preset": ["all"], "page": ["99"], "page_size": ["10"]}))
        self.assertEqual(p99["page"], 3)
        self.assertEqual(len(p99["items"]), 5)

        # Sorting by speed ASC & DESC: root-00 (weighted_speed=None) MUST always be last!
        for d in ("asc", "desc"):
            ps = query_conversations(
                pag_db,
                parse_query_params({"preset": ["all"], "sort": ["speed"], "dir": [d], "page": ["1"], "page_size": ["50"]}),
            )
            self.assertIsNone(ps["items"][-1]["weighted_speed"])
            self.assertEqual(ps["items"][-1]["id"], "root-00")

        # Search matching descendant subagent title ("cloudflare") & agent ("edge-specialist")
        for kw in ("Cloudflare", "edge-specialist"):
            sr = query_conversations(pag_db, parse_query_params({"preset": ["all"], "search": [kw]}))
            self.assertEqual(sr["total"], 1)
            self.assertEqual(sr["items"][0]["id"], "root-03")
            self.assertEqual(sr["items"][0]["active_subagent_count"], 1)
            self.assertEqual(sr["items"][0]["sub_tokens"], 250)

    def test_lazy_drawer_rollup_drilldown_and_csv_formula_guard(self) -> None:
        # 1. Root rollup=1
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

        # 2. Subagent drill-down rollup=0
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

        # 3. Unknown conv_id -> None
        self.assertIsNone(query_conversation_detail(self.db_path, "does-not-exist", p_all))

        # 4. CSV UTF-8 BOM & formula injection guard
        csv_bytes, ver = export_conversations_csv(self.db_path, p_all)
        self.assertEqual(ver, self.data_version)
        self.assertTrue(csv_bytes.startswith(b"\xef\xbb\xbf"))
        csv_text = csv_bytes.decode("utf-8-sig")
        self.assertIn("会话ID,标题,类型,Agent,工作区", csv_text.splitlines()[0])
        # Formula payload "=CMD|..." must be prefixed with single quote
        self.assertIn("'=CMD|", csv_text)
        # Unit check on csv_escape_cell edge cases
        for dangerous in ("=1+1", "+SUM(A1)", "-2+3", "@foo", "\tcmd", "  =evil", "＝全角"):
            self.assertTrue(csv_escape_cell(dangerous).lstrip('"').startswith("'"), msg=dangerous)
        self.assertEqual(csv_escape_cell("-12.5%"), "-12.5%")
        self.assertEqual(csv_escape_cell(42), "42")

    def test_today_adaptive_buckets_and_weekly_thresholds(self) -> None:
        tz = -480
        # 1. Today at 00:15 (elapsed=15m -> step_min=2m)
        early_now = _utc_ts(2026, 11, 27, 0, 15, 0, tz)
        early_db = self.out_dir / "early.sqlite"
        build_dashboard_sqlite(
            early_db,
            {
                "generated_at": "2026-11-27T00:15:00+08:00",
                "root": "C:/mock",
                "models": ["M0"],
                "conversations": [{"id": "c0", "title": "Early", "workspace": "ws"}],
                "records": [
                    [_utc_ts(2026, 11, 27, 0, 5, 0, tz), 0, 0, 100, 200, 50, 1.0, KIND_REGULAR],
                    [_utc_ts(2026, 11, 27, 0, 14, 0, tz), 0, 0, 100, 200, 50, 1.0, KIND_REGULAR],
                ],
            },
        )
        ov_early = query_overview(
            early_db,
            parse_query_params(
                {
                    "preset": ["today"],
                    "start": [str(_utc_ts(2026, 11, 27, 0, 0, 0, tz))],
                    "end": [str(_utc_ts(2026, 11, 28, 0, 0, 0, tz))],
                    "tz_offset": [str(tz)],
                    "now_ts": [str(early_now)],
                }
            ),
        )
        self.assertEqual(ov_early["trend"]["mode"], "today")
        self.assertEqual(ov_early["trend"]["step_min"], 2)
        self.assertEqual(ov_early["trend"]["labels"][0], "00:00")
        self.assertEqual(ov_early["trend"]["labels"][-1], "00:14")

        # 2. 90-day span (>60 -> speed weekly, <=120 -> token daily) vs 150-day span (>120 -> both weekly)
        span_db = self.out_dir / "span.sqlite"
        build_dashboard_sqlite(
            span_db,
            {
                "generated_at": "2026-11-27T12:00:00+08:00",
                "root": "C:/mock",
                "models": ["M0"],
                "conversations": [{"id": "c0", "title": "Long", "workspace": "ws"}],
                "records": [
                    [_utc_ts(2026, 6, 1, 10, 0, 0, tz), 0, 0, 100, 200, 50, 1.0, KIND_REGULAR],
                    [_utc_ts(2026, 8, 25, 10, 0, 0, tz), 0, 0, 100, 200, 50, 1.0, KIND_REGULAR],
                    [_utc_ts(2026, 11, 20, 10, 0, 0, tz), 0, 0, 100, 200, 50, 1.0, KIND_REGULAR],
                ],
            },
        )
        ov_90 = query_overview(
            span_db,
            parse_query_params(
                {
                    "preset": ["custom"],
                    "start": [str(_utc_ts(2026, 8, 25, 0, 0, 0, tz))],
                    "end": [str(_utc_ts(2026, 11, 21, 0, 0, 0, tz))],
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
            with self.assertRaisesRegex(ValueError, "无效的 tz 参数"):
                parse_query_params({**offset, "tz": ["../UTC"]})
            with self.assertRaisesRegex(ValueError, "无效的 tz 参数"):
                parse_query_params({**offset, "tz": ["Asia/Shanghai;bad"]})
            with self.assertRaisesRegex(ValueError, "无效的 tz 参数"):
                parse_query_params({"tz": ["Asia/Shanghai"]})
            with self.assertRaisesRegex(ValueError, "tz_offset"):
                parse_query_params({"tz": ["Asia/Shanghai"], "tz_offset": ["9999"]})

    def test_rolling_24h_drops_empty_zero_minute_tail_slot_and_preserves_active_one(self) -> None:
        from collector.query_timelines import _build_rolling_24h_timeline

        # Exact hour boundary 2026-11-27 11:00:00+08:00 (e.g. 10:59:10 rounded up to 11:00:00)
        end_sec = _utc_ts(2026, 11, 27, 11, 0, 0, -480)
        hit_prev = (_utc_ts(2026, 11, 27, 10, 59, 10, -480), 0, 100, 0, 20, 120, None)
        tl_empty_tail = _build_rolling_24h_timeline([hit_prev], end_sec, -480)
        self.assertEqual(len(tl_empty_tail["slots"]), 24)
        self.assertEqual(tl_empty_tail["labels"][-1], "10:00")
        self.assertEqual(tl_empty_tail["slots"][-1][3], 120)

        # If a real hit exists at exact 11:00:00, keep the 11:00 slot (25 slots total)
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
        ts_oct14_10 = int(datetime(2026, 10, 14, 10, 0, 0, tzinfo=ny).timestamp())  # EDT (UTC-4)
        ts_oct15_00 = int(datetime(2026, 10, 15, 0, 0, 0, tzinfo=ny).timestamp())   # EDT 00:00
        ts_oct15_09 = int(datetime(2026, 10, 15, 9, 30, 0, tzinfo=ny).timestamp())  # EDT 09:30
        ts_oct16_00 = int(datetime(2026, 10, 16, 0, 0, 0, tzinfo=ny).timestamp())   # EDT next day
        # Records spanning Nov 1 DST fall-back (EDT -> EST)
        ts_oct31_22 = int(datetime(2026, 10, 31, 22, 0, 0, tzinfo=ny).timestamp())  # EDT 22:00
        ts_nov01_22 = int(datetime(2026, 11, 1, 22, 0, 0, tzinfo=ny).timestamp())   # EST 22:00
        nov_now = int(datetime(2026, 11, 15, 12, 0, 0, tzinfo=ny).timestamp())      # EST (UTC-5, tz_offset=300)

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

        # Query Oct 15 single day in EDT while clock is Nov 15 EST (tz_offset=300!)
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
        self.assertEqual(ov_oct15["trend"]["mode"], "pastDay")  # NOT degraded to 2-day daily!
        self.assertEqual(len(ov_oct15["trend"]["labels"]), 24)
        self.assertEqual(ov_oct15["kpi"]["requests"], 1)
        self.assertEqual(ov_oct15["kpi"]["active_hours"], 1)
        self.assertEqual(ov_oct15["active_hours"], 1)
        # Oct 15 2026 is Thursday (weekday=3), hour=9 in EDT (NOT shifted to 8!)
        self.assertEqual(ov_oct15["heatmap"]["matrix"][3][9], 2200)
        self.assertEqual(ov_oct15["heatmap"]["matrix"][3][8], 0)
        # PoP must be 1 single EDT day (2026-10-14), NOT 2 days!
        self.assertIsNotNone(ov_oct15["prev_kpi"])
        self.assertEqual(ov_oct15["prev_kpi"]["label"], "较前 1 日")
        self.assertEqual(ov_oct15["prev_kpi"]["period_desc"], "2026-10-14")
        self.assertEqual(ov_oct15["prev_kpi"]["total"], 1100)

        # All-range across Nov 1 DST transition: both Oct 31 22:00 EDT & Nov 1 22:00 EST land at hour 22!
        ov_all_ny = query_overview(
            dst_db,
            parse_query_params({"preset": ["all"], "tz": ["America/New_York"], "now_ts": [str(nov_now)]}),
        )
        # Oct 31 2026 is Saturday (5), Nov 1 2026 is Sunday (6)
        self.assertEqual(ov_all_ny["heatmap"]["matrix"][5][22], 3300)
        self.assertEqual(ov_all_ny["heatmap"]["matrix"][6][22], 4400)

    def test_cross_midnight_pop_24h_parity_heatmap_peak_and_subagent_detail_parity(self) -> None:
        tz = -480
        # 1. Cross-midnight stale `today` tab: start/end are yesterday (Nov 26), now_ts is Nov 27 00:05!
        # Must NOT truncate Nov 25 to 00:00-00:05 (must compare full day Nov 25: 较前 1 日).
        nov27_0005 = _utc_ts(2026, 11, 27, 0, 5, 0, tz)
        p_stale_today = parse_query_params(
            {
                "preset": ["today"],
                "start": [str(_utc_ts(2026, 11, 26, 0, 0, 0, tz))],
                "end": [str(_utc_ts(2026, 11, 27, 0, 0, 0, tz))],
                "tz_offset": [str(tz)],
                "now_ts": [str(nov27_0005)],
            }
        )
        ov_stale = query_overview(self.db_path, p_stale_today)
        self.assertIsNotNone(ov_stale["prev_kpi"])
        self.assertEqual(ov_stale["prev_kpi"]["label"], "较前 1 日")
        self.assertEqual(ov_stale["prev_kpi"]["period_desc"], "2026-11-25")
        # Both Nov 25 records (10:00 and 11:00, well after 00:05!) MUST be included!
        self.assertEqual(ov_stale["prev_kpi"]["requests"], 2)

        # 2. 24h omitted start/end: current and previous windows have exact equal 86400s width
        from collector.query_time import _resolve_prev_bounds, _resolve_time_bounds

        p_24h_auto = parse_query_params({"preset": ["24h"], "tz_offset": [str(tz)], "now_ts": [str(self.now_ts)]})
        b24 = _resolve_time_bounds(p_24h_auto)
        pb24 = _resolve_prev_bounds(p_24h_auto, b24, _utc_ts(2026, 11, 20, 10, 0, 0, tz))
        self.assertIsNotNone(pb24)
        assert b24.start_ts is not None and b24.end_ts is not None and pb24 is not None
        self.assertEqual(b24.end_ts - b24.start_ts, 86400)
        self.assertEqual(pb24.end_ts - pb24.start_ts, 86400)
        self.assertEqual(pb24.end_ts, b24.start_ts)

        # 3. Heatmap peak_hour aligns with peak_hour_total (separate from max_cell_hour)
        from collector.query_summaries import _build_heatmap_summary

        mat = [[0] * 24 for _ in range(7)]
        mat[0][10] = 5000  # Single cell peak: Mon 10:00 = 5000
        for wd in range(5):
            mat[wd][14] = 2000  # Weekly hour sum peak: 14:00 = 10000
        hm = _build_heatmap_summary(mat)
        self.assertEqual(hm["peak_hour"], 14)
        self.assertEqual(hm["peak_hour_total"], 10000)
        self.assertEqual(hm["max_cell_day"], 0)
        self.assertEqual(hm["max_cell_hour"], 10)
        self.assertEqual(hm["max_val"], 5000)

        # 4. Multi-day active_hours & preset=all filtered axis span parity
        p_filt = parse_query_params({"preset": ["all"], "models": ["3"], "tz_offset": [str(tz)], "now_ts": [str(self.now_ts)]})
        ov_filt = query_overview(self.db_path, p_filt)
        self.assertEqual(ov_filt["kpi"]["active_hours"], 1)
        self.assertEqual(ov_filt["active_hours"], 1)
        # Only 1 record on Nov 27 -> axis must fit matched span (not stretched to Nov 20..27)
        self.assertEqual(ov_filt["trend"]["mode"], "today")

        # 5. Subagent detail parity fields (peak_ctx, all_peak_ctx, compaction_tokens, sub_max_ctx_pct, ws_path fallback)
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

        # Subagent drill-down inherits root workspace_path when its own is empty
        det_sub = query_conversation_detail(
            self.db_path, "conv-sub-1", parse_query_params({"preset": ["all"], "tz_offset": [str(tz)], "rollup": ["0"]})
        )
        self.assertIsNotNone(det_sub)
        assert det_sub is not None
        self.assertEqual(det_sub["conv"]["workspace_path"], "d:/demo-workspace")

        # 6. query_meta reads DB meta.last_sync_ms & v2 workspaces table
        meta_db = self.out_dir / "meta_sync.sqlite"
        p_with_sync = dict(self.payload)
        p_with_sync["summary"] = {"collect_elapsed_ms": 182}
        build_dashboard_sqlite(meta_db, p_with_sync)
        m = query_meta(meta_db)
        self.assertEqual(m["last_sync_ms"], 182)
        self.assertGreaterEqual(len(m["workspaces"]), 4)

    def test_tools_aggregation_overview_filters_and_conversation_rollup(self) -> None:
        tz = -480
        payload = dict(self.payload)
        payload["tools"] = ["run_command", "read_file", "edit_file"]
        t0 = _utc_ts(2026, 11, 27, 10, 0, 0, tz)
        t1 = _utc_ts(2026, 11, 27, 10, 5, 0, tz)
        t2 = _utc_ts(2026, 11, 27, 11, 0, 0, tz)
        # [ts, convIdx, modelIdx, toolIdx, dur_s, status, inp, cache_read, out]
        # conv 0 = conv-root-1 (ws=demo-workspace), conv 1 = conv-sub-1 (child of 0), conv 2 = conv-root-2 (ws=otherProj)
        payload["tool_calls"] = [
            [t0, 0, 0, 0, 2.5, 0, 1000, 2000, 300],
            [t0 + 1, 0, 0, 1, 0.2, 0, 500, 1000, 100],
            [t1, 1, 1, 0, 4.0, 1, 800, 1200, 200],
            [t2, 2, 0, 2, 1.5, 2, 400, 600, 100],
        ]
        tool_db = self.out_dir / "tools_test.sqlite"
        build_dashboard_sqlite(tool_db, payload)

        # 1. /api/meta reports tools & total_tool_calls
        m = query_meta(tool_db)
        self.assertEqual(m["total_tool_calls"], 4)
        self.assertEqual(len(m["tools"]), 3)

        # 2. /api/overview unfiltered returns all 4 tool calls with exact success_rate, duration & tokens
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

        # 3. /api/overview filtered by workspace & model restricts tools accurately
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

        # 4. Per-conversation detail: rollup=1 merges main + subagent; rollup=0 isolates subagent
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
        self.assertEqual(det_sub["tools"]["items"][0]["name"], "run_command")
        self.assertEqual(det_sub["tools"]["error_calls"], 1)


class SqliteHttpApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.out_dir = Path(self.tmp_dir.name) / "data"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.payload, self.now_ts = _build_rich_payload()
        # Add extra conversations so /api/overview & /api/conversations exceed GZIP_MIN_BYTES (1024B)
        for i in range(12):
            idx = len(self.payload["conversations"])
            self.payload["conversations"].append(
                {
                    "id": f"extra-conv-{i:02d}",
                    "title": f"扩展验证会话条目编号 {i:02d} —— 用于测试 gzip 压缩与分页",
                    "workspace": "demo-workspace",
                    "workspace_path": "d:/demo-workspace",
                    "parent": "",
                    "agent": "",
                    "user_msgs": 2,
                    "first_ts": self.now_ts - 3600,
                    "last_ts": self.now_ts - 60 * i,
                    "ctx_limit": 256_000,
                    "compactions": 0,
                }
            )
            self.payload["records"].append(
                [self.now_ts - 60 * i, idx, 0, 1200 + i, 2400, 300, 2.5, KIND_REGULAR]
            )
        self.db_path = self.out_dir / DB_FILENAME
        self.data_version = build_dashboard_sqlite(self.db_path, self.payload)

        self.httpd = server.DashboardHTTPServer(
            ("127.0.0.1", 0),
            server.DashboardHandler,
            root_dir=None,
            out_dir=self.out_dir,
        )
        self.port = int(self.httpd.server_address[1])
        self.thread = threading.Thread(
            target=self.httpd.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)
        self.tmp_dir.cleanup()

    def _req(
        self,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, headers=dict(headers or {}))
            resp = conn.getresponse()
            raw = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, raw
        finally:
            conn.close()

    def test_all_sqlite_routes_gzip_etag_304_and_invalidation(self) -> None:
        # 1. GET /api/meta
        st, hdrs, raw = self._req("GET", "/api/meta", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("cache-control"), "no-cache")
        self.assertEqual(hdrs.get("vary"), "Accept-Encoding")
        etag_meta = hdrs.get("etag")
        self.assertTrue(etag_meta)
        body = gzip.decompress(raw) if hdrs.get("content-encoding") == "gzip" else raw
        meta = json.loads(body.decode("utf-8"))
        self.assertTrue(meta["ok"])
        self.assertEqual(meta["data_version"], self.data_version)

        # Matching ETag -> 304
        st304, _, b304 = self._req("GET", "/api/meta", headers={"If-None-Match": etag_meta or ""})
        self.assertEqual(st304, 304)
        self.assertEqual(b304, b"")

        # 2. GET /api/overview with gzip & 304
        ov_url = f"/api/overview?preset=all&tz_offset=-480&now_ts={self.now_ts}"
        st_ov, hdrs_ov, raw_ov = self._req("GET", ov_url, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st_ov, 200)
        self.assertEqual(hdrs_ov.get("content-encoding"), "gzip")
        ov = json.loads(gzip.decompress(raw_ov).decode("utf-8"))
        self.assertTrue(ov["ok"])
        self.assertEqual(ov["kpi"]["requests"], len(self.payload["records"]))

        st_ov_304, _, _ = self._req("GET", ov_url, headers={"If-None-Match": hdrs_ov.get("etag") or ""})
        self.assertEqual(st_ov_304, 304)

        # 3. GET /api/conversations paginated + gzip
        cv_url = "/api/conversations?preset=all&tz_offset=-480&page=1&page_size=5&sort=total&dir=desc"
        st_cv, hdrs_cv, raw_cv = self._req("GET", cv_url, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st_cv, 200)
        body_cv = gzip.decompress(raw_cv) if hdrs_cv.get("content-encoding") == "gzip" else raw_cv
        cv_data = json.loads(body_cv.decode("utf-8"))
        self.assertEqual(len(cv_data["items"]), 5)
        self.assertGreater(cv_data["total"], 10)

        # 4. GET /api/conversations/<id> (200 + 304)
        det_url = "/api/conversations/conv-root-1?preset=all&tz_offset=-480&rollup=1"
        st_d, hdrs_d, raw_d = self._req("GET", det_url, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st_d, 200)
        body_d = gzip.decompress(raw_d) if hdrs_d.get("content-encoding") == "gzip" else raw_d
        det = json.loads(body_d.decode("utf-8"))
        self.assertTrue(det["ok"])
        self.assertEqual(det["conv"]["id"], "conv-root-1")
        st_d304, _, _ = self._req("GET", det_url, headers={"If-None-Match": hdrs_d.get("etag") or ""})
        self.assertEqual(st_d304, 304)

        # 5. GET /api/export/conversations.csv
        st_csv, hdrs_csv, raw_csv = self._req(
            "GET",
            "/api/export/conversations.csv?preset=all&tz_offset=-480",
            headers={"Accept-Encoding": "gzip"},
        )
        self.assertEqual(st_csv, 200)
        self.assertIn("text/csv", hdrs_csv.get("content-type", ""))
        self.assertIn("attachment;", hdrs_csv.get("content-disposition", ""))
        csv_bytes = gzip.decompress(raw_csv) if hdrs_csv.get("content-encoding") == "gzip" else raw_csv
        self.assertTrue(csv_bytes.startswith(b"\xef\xbb\xbf"))
        self.assertIn("'=CMD|", csv_bytes.decode("utf-8-sig"))

        # 5. Default page_size is 10 and heatmap_scope=all decouples from preset=today while respecting models
        st_hm, _, raw_hm = self._req(
            "GET",
            f"/api/overview?preset=today&heatmap_scope=all&tz_offset=-480&now_ts={self.now_ts}",
        )
        self.assertEqual(st_hm, 200)
        ov_hm = json.loads(raw_hm.decode("utf-8"))
        self.assertEqual(ov_hm["heatmap"]["scope"], "all")
        self.assertGreater(ov_hm["heatmap"]["total"], ov_hm["kpi"]["total"])
        self.assertGreater(ov_hm["heatmap"]["req_total"], ov_hm["kpi"]["requests"])
        self.assertGreater(ov_hm["heatmap"]["active_days"], 1)
        self.assertFalse(ov_hm["heatmap"]["is_single_day"])

        st_hm_follow, _, raw_hm_follow = self._req(
            "GET",
            f"/api/overview?preset=today&heatmap_scope=follow&tz_offset=-480&now_ts={self.now_ts}",
        )
        self.assertEqual(st_hm_follow, 200)
        ov_hm_f = json.loads(raw_hm_follow.decode("utf-8"))
        self.assertEqual(ov_hm_f["heatmap"]["scope"], "follow")
        self.assertEqual(ov_hm_f["heatmap"]["total"], ov_hm_f["kpi"]["total"])
        self.assertTrue(ov_hm_f["heatmap"]["is_single_day"])

        st_def_ps, _, raw_def_ps = self._req("GET", "/api/conversations?preset=all&tz_offset=-480")
        self.assertEqual(st_def_ps, 200)
        self.assertEqual(json.loads(raw_def_ps.decode("utf-8"))["page_size"], 10)

        # 6. Rebuild dashboard.sqlite with updated data -> ETag invalidates and returns 200!
        self.payload["generated_at"] = "2026-11-27T16:00:00+08:00"
        time.sleep(0.02)
        new_ver = build_dashboard_sqlite(self.db_path, self.payload)
        self.assertNotEqual(new_ver, self.data_version)
        st_new, hdrs_new, raw_new = self._req("GET", "/api/meta", headers={"If-None-Match": etag_meta or ""})
        self.assertEqual(st_new, 200)
        self.assertNotEqual(hdrs_new.get("etag"), etag_meta)
        self.assertEqual(json.loads(raw_new.decode("utf-8"))["data_version"], new_ver)

    def test_error_codes_and_security_boundaries(self) -> None:
        # 400 on invalid query params & extreme bounds (never 500 or OSError disconnect!)
        many_models = ",".join(str(i) for i in range(300))
        many_ws = "&".join(f"workspace=w{i}" for i in range(300))
        for bad_url in (
            "/api/overview?preset=bogus",
            "/api/overview?heatmap_scope=bogus",
            "/api/overview?start=notanint",
            "/api/overview?start=2000&end=1000",
            "/api/overview?start=2000&end=2000",
            "/api/overview?now_ts=999999999999999",
            "/api/overview?start=999999999999999",
            "/api/overview?end=999999999999999",
            "/api/overview?tz=Mars/Olympus",
            "/api/overview?tz=../etc/passwd",
            "/api/overview?tz_offset=9999",
            "/api/overview?models=0,abc",
            "/api/overview?models=999999999999",
            f"/api/overview?models={many_models}",
            f"/api/overview?{many_ws}",
            "/api/conversations?page=0",
            "/api/conversations?page=100001",
            "/api/conversations?page_size=0",
            "/api/conversations?page_size=101",
            "/api/conversations?sort=invalid_col",
            "/api/conversations?dir=sideways",
            "/api/conversations/conv-root-1?rollup=maybe",
            "/api/conversations/..%2Fsecret",
        ):
            st, _, raw = self._req("GET", bad_url)
            self.assertEqual(st, 400, msg=f"{bad_url} must return 400, got {st}")
            self.assertFalse(json.loads(raw.decode("utf-8"))["ok"])

        # 404 on unknown conversation ID
        st_404, _, _ = self._req("GET", "/api/conversations/nonexistent-id-xyz")
        self.assertEqual(st_404, 404)

        # 403 on cross-site / same-site & evil Host across ALL 5 SQLite routes
        endpoints = (
            "/api/meta",
            "/api/overview?preset=all",
            "/api/conversations?preset=all",
            "/api/conversations/conv-root-1?preset=all",
            "/api/export/conversations.csv?preset=all",
        )
        for ep in endpoints:
            for site in ("cross-site", "same-site"):
                st_cs, _, _ = self._req("GET", ep, headers={"Sec-Fetch-Site": site})
                self.assertEqual(st_cs, 403, msg=f"{ep} must block Sec-Fetch-Site: {site}")
            st_host, _, _ = self._req("GET", ep, headers={"Host": "evil.example.com"})
            self.assertEqual(st_host, 403, msg=f"{ep} must block evil Host")

        # 404 cleanly when dashboard.sqlite is missing
        self.db_path.unlink()
        for ep in ("/api/meta", "/api/overview?preset=all", "/api/conversations?preset=all"):
            st_miss, _, _ = self._req("GET", ep)
            self.assertEqual(st_miss, 404, msg=f"{ep} must return 404 when sqlite missing")

    def test_run_collect_builds_sqlite_and_unchanged_fast_path_skips_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            (root / "conversations").mkdir(parents=True)
            # Minimal valid transcript fallback conversation so collect builds real payload
            tr_dir = root / "brain" / "conv-live-1" / ".system_generated" / "logs"
            tr_dir.mkdir(parents=True)
            (tr_dir / "transcript.jsonl").write_text(
                json.dumps(
                    {
                        "type": "PLANNER_RESPONSE",
                        "step_index": 1,
                        "created_at": "2026-11-27T10:00:00Z",
                        "model": "gemini-3.8-flash",
                        "usage": {"input_tokens": 1200, "cache_read_input_tokens": 800, "output_tokens": 150},
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                s1 = collect.run_collect(root=root, out=out, verbose=False, use_cache=False)
                self.assertFalse(s1["unchanged"])
                db_p = out / DB_FILENAME
                self.assertTrue(db_p.is_file())
                self.assertTrue(s1.get("data_version"))
                db_mtime_1 = db_p.stat().st_mtime_ns
                json_mtime_1 = (out / "data.json").stat().st_mtime_ns
                js_mtime_1 = (out / "data.js").stat().st_mtime_ns

                # Second run -> unchanged=True & ZERO disk writes on all 3 outputs!
                s2 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertTrue(s2["unchanged"])
                self.assertEqual(db_p.stat().st_mtime_ns, db_mtime_1)
                self.assertEqual((out / "data.json").stat().st_mtime_ns, json_mtime_1)
                self.assertEqual((out / "data.js").stat().st_mtime_ns, js_mtime_1)

                # Deleting dashboard.sqlite invalidates fast-path and rebuilds it cleanly!
                db_p.unlink()
                s3 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertFalse(s3["unchanged"])
                self.assertTrue(db_p.is_file())
                self.assertTrue(is_dashboard_sqlite_fresh(db_p, s3["data_version"]))

    def test_api_lru_cache_hit_eviction_invalidation_and_submodule_order(self) -> None:
        from server_core import support as sup

        # 1. Verify hot-reload dependency order includes all split query modules
        order = list(server.COLLECTOR_SUBMODULE_ORDER)
        for name in ("db", "pipeline", "query_common", "query_timelines", "query_overview", "query_conversations", "query"):
            self.assertIn(name, order)
        self.assertLess(order.index("db"), order.index("pipeline"))
        self.assertLess(order.index("pipeline"), order.index("query_common"))
        self.assertLess(order.index("query_common"), order.index("query_timelines"))
        self.assertLess(order.index("query_timelines"), order.index("query_overview"))
        self.assertLess(order.index("query_common"), order.index("query_conversations"))
        self.assertLess(order.index("query_overview"), order.index("query"))
        self.assertLess(order.index("query_conversations"), order.index("query"))

        # 2. Bounded LRU eviction (max_entries=3)
        lru = sup.ApiResponseCache(max_entries=3)
        dummy_resp = sup.CachedApiResponse('"e"', "application/json", (), b"{}", None)
        p = self.db_path.resolve()
        lru.put((p, "v1", "/api/a", ""), dummy_resp)
        lru.put((p, "v1", "/api/b", ""), dummy_resp)
        lru.put((p, "v1", "/api/c", ""), dummy_resp)
        # Touch /api/a so /api/b becomes least recently used
        self.assertIsNotNone(lru.get((p, "v1", "/api/a", "")))
        lru.put((p, "v1", "/api/d", ""), dummy_resp)
        self.assertEqual(lru.stats()["size"], 3)
        self.assertIsNone(lru.get((p, "v1", "/api/b", "")))
        self.assertIsNotNone(lru.get((p, "v1", "/api/a", "")))

        # 3. Live HTTP repeat query hits server.API_RESPONSE_CACHE without re-querying SQLite
        server.API_RESPONSE_CACHE.clear()
        url = f"/api/overview?preset=all&tz_offset=-480&now_ts={self.now_ts}"
        st1, _, b1 = self._req("GET", url, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st1, 200)
        stats_after_1 = server.API_RESPONSE_CACHE.stats()
        self.assertEqual(stats_after_1["misses"], 1)
        self.assertEqual(stats_after_1["hits"], 0)

        with mock.patch.object(server._COLLECT_MODULE, "query_overview", side_effect=AssertionError("should hit LRU")):
            st2, _, b2 = self._req("GET", url, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st2, 200)
        self.assertEqual(b1, b2)
        self.assertEqual(server.API_RESPONSE_CACHE.stats()["hits"], 1)

        # 4. Updating dashboard.sqlite invalidates old data_version entries automatically
        self.payload["generated_at"] = "2026-11-27T17:00:00+08:00"
        time.sleep(0.02)
        new_ver = build_dashboard_sqlite(self.db_path, self.payload)
        st3, _, b3 = self._req("GET", url, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st3, 200)
        self.assertEqual(json.loads(gzip.decompress(b3).decode("utf-8"))["data_version"], new_ver)

    def test_canonical_cache_keys_now_ts_quantization_csv_skip_and_sync_toctou(self) -> None:
        server.API_RESPONSE_CACHE.clear()

        # 1. Time-invariant routes strip now_ts -> identical ETag, 304, and LRU hit!
        st1, h1, _ = self._req("GET", f"/api/overview?preset=all&tz_offset=-480&now_ts={self.now_ts}")
        self.assertEqual(st1, 200)
        with mock.patch.object(server._COLLECT_MODULE, "query_overview", side_effect=AssertionError("must hit LRU")):
            st2, h2, _ = self._req("GET", f"/api/overview?preset=all&tz_offset=-480&now_ts={self.now_ts + 777}")
        self.assertEqual(st2, 200)
        self.assertEqual(h1.get("etag"), h2.get("etag"))
        st304, _, _ = self._req(
            "GET",
            f"/api/overview?preset=all&tz_offset=-480&now_ts={self.now_ts + 999}",
            headers={"If-None-Match": h1.get("etag") or ""},
        )
        self.assertEqual(st304, 304)

        # /api/conversations also strips now_ts
        st_c1, hc1, _ = self._req("GET", f"/api/conversations?preset=all&now_ts={self.now_ts}")
        self.assertEqual(st_c1, 200)
        with mock.patch.object(server._COLLECT_MODULE, "query_conversations", side_effect=AssertionError("must hit LRU")):
            st_c2, hc2, _ = self._req("GET", f"/api/conversations?preset=all&now_ts={self.now_ts + 555}")
        self.assertEqual(st_c2, 200)
        self.assertEqual(hc1.get("etag"), hc2.get("etag"))

        # 2. Time-dependent `today` quantizes now_ts to 60s buckets
        day_s = _utc_ts(2026, 11, 27, 0, 0, 0, -480)
        day_e = _utc_ts(2026, 11, 28, 0, 0, 0, -480)
        t_bucket = (self.now_ts // 60) * 60
        st_t1, ht1, _ = self._req(
            "GET", f"/api/overview?preset=today&start={day_s}&end={day_e}&tz_offset=-480&now_ts={t_bucket + 5}"
        )
        self.assertEqual(st_t1, 200)
        with mock.patch.object(server._COLLECT_MODULE, "query_overview", side_effect=AssertionError("must hit 60s bucket")):
            st_t2, ht2, _ = self._req(
                "GET", f"/api/overview?preset=today&start={day_s}&end={day_e}&tz_offset=-480&now_ts={t_bucket + 55}"
            )
        self.assertEqual(st_t2, 200)
        self.assertEqual(ht1.get("etag"), ht2.get("etag"))
        # Next 60s bucket produces a distinct ETag
        st_t3, ht3, _ = self._req(
            "GET", f"/api/overview?preset=today&start={day_s}&end={day_e}&tz_offset=-480&now_ts={t_bucket + 65}"
        )
        self.assertEqual(st_t3, 200)
        self.assertNotEqual(ht1.get("etag"), ht3.get("etag"))

        # 3. Duplicate query params (?preset=today&preset=7d vs ?preset=7d&preset=today) NEVER collide!
        _, hd1, _ = self._req("GET", f"/api/overview?preset=today&preset=7d&tz_offset=-480&now_ts={t_bucket}")
        _, hd2, _ = self._req("GET", f"/api/overview?preset=7d&preset=today&tz_offset=-480&now_ts={t_bucket}")
        self.assertNotEqual(hd1.get("etag"), hd2.get("etag"))

        # 4. CSV export skips API_RESPONSE_CACHE (does not bloat or evict entries)
        size_before = server.API_RESPONSE_CACHE.stats()["size"]
        st_csv, _, _ = self._req("GET", "/api/export/conversations.csv?preset=all&tz_offset=-480")
        self.assertEqual(st_csv, 200)
        self.assertEqual(server.API_RESPONSE_CACHE.stats()["size"], size_before)

        # 5. Sync TOCTOU guard: V2 response computed after V1 version check is NEVER cached under V1 key
        server.API_RESPONSE_CACHE.clear()
        orig_overview = server._COLLECT_MODULE.query_overview

        def toctou_overview(db_path, params):
            res = orig_overview(db_path, params)
            res = dict(res)
            res["data_version"] = "v2-raced-version"
            return res

        with mock.patch.object(server._COLLECT_MODULE, "query_overview", side_effect=toctou_overview):
            st_race, _, raw_race = self._req("GET", "/api/overview?preset=all&tz_offset=-480")
        self.assertEqual(st_race, 200)
        self.assertEqual(json.loads(raw_race.decode("utf-8"))["data_version"], "v2-raced-version")
        # Must NOT have stored the mismatched V2 payload under V1 cache key!
        self.assertEqual(server.API_RESPONSE_CACHE.stats()["size"], 0)

    def test_scoped_heatmap_explicit_bounds_exclude_workspace_and_single_day_all_cache(self) -> None:
        server.API_RESPONSE_CACHE.clear()

        # 1. preset=7d with explicit OLD [start, end) + heatmap_scope=7d must NOT reuse stale main heat
        old_s = _utc_ts(2026, 11, 10, 0, 0, 0, -480)
        old_e = _utc_ts(2026, 11, 11, 0, 0, 0, -480)
        st_hm, _, raw_hm = self._req(
            "GET",
            f"/api/overview?preset=7d&start={old_s}&end={old_e}&heatmap_scope=7d&tz_offset=-480&now_ts={self.now_ts}",
        )
        self.assertEqual(st_hm, 200)
        body_hm = json.loads(raw_hm.decode("utf-8"))
        # Main query [Nov 10, Nov 11) has 0 tokens, but live 7d scoped heatmap includes Nov 21..27 records
        self.assertEqual(body_hm["kpi"]["total"], 0)
        self.assertGreater(body_hm["heatmap"]["total"], 0)

        # 2. exclude_workspace produces exact complement of workspace filter with distinct ETag
        st_m, _, raw_m = self._req("GET", "/api/meta")
        self.assertEqual(st_m, 200)
        ws_names = [w["name"] for w in json.loads(raw_m.decode("utf-8"))["workspaces"]]
        self.assertGreaterEqual(len(ws_names), 2)
        keep_ws = ws_names[0]
        excl_qs = "&".join(f"exclude_workspace={urllib.parse.quote(w)}" for w in ws_names[1:])
        st_inc, h_inc, raw_inc = self._req(
            "GET",
            f"/api/overview?preset=all&workspace={urllib.parse.quote(keep_ws)}&tz_offset=-480&now_ts={self.now_ts}",
        )
        st_exc, h_exc, raw_exc = self._req(
            "GET",
            f"/api/overview?preset=all&{excl_qs}&tz_offset=-480&now_ts={self.now_ts}",
        )
        self.assertEqual(st_inc, 200)
        self.assertEqual(st_exc, 200)
        inc_total = json.loads(raw_inc.decode("utf-8"))["kpi"]["total"]
        exc_total = json.loads(raw_exc.decode("utf-8"))["kpi"]["total"]
        self.assertGreater(inc_total, 0)
        self.assertEqual(inc_total, exc_total)
        self.assertNotEqual(h_inc.get("etag"), h_exc.get("etag"))

        # 3. Single-day dataset on preset=all hitting today must NOT cache stale ETag across 60s buckets
        with tempfile.TemporaryDirectory() as tmp:
            single_db = Path(tmp) / "dashboard.sqlite"
            today_ts = _utc_ts(2026, 11, 27, 9, 15, 0, -480)
            single_payload = {
                "generated_at": "2026-11-27T10:00:00+08:00",
                "root": tmp,
                "models": ["Gemini 4 Neon (High)"],
                "tools": [],
                "conversations": [{"id": "c-today", "title": "Today Only", "workspace": "ws-a"}],
                "records": [[today_ts, 0, 0, 1000, 200, 300, 2.0, 0]],
                "tool_calls": [],
            }
            build_dashboard_sqlite(single_db, single_payload)
            orig_out = self.httpd.out_dir
            self.httpd.out_dir = Path(tmp)
            server.API_RESPONSE_CACHE.clear()
            try:
                t0 = _utc_ts(2026, 11, 27, 9, 30, 0, -480)
                st1, h1, b1 = self._req("GET", f"/api/overview?preset=all&tz_offset=-480&now_ts={t0}")
                st2, h2, b2 = self._req("GET", f"/api/overview?preset=all&tz_offset=-480&now_ts={t0 + 3600}")
                self.assertEqual(st1, 200)
                self.assertEqual(st2, 200)
                self.assertEqual(json.loads(b1.decode("utf-8"))["trend"]["mode"], "today")
                self.assertEqual(json.loads(b2.decode("utf-8"))["trend"]["mode"], "today")
                self.assertNotEqual(h1.get("etag"), h2.get("etag"))
                # Stale ETag from t0 must NOT 304 at t0 + 3600
                st3, _, _ = self._req(
                    "GET",
                    f"/api/overview?preset=all&tz_offset=-480&now_ts={t0 + 3600}",
                    headers={"If-None-Match": h1.get("etag") or ""},
                )
                self.assertEqual(st3, 200)
            finally:
                self.httpd.out_dir = orig_out
                server.API_RESPONSE_CACHE.clear()


if __name__ == "__main__":
    unittest.main()
