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

    def test_lazy_drawer_rollup_and_drilldown(self) -> None:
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

    def test_model_rank_covering_index_tie_breaking_and_search_sort(self) -> None:
        from collector.queries.conversations import _build_conversations_cte, _build_model_rank_ctes
        from collector.queries.pop_bounds import _resolve_time_bounds

        rank_sql, join_sql = _build_model_rank_ctes("1 = 1")
        self.assertNotIn("ROW_NUMBER", rank_sql.upper())
        self.assertIn("MAX(printf('%020d:%012d:%012d'", rank_sql)
        self.assertIn("JOIN model_rank mr ON mr.root_idx = a.root_idx", join_sql)
        self.assertNotIn("LEFT JOIN model_rank", join_sql)

        tz = -480
        t0 = utc_ts(2026, 11, 27, 10, 0, 0, tz)
        tie_db = self.out_dir / "model_rank_ties.sqlite"
        build_dashboard_sqlite(
            tie_db,
            {
                "generated_at": "2026-11-27T12:00:00+08:00",
                "root": "C:/mock",
                "models": ["Model-A", "Model-B", "Model-C"],
                "conversations": [
                    {"id": "c-tot", "title": "Total Wins", "workspace": "ws"},
                    {"id": "c-req", "title": "Reqs Tiebreak", "workspace": "ws"},
                    {"id": "c-idx", "title": "Idx Tiebreak", "workspace": "ws"},
                ],
                "records": [
                    # c-tot: Model-C has higher total (500 > 400) despite fewer requests & higher idx
                    [t0, 0, 0, 100, 50, 50, 1.0, KIND_REGULAR],
                    [t0 + 1, 0, 0, 100, 50, 50, 1.0, KIND_REGULAR],
                    [t0 + 2, 0, 2, 400, 50, 50, 1.0, KIND_REGULAR],
                    # c-req: Model-B ties total (300 == 300) with Model-A but wins on requests (2 > 1)
                    [t0 + 10, 1, 0, 200, 50, 50, 1.0, KIND_REGULAR],
                    [t0 + 11, 1, 1, 100, 25, 25, 1.0, KIND_REGULAR],
                    [t0 + 12, 1, 1, 100, 25, 25, 1.0, KIND_REGULAR],
                    # c-idx: Model-A and Model-B tie on both total (200) and requests (1); lower idx (0) wins
                    [t0 + 20, 2, 1, 100, 50, 50, 1.0, KIND_REGULAR],
                    [t0 + 21, 2, 0, 100, 50, 50, 1.0, KIND_REGULAR],
                ],
            },
        )

        # Verify EXPLAIN QUERY PLAN uses automatic covering index on mr without LEFT-JOIN.
        p_sort = parse_query_params({"preset": ["all"], "sort": ["main_model"], "dir": ["asc"], "tz_offset": [str(tz)]})
        cte_sql, bind, order_by, _, _, _ = _build_conversations_cte(
            p_sort, _resolve_time_bounds(p_sort), include_model_rank=True, has_lower_cols=True
        )
        conn = sqlite3.connect(str(tie_db))
        try:
            plan_lines = [
                str(r[3])
                for r in conn.execute(f"EXPLAIN QUERY PLAN {cte_sql} SELECT * FROM joined ORDER BY {order_by}", bind)
            ]
        finally:
            conn.close()
        mr_lines = [line for line in plan_lines if "SEARCH mr " in line]
        self.assertTrue(mr_lines, msg=plan_lines)
        self.assertTrue(any("AUTOMATIC COVERING INDEX (root_idx=?)" in line for line in mr_lines), msg=mr_lines)
        self.assertFalse(any("LEFT-JOIN" in line for line in mr_lines), msg=mr_lines)

        res_sort = query_conversations(tie_db, p_sort)
        winners = {it["id"]: (it["main_model_idx"], it["main_model"]) for it in res_sort["items"]}
        self.assertEqual(winners["c-tot"], (2, "Model-C"))
        self.assertEqual(winners["c-req"], (1, "Model-B"))
        self.assertEqual(winners["c-idx"], (0, "Model-A"))
        self.assertEqual([it["id"] for it in res_sort["items"]], ["c-idx", "c-req", "c-tot"])

        res_search = query_conversations(
            tie_db, parse_query_params({"preset": ["all"], "search": ["model-b"], "tz_offset": [str(tz)]})
        )
        self.assertEqual([it["id"] for it in res_search["items"]], ["c-req"])

        # Corrupt/out-of-range model_idx (-1 and > 99_999_999) must decode accurately without wrapping.
        from collector.queries.conversations import _fetch_main_models_for_roots

        conn = sqlite3.connect(str(tie_db))
        try:
            conn.execute("UPDATE records SET model_idx = -1 WHERE root_idx = 0")
            conn.execute("UPDATE records SET model_idx = 100000000 WHERE root_idx = 1")
            conn.commit()
            expected_models = _fetch_main_models_for_roots(conn, [0, 1, 2], "1 = 1", [])
        finally:
            conn.close()
        res_oob = query_conversations(tie_db, p_sort)
        actual_models = {it["conv_idx"]: (it["main_model_idx"], it["main_model"]) for it in res_oob["items"]}
        self.assertEqual(actual_models[0], (-1, "unknown"))
        self.assertEqual(actual_models[1], (100_000_000, "unknown"))
        self.assertEqual(actual_models, expected_models)

    def test_detail_cyclic_parent_idx_terminates_and_schema_v4_skips_pragma(self) -> None:
        from unittest import mock

        from collector.core import sqlite_io
        from collector.queries.detail import _fetch_descendant_rows, _has_max_ctx_pct_col

        # 1. Schema v4 detail query skips PRAGMA table_info completely.
        traced_sql: list[str] = []
        real_ro = sqlite_io.connect_dashboard_ro_with_retry

        def tracing_ro(p: Path, **kw: object) -> sqlite3.Connection:
            c = real_ro(p, **kw)
            c.set_trace_callback(traced_sql.append)
            return c

        p_all = parse_query_params({"preset": ["all"], "tz_offset": ["-480"], "rollup": ["1"]})
        with mock.patch("collector.queries.db_snapshot.connect_dashboard_ro_with_retry", side_effect=tracing_ro):
            det = query_conversation_detail(self.db_path, "conv-root-1", p_all)
        self.assertIsNotNone(det)
        self.assertFalse(any("PRAGMA table_info" in s for s in traced_sql), msg=traced_sql)

        # 2. Backward-compatible fallback when meta is omitted or schema_version < 4.
        mem = sqlite3.connect(":memory:")
        try:
            mem.execute("CREATE TABLE conversations (idx INTEGER PRIMARY KEY, id TEXT)")
            self.assertFalse(_has_max_ctx_pct_col(mem))
            self.assertFalse(_has_max_ctx_pct_col(mem, {"schema_version": "3"}))
            self.assertTrue(_has_max_ctx_pct_col(mem, {"schema_version": "4"}))
        finally:
            mem.close()

        # 3. Cyclic parent_idx (2-node cycle and self-loop) terminates cleanly via UNION.
        cyc_db = self.out_dir / "cycle_detail.sqlite"
        build_dashboard_sqlite(cyc_db, self.payload)
        conn = sqlite3.connect(str(cyc_db))
        try:
            # Force a 2-node cycle on non-root subagent rows (idx 4 <-> idx 5) and a self-loop on idx 1.
            conn.execute("UPDATE conversations SET root_idx = 0, parent_idx = 5, descendant_count = 2 WHERE idx = 4")
            conn.execute("UPDATE conversations SET root_idx = 0, parent_idx = 4, descendant_count = 2 WHERE idx = 5")
            conn.execute("UPDATE conversations SET root_idx = 0, parent_idx = 1, descendant_count = 1 WHERE idx = 1")
            conn.commit()
            rows_cycle = _fetch_descendant_rows(conn, 4, is_root=False, pct_sel=", max_ctx_pct")
            self.assertEqual([r[0] for r in rows_cycle], [5])
            rows_self = _fetch_descendant_rows(conn, 1, is_root=False, pct_sel=", max_ctx_pct")
            self.assertEqual(rows_self, [])
        finally:
            conn.close()

    def test_queries_layer_has_no_storage_imports_and_schema_reexports(self) -> None:
        import ast

        from collector.core import constants as core_constants
        from collector.core import sqlite_io as core_sqlite_io
        from collector.storage import sqlite_schema

        queries_dir = Path(__file__).resolve().parents[2] / "collector" / "queries"
        offenders: list[str] = []
        for py_file in sorted(queries_dir.glob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("collector.storage"):
                    offenders.append(f"{py_file.name}: from {node.module}")
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith("collector.storage"):
                            offenders.append(f"{py_file.name}: import {alias.name}")
        self.assertEqual(offenders, [], msg=f"Cross-layer queries->storage imports found: {offenders}")

        # Verify constants & rollback helper live in collector.core and remain re-exported in sqlite_schema.
        self.assertEqual(sqlite_schema.PACKED_MAX_MODEL_IDX, core_constants.PACKED_MAX_MODEL_IDX)
        self.assertEqual(sqlite_schema.PACKED_MAX_ROOT_IDX, core_constants.PACKED_MAX_ROOT_IDX)
        self.assertIs(sqlite_schema.rollback_sqlite_quietly, core_sqlite_io.rollback_sqlite_quietly)

    def test_conversations_and_detail_ttft_rollup_sort_filters_plan_and_v3_fallback(self) -> None:
        from collector.queries.conversations import _VALID_TTFT_COND_R, _build_conversations_cte
        from collector.queries.pop_bounds import _resolve_time_bounds

        tz = -480
        t0 = utc_ts(2026, 11, 27, 10, 0, 0, tz)
        ttft_db = self.out_dir / "ttft_detail.sqlite"
        build_dashboard_sqlite(
            ttft_db,
            {
                "generated_at": "2026-11-27T12:00:00+08:00",
                "root": "C:/mock",
                "models": ["Fast-Model", "Slow-Model"],
                "conversations": [
                    {"id": "c-fast", "title": "Fast Conv", "workspace": "ws"},
                    {"id": "c-fast-sub", "title": "Fast Sub", "workspace": "ws", "parent": "c-fast", "agent": "worker", "user_msgs": 0},
                    {"id": "c-slow", "title": "Slow Conv", "workspace": "ws"},
                    {"id": "c-empty", "title": "No Valid TTFT", "workspace": "ws"},
                ],
                "records": [
                    # c-fast (root 0): valid 1.0, 2.0 (model 0) + boundary valid 2.004 (dur=2.0) on subagent (model 1)
                    [t0, 0, 0, 100, 50, 100, 5.0, KIND_REGULAR, 1.0],
                    [t0 + 1, 0, 0, 100, 50, 100, 5.0, KIND_REGULAR, 2.0],
                    # Invalid TTFTs on c-fast: <=0, output==0, dur==0, > dur+0.005
                    [t0 + 2, 0, 0, 100, 50, 100, 5.0, KIND_REGULAR, 0.0],
                    [t0 + 3, 0, 0, 100, 50, 0, 5.0, KIND_REGULAR, 1.5],
                    [t0 + 4, 0, 0, 100, 50, 100, 0.0, KIND_REGULAR, 1.5],
                    [t0 + 5, 0, 0, 100, 50, 100, 2.0, KIND_REGULAR, 2.01],
                    # Subagent of c-fast: valid 2.004 (within +0.005) and 4.0 on model 1
                    [t0 + 6, 1, 1, 100, 50, 100, 2.0, KIND_REGULAR, 2.004],
                    [t0 + 7, 1, 1, 100, 50, 100, 6.0, KIND_REGULAR, 4.0],
                    # c-slow (root 2): valid 5.0, 7.0
                    [t0 + 10, 2, 1, 200, 50, 100, 10.0, KIND_REGULAR, 5.0],
                    [t0 + 11, 2, 1, 200, 50, 100, 12.0, KIND_REGULAR, 7.0],
                    # c-empty (root 3): only invalid TTFTs
                    [t0 + 20, 3, 0, 300, 50, 100, 3.0, KIND_REGULAR, 0.0],
                    [t0 + 21, 3, 0, 300, 50, 100, 3.0, KIND_REGULAR, 3.5],
                ],
            },
        )

        # 1. /api/conversations TTFT fields + sort=ttft (asc/desc) with NULLs always last + aliases.
        for sort_alias in ("ttft", "avgTtft", "avg_ttft_s", "ttft_avg_s"):
            p_asc = parse_query_params({"preset": ["all"], "sort": [sort_alias], "dir": ["asc"], "tz_offset": [str(tz)]})
            self.assertEqual(p_asc.sort, "ttft")
        res_asc = query_conversations(
            ttft_db, parse_query_params({"preset": ["all"], "sort": ["ttft"], "dir": ["asc"], "tz_offset": [str(tz)]})
        )
        self.assertEqual([it["id"] for it in res_asc["items"]], ["c-fast", "c-slow", "c-empty"])
        fast_item, slow_item, empty_item = res_asc["items"]
        self.assertEqual(fast_item["ttft_samples"], 4)
        self.assertAlmostEqual(fast_item["avg_ttft_s"], (1.0 + 2.0 + 2.004 + 4.0) / 4.0, places=4)
        self.assertAlmostEqual(fast_item["p50_ttft_s"], 2.002, places=4)
        self.assertAlmostEqual(fast_item["p90_ttft_s"], 3.4012, places=4)
        self.assertEqual(slow_item["ttft_samples"], 2)
        self.assertAlmostEqual(slow_item["avg_ttft_s"], 6.0, places=4)
        self.assertAlmostEqual(slow_item["p50_ttft_s"], 6.0, places=4)
        self.assertAlmostEqual(slow_item["p90_ttft_s"], 6.8, places=4)
        self.assertEqual(empty_item["ttft_samples"], 0)
        self.assertIsNone(empty_item["avg_ttft_s"])
        self.assertIsNone(empty_item["p50_ttft_s"])
        self.assertIsNone(empty_item["p90_ttft_s"])

        res_desc = query_conversations(
            ttft_db, parse_query_params({"preset": ["all"], "sort": ["ttft"], "dir": ["desc"], "tz_offset": [str(tz)]})
        )
        self.assertEqual([it["id"] for it in res_desc["items"]], ["c-slow", "c-fast", "c-empty"])

        # Search + sort=ttft (model_rank CTE path) produces identical TTFT stats.
        res_search = query_conversations(
            ttft_db, parse_query_params({"preset": ["all"], "search": ["Fast Conv"], "sort": ["ttft"], "tz_offset": [str(tz)]})
        )
        self.assertEqual([it["id"] for it in res_search["items"]], ["c-fast"])
        self.assertEqual(res_search["items"][0]["ttft_samples"], 4)
        self.assertAlmostEqual(res_search["items"][0]["p50_ttft_s"], 2.002, places=4)

        # 2. EXPLAIN QUERY PLAN check: model_rank uses automatic covering index (root_idx=?).
        p_plan = parse_query_params({"preset": ["all"], "search": ["Fast"], "sort": ["ttft"], "tz_offset": [str(tz)]})
        cte_sql, bind, order_by, _, _, _ = _build_conversations_cte(
            p_plan, _resolve_time_bounds(p_plan), include_model_rank=True, has_lower_cols=True, has_ttft=True
        )
        conn = sqlite3.connect(str(ttft_db))
        try:
            plan_cte = [str(r[3]) for r in conn.execute(f"EXPLAIN QUERY PLAN {cte_sql} SELECT * FROM joined ORDER BY {order_by}", bind)]
            self.assertTrue(any("AUTOMATIC COVERING INDEX (root_idx=?)" in ln for ln in plan_cte), msg=plan_cte)
        finally:
            conn.close()

        # 3. /api/conversations/<id> stats, models, subagents, timeline.ttfts (rollup=1 & rollup=0).
        det_root = query_conversation_detail(
            ttft_db, "c-fast", parse_query_params({"preset": ["all"], "tz_offset": [str(tz)], "rollup": ["1"]})
        )
        assert det_root is not None
        self.assertEqual(det_root["stats"]["ttft_samples"], 4)
        self.assertAlmostEqual(det_root["stats"]["avg_ttft_s"], (1.0 + 2.0 + 2.004 + 4.0) / 4.0, places=4)
        self.assertAlmostEqual(det_root["stats"]["p50_ttft_s"], 2.002, places=4)
        self.assertAlmostEqual(det_root["stats"]["p90_ttft_s"], 3.4012, places=4)
        self.assertEqual(
            det_root["timeline"]["ttfts"],
            [1.0, 2.0, None, None, None, None, 2.004, 4.0],
        )
        self.assertEqual(len(det_root["timeline"]["ttfts"]), det_root["timeline"]["count"])
        by_model = {m["name"]: m for m in det_root["models"]}
        self.assertEqual(by_model["Fast-Model"]["ttft_samples"], 2)
        self.assertAlmostEqual(by_model["Fast-Model"]["avg_ttft_s"], 1.5, places=4)
        self.assertAlmostEqual(by_model["Fast-Model"]["p50_ttft_s"], 1.5, places=4)
        self.assertAlmostEqual(by_model["Fast-Model"]["p90_ttft_s"], 1.9, places=4)
        self.assertEqual(by_model["Slow-Model"]["ttft_samples"], 2)
        self.assertAlmostEqual(by_model["Slow-Model"]["avg_ttft_s"], 3.002, places=4)
        self.assertEqual(len(det_root["subagents"]), 1)
        sub0 = det_root["subagents"][0]
        self.assertEqual(sub0["ttft_samples"], 2)
        self.assertAlmostEqual(sub0["avg_ttft_s"], 3.002, places=4)
        self.assertAlmostEqual(sub0["p50_ttft_s"], 3.002, places=4)
        self.assertAlmostEqual(sub0["p90_ttft_s"], 3.8004, places=4)

        det_no_rollup = query_conversation_detail(
            ttft_db, "c-fast", parse_query_params({"preset": ["all"], "tz_offset": [str(tz)], "rollup": ["0"]})
        )
        assert det_no_rollup is not None
        self.assertEqual(det_no_rollup["stats"]["ttft_samples"], 2)
        self.assertEqual(det_no_rollup["timeline"]["ttfts"], [1.0, 2.0, None, None, None, None])

        # Verify per-page TTFT percentile query uses idx_rec_root_ts under realistic multi-root selectivity.
        conn = sqlite3.connect(str(ttft_db))
        try:
            conn.executemany(
                "INSERT INTO records (seq, ts, conv_idx, root_idx, model_idx, workspace, "
                "input_tokens, cache_read_tokens, output_tokens, dur_s, kind, ttft_s) "
                "VALUES (?, ?, ?, ?, 0, 'ws', 100, 0, 50, 2.0, 0, 0.5)",
                [(1000 + i, t0 + 100 + i, 10 + (i % 30), 10 + (i % 30)) for i in range(120)],
            )
            conn.execute("ANALYZE")
            plan_pct = [
                str(r[3])
                for r in conn.execute(
                    f"EXPLAIN QUERY PLAN SELECT r.root_idx, r.ttft_s FROM records r "
                    f"WHERE r.root_idx IN (?, ?) AND (1 = 1) AND {_VALID_TTFT_COND_R}",
                    [0, 2],
                )
            ]
            self.assertTrue(any("idx_rec_root_ts" in ln for ln in plan_pct), msg=plan_pct)
        finally:
            conn.close()

        # 4. Schema v3 fallback (physically missing `records.ttft_s` column) returns clean 0/None without OperationalError.
        v3_db = self.out_dir / "legacy_v3_no_ttft_col.sqlite"
        build_dashboard_sqlite(v3_db, self.payload)
        conn = sqlite3.connect(str(v3_db))
        try:
            conn.execute("UPDATE meta SET value = '3' WHERE key = 'schema_version'")
            conn.execute(
                "CREATE TABLE records_v3 AS SELECT seq, ts, conv_idx, root_idx, model_idx, workspace, "
                "input_tokens, cache_read_tokens, output_tokens, dur_s, kind FROM records"
            )
            conn.execute("DROP TABLE records")
            conn.execute("ALTER TABLE records_v3 RENAME TO records")
            conn.commit()
        finally:
            conn.close()

        for qs in (
            {"preset": ["all"], "sort": ["ttft"], "tz_offset": [str(tz)]},
            {"preset": ["all"], "search": ["root"], "sort": ["ttft"], "tz_offset": [str(tz)]},
        ):
            res_v3 = query_conversations(v3_db, parse_query_params(qs))
            self.assertGreater(res_v3["total"], 0)
            for it in res_v3["items"]:
                self.assertEqual(it["ttft_samples"], 0)
                self.assertIsNone(it["avg_ttft_s"])
                self.assertIsNone(it["p50_ttft_s"])
                self.assertIsNone(it["p90_ttft_s"])

        det_v3 = query_conversation_detail(
            v3_db, "conv-root-1", parse_query_params({"preset": ["all"], "tz_offset": [str(tz)], "rollup": ["1"]})
        )
        assert det_v3 is not None
        self.assertEqual(det_v3["stats"]["ttft_samples"], 0)
        self.assertIsNone(det_v3["stats"]["p50_ttft_s"])
        self.assertIsNone(det_v3["stats"]["p90_ttft_s"])
        self.assertIsNone(det_v3["stats"]["avg_ttft_s"])
        self.assertEqual(det_v3["timeline"]["ttfts"], [None] * det_v3["timeline"]["count"])
        for m in det_v3["models"]:
            self.assertEqual(m["ttft_samples"], 0)
            self.assertIsNone(m["p50_ttft_s"])
            self.assertIsNone(m["p90_ttft_s"])
            self.assertIsNone(m["avg_ttft_s"])
        for sb in det_v3["subagents"]:
            self.assertEqual(sb["ttft_samples"], 0)
            self.assertIsNone(sb["p50_ttft_s"])
            self.assertIsNone(sb["p90_ttft_s"])
            self.assertIsNone(sb["avg_ttft_s"])
