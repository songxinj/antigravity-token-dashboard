"""Regression tests for incremental SQLite UPSERT, `.collect_cache.sqlite`, and P0/P1 fast paths."""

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
from collector.cache import CACHE_DB_FILENAME
from collector.db import DB_FILENAME
from collector.query import parse_query_params, query_conversation_detail, query_conversations, query_meta, query_overview
from tests.helpers.collect_fixtures import (
    build_gen_blob,
    create_conv_db,
    create_summaries_db,
    enc_field_bytes,
    enc_timestamp,
)


def _enc_tool_meta(tool_name: str, start_ts: int, end_ts: int) -> bytes:
    return (
        enc_field_bytes(4, enc_field_bytes(2, tool_name.encode("utf-8")))
        + enc_field_bytes(6, enc_timestamp(start_ts))
        + enc_field_bytes(8, enc_timestamp(end_ts))
    )


def _strip_volatile_overview(ov: dict) -> dict:
    out = dict(ov)
    out.pop("data_version", None)
    out.pop("generated_at", None)
    out["models_summary"] = sorted(
        [{k: v for k, v in m.items() if k != "model_idx"} for m in ov["models_summary"]],
        key=lambda x: (-x["total"], x["name"]),
    )
    out["tools"] = {
        **ov["tools"],
        "items": [{k: v for k, v in it.items() if k != "tool_idx"} for it in ov["tools"]["items"]],
    }
    return out


def _replace_conv_db(path: Path, *, steps: list, gen_blobs: list[bytes]) -> None:
    path.unlink(missing_ok=True)
    create_conv_db(path, steps=steps, gen_blobs=gen_blobs)


def _replace_summaries_db(path: Path, *, rows: list) -> None:
    path.unlink(missing_ok=True)
    create_summaries_db(path, rows=rows)


def _sqlite_exec(db_path: Path, sql: str) -> object:
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.execute(sql)
        row = cur.fetchone()
        conn.commit()
        return row[0] if row is not None else None
    finally:
        conn.close()


class IncrementalStorageAndCacheTests(unittest.TestCase):
    def _seed_workspace_fixture(self, root: Path) -> None:
        _replace_conv_db(
            root / "conversations" / "conv-root.db",
            steps=[(0, 14, 3, None), (2, 20, 3, _enc_tool_meta("read_file", 1795000101, 1795000103))],
            gen_blobs=[build_gen_blob(emb_ts=1795000100, inp=1000, cache_read=2000, out=150, ctx_limit=256_000)],
        )
        _replace_conv_db(
            root / "conversations" / "conv-sub.db",
            steps=[(1, 20, 3, _enc_tool_meta("run_command", 1795000121, 1795000124))],
            gen_blobs=[build_gen_blob(model_enum=1669, mid="gemini-flash-worker-agy", emb_ts=1795000120, inp=400, out=80)],
        )
        _replace_conv_db(
            root / "conversations" / "conv-del.db",
            steps=[(0, 14, 3, None)],
            gen_blobs=[build_gen_blob(model_enum=342, mid="gpt-oss-120b-medium", emb_ts=1795000140, inp=600, out=60)],
        )
        _replace_summaries_db(
            root / "conversation_summaries.db",
            rows=[
                ("conv-root", "主项目任务", "", "2026-11-20T10:00:00Z", '["file:///D:/work/app"]', "", ""),
                ("conv-sub", "子代理", "", "2026-11-20T10:01:00Z", "", "worker", "conv-root"),
                ("conv-del", "待删会话", "", "2026-11-20T10:02:00Z", '["file:///D:/solo"]', "", ""),
            ],
        )

    def _mutate_workspace_fixture(self, root: Path) -> None:
        """Add colliding basename (`personal/app`), modify `conv-root`, delete `conv-del`."""
        time.sleep(0.02)
        _replace_conv_db(
            root / "conversations" / "conv-root.db",
            steps=[(0, 14, 3, None), (2, 20, 3, _enc_tool_meta("read_file", 1795000101, 1795000103))],
            gen_blobs=[
                build_gen_blob(emb_ts=1795000100, inp=1000, cache_read=2000, out=150, ctx_limit=256_000),
                build_gen_blob(emb_ts=1795000500, inp=1500, cache_read=3000, out=200, ctx_limit=256_000),
            ],
        )
        _replace_conv_db(
            root / "conversations" / "conv-new.db",
            steps=[(0, 14, 3, None), (1, 20, 3, _enc_tool_meta("edit_file", 1795000601, 1795000602))],
            gen_blobs=[build_gen_blob(model_enum=1534, mid="gemini-4-neon", emb_ts=1795000600, inp=900, out=120)],
        )
        (root / "conversations" / "conv-del.db").unlink()
        _replace_summaries_db(
            root / "conversation_summaries.db",
            rows=[
                ("conv-root", "主项目任务 v2", "", "2026-11-20T10:10:00Z", '["file:///D:/work/app"]', "", ""),
                ("conv-sub", "子代理", "", "2026-11-20T10:01:00Z", "", "worker", "conv-root"),
                ("conv-new", "个人项目", "", "2026-11-20T10:12:00Z", '["file:///D:/personal/app"]', "", ""),
            ],
        )

    def _assert_query_parity(self, inc_db: Path, full_db: Path) -> None:
        p_all = parse_query_params({"preset": ["all"], "tz_offset": ["-480"], "now_ts": ["1795001000"]})
        self.assertEqual(_strip_volatile_overview(query_overview(inc_db, p_all)), _strip_volatile_overview(query_overview(full_db, p_all)))
        inc_convs = [{k: v for k, v in it.items() if k not in ("conv_idx", "main_model_idx")} for it in query_conversations(inc_db, p_all)["items"]]
        full_convs = [{k: v for k, v in it.items() if k not in ("conv_idx", "main_model_idx")} for it in query_conversations(full_db, p_all)["items"]]
        self.assertEqual(inc_convs, full_convs)
        inc_meta, full_meta = query_meta(inc_db), query_meta(full_db)
        self.assertEqual(inc_meta["workspaces"], full_meta["workspaces"])
        self.assertEqual(inc_meta["total_records"], full_meta["total_records"])
        self.assertEqual(inc_meta["total_tool_calls"], full_meta["total_tool_calls"])
        det_inc = query_conversation_detail(inc_db, "conv-root", parse_query_params({"preset": ["all"], "rollup": ["1"]}))
        det_full = query_conversation_detail(full_db, "conv-root", parse_query_params({"preset": ["all"], "rollup": ["1"]}))
        assert det_inc is not None and det_full is not None
        self.assertEqual(det_inc["stats"], det_full["stats"])
        self.assertEqual(det_inc["context"], det_full["context"])

    def test_incremental_sqlite_upsert_parity_with_full_rebuild_and_stable_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root, out_inc, out_full = base / "antigravity", base / "out_inc", base / "out_full"
            self._seed_workspace_fixture(root)

            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                s1 = collect.run_collect(root=root, out=out_inc, verbose=False, use_cache=True)
                self.assertFalse(s1["unchanged"])
                self.assertTrue((out_inc / CACHE_DB_FILENAME).is_file())
                self.assertFalse((out_inc / collect.CACHE_FILENAME).exists())
                self.assertFalse((out_inc / "data.json").exists())
                self.assertFalse((out_inc / "data.js").exists())

                conn = sqlite3.connect(str(out_inc / DB_FILENAME))
                try:
                    root_idx_before = conn.execute("SELECT idx FROM conversations WHERE id='conv-root'").fetchone()[0]
                finally:
                    conn.close()

                self._mutate_workspace_fixture(root)
                s2 = collect.run_collect(root=root, out=out_inc, verbose=False, use_cache=True)
                self.assertFalse(s2["unchanged"])
                self.assertEqual((s2["cache_hits"], s2["cache_misses"]), (1, 2))
                collect.run_collect(root=root, out=out_full, verbose=False, use_cache=False)

            inc_db, full_db = out_inc / DB_FILENAME, out_full / DB_FILENAME
            self.assertFalse(Path(f"{inc_db}-wal").exists())
            conn = sqlite3.connect(str(inc_db))
            try:
                self.assertEqual(str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower(), "delete")
                self.assertEqual(conn.execute("SELECT idx FROM conversations WHERE id='conv-root'").fetchone()[0], root_idx_before)
                # Disambiguated workspace must cascade to unchanged subagent's records & tool_calls.
                sub_ws = {r[0] for r in conn.execute("SELECT DISTINCT workspace FROM records WHERE conv_idx=(SELECT idx FROM conversations WHERE id='conv-sub')").fetchall()}
                sub_tc_ws = {r[0] for r in conn.execute("SELECT DISTINCT workspace FROM tool_calls WHERE conv_idx=(SELECT idx FROM conversations WHERE id='conv-sub')").fetchall()}
                self.assertEqual(sub_ws, {"work/app"})
                self.assertEqual(sub_tc_ws, {"work/app"})
            finally:
                conn.close()
            self._assert_query_parity(inc_db, full_db)

    def test_semantic_noop_skips_writes_and_verbose_backfills_percentiles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root, out = base / "antigravity", base / "out"
            self._seed_workspace_fixture(root)

            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                s1 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                db_path = out / DB_FILENAME
                db_mtime_1 = db_path.stat().st_mtime_ns
                ver_1 = s1["data_version"]

                # Touch conversation_summaries.db-wal without changing metadata rows -> semantic no-op!
                (root / "conversation_summaries.db-wal").write_bytes(b"noop-wal-bytes")
                s_noop = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertTrue(s_noop["unchanged"])
                self.assertEqual(db_path.stat().st_mtime_ns, db_mtime_1)
                self.assertEqual(s_noop["data_version"], ver_1)

                # Subsequent verbose=True hits fast-path and backfills p50/p90 on demand.
                with mock.patch("collector.pipeline.print_summary"):
                    s_verb = collect.run_collect(root=root, out=out, verbose=True, use_cache=True)
                self.assertTrue(s_verb["unchanged"])
                self.assertGreater(s_verb["p50_speed"], 0.0)
                self.assertGreater(s_verb["p90_speed"], 0.0)

    def test_legacy_json_cache_migrates_once_without_rescanning_unchanged_dbs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root, out = base / "antigravity", base / "out"
            self._seed_workspace_fixture(root)

            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                s_init = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                doc = collect.load_collect_cache_doc(out / CACHE_DB_FILENAME, root, True)
                collect.save_collect_cache(
                    out / collect.CACHE_FILENAME, root, True, doc.entries,
                    meta_fp=doc.meta_fp, outputs_fp=doc.outputs_fp,
                    last_stats=doc.last_stats, swarm_cache=doc.swarm_cache,
                )
                (out / CACHE_DB_FILENAME).unlink()

                # Unchanged fast-path materializes `.collect_cache.sqlite` immediately while keeping legacy JSON.
                s_mig_fast = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertTrue(s_mig_fast["unchanged"])
                self.assertEqual(s_mig_fast["data_version"], s_init["data_version"])
                self.assertTrue((out / CACHE_DB_FILENAME).is_file())
                self.assertTrue((out / collect.CACHE_FILENAME).is_file())

                time.sleep(0.02)
                _replace_conv_db(
                    root / "conversations" / "conv-del.db",
                    steps=[(0, 14, 3, None)],
                    gen_blobs=[build_gen_blob(model_enum=342, mid="gpt-oss-120b-medium", emb_ts=1795000240, inp=999, out=99)],
                )
                s_after = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertEqual((s_after["cache_hits"], s_after["cache_misses"]), (2, 1))

    def test_corrupt_cache_self_heals_and_sparse_max_idx_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root, out = base / "antigravity", base / "out"
            self._seed_workspace_fixture(root)
            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                # Corrupt `.collect_cache.sqlite` -> must self-heal in 1 run with zero Windows handle leak.
                cache_db = out / CACHE_DB_FILENAME
                cache_db.write_bytes(b"corrupt-not-sqlite-header")
                s_heal = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertFalse(s_heal["unchanged"])
                s_next = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertTrue(s_next["unchanged"] and s_next["cache_hits"] == 3)

                # Sparse `models.idx=3999` + 2 new models -> exceeds 4000 bound and falls back to compact rebuild.
                db_path = out / DB_FILENAME
                _sqlite_exec(db_path, "UPDATE models SET idx = 3999 WHERE idx = (SELECT MAX(idx) FROM models)")
                time.sleep(0.02)
                for cid, enum_v, mid in (("conv-m1", 1534, "gemini-4-neon"), ("conv-m2", 1600, "claude-opus-4-6-thinking")):
                    _replace_conv_db(root / "conversations" / f"{cid}.db", steps=[(0, 14, 3, None)], gen_blobs=[build_gen_blob(model_enum=enum_v, mid=mid, emb_ts=1795000700, inp=500, out=50)])
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertLess(_sqlite_exec(db_path, "SELECT MAX(idx) FROM models"), 100)

                # Sparse `conversations.idx=9_999_999` + 1 new conv -> exceeds 10_000_000 bound and falls back.
                _sqlite_exec(db_path, "UPDATE conversations SET idx = 9999999 WHERE id = 'conv-del'")
                time.sleep(0.02)
                _replace_conv_db(root / "conversations" / "conv-c3.db", steps=[(0, 14, 3, None)], gen_blobs=[build_gen_blob(model_enum=342, mid="gpt-oss-120b-medium", emb_ts=1795000800, inp=300, out=30)])
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertLess(_sqlite_exec(db_path, "SELECT MAX(idx) FROM conversations"), 100)

    def test_p0_3_baseline_drift_forces_full_rebuild_and_p1_2_error_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root, out = base / "antigravity", base / "out"
            self._seed_workspace_fixture(root)
            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                db_path = out / DB_FILENAME
                stale_backup = db_path.read_bytes()

                self._mutate_workspace_fixture(root)
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                expected_recs = _sqlite_exec(db_path, "SELECT COUNT(*) FROM records")

                # Roll back dashboard.sqlite to older v3 snapshot while `.collect_cache.sqlite` stays newer (P0-3).
                time.sleep(0.02)
                db_path.write_bytes(stale_backup)
                self.assertNotEqual(_sqlite_exec(db_path, "SELECT COUNT(*) FROM records"), expected_recs)
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertEqual(_sqlite_exec(db_path, "SELECT COUNT(*) FROM records"), expected_recs)
                self.assertEqual(int(_sqlite_exec(db_path, "SELECT value FROM meta WHERE key='total_records'")), expected_recs)

                # Simulate transient OperationalError during apply_sqlite_incremental -> must fall back to full rebuild (P1-2).
                time.sleep(0.02)
                _replace_conv_db(
                    root / "conversations" / "conv-fallback.db",
                    steps=[(0, 14, 3, None)],
                    gen_blobs=[build_gen_blob(model_enum=342, mid="gpt-oss-120b-medium", emb_ts=1795000900, inp=250, out=25)],
                )
                with mock.patch(
                    "collector.storage.incremental_sync.apply_sqlite_incremental",
                    side_effect=sqlite3.OperationalError("database is locked"),
                ):
                    s_fb = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertFalse(s_fb["unchanged"])
                self.assertEqual(_sqlite_exec(db_path, "SELECT COUNT(*) FROM records"), expected_recs + 1)

                # Non-numeric corrupted meta analyze counters must not crash incremental update with ValueError.
                _sqlite_exec(db_path, "UPDATE meta SET value = 'corrupt' WHERE key IN ('pending_analyze_delta', 'analyze_row_count')")
                time.sleep(0.02)
                _replace_conv_db(
                    root / "conversations" / "conv-meta-heal.db",
                    steps=[(0, 14, 3, None)],
                    gen_blobs=[build_gen_blob(model_enum=342, mid="gpt-oss-120b-medium", emb_ts=1795000950, inp=150, out=15)],
                )
                s_heal_meta = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertFalse(s_heal_meta["unchanged"])
                self.assertEqual(_sqlite_exec(db_path, "SELECT COUNT(*) FROM records"), expected_recs + 2)
                self.assertEqual(_sqlite_exec(db_path, "SELECT value FROM meta WHERE key = 'pending_analyze_delta'"), "0")
                self.assertGreater(int(_sqlite_exec(db_path, "SELECT value FROM meta WHERE key = 'analyze_row_count'")), 0)

    def test_p1_1_stale_sidecars_cleaned_and_p1_3_single_model_ctx_limit_parity(self) -> None:
        from collector.core.records import ExtractedConversation, RawRecord
        from collector.storage.assembler import _make_conv_dict
        from collector.storage.cache_store import apply_cache_delta
        from collector.storage.conv_summary import summarize_extracted_conv
        from collector.storage.sqlite_store import build_dashboard_sqlite

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            db_path = out / DB_FILENAME
            stale_j = Path(f"{db_path}-journal")
            stale_j.write_bytes(b"stale-hot-journal")
            build_dashboard_sqlite(
                db_path,
                {"generated_at": "2026-11-27T10:00:00+08:00", "root": tmp, "models": [], "conversations": [], "records": []},
            )
            self.assertFalse(stale_j.exists())

            cache_db = out / CACHE_DB_FILENAME
            stale_cj = Path(f"{cache_db}-journal")
            stale_cj.write_bytes(b"stale-cache-journal")
            apply_cache_delta(
                cache_db, out, False, meta_updates={}, upsert_index=[], upsert_payloads=[], delete_ids=[], full_replace=True
            )
            self.assertFalse(stale_cj.exists())

        # Single-entry model_ctx_limits must be preserved identically by full (_make_conv_dict) & incremental paths (P1-3).
        ext = ExtractedConversation(
            conv_id="c1",
            source_kind="native",
            raw_records=[RawRecord(ts=1795000100, model="CustomModel", inp=50_000, cache_read=50_000, out=100, dur_s=1.0)],
            user_msgs=1,
            first_user_content="hi",
            step_models={},
            default_enum=0,
            cacheable=True,
            used_meta_ts=False,
            first_user_checked=True,
            ctx_limit=0,
            compactions=0,
            model_ctx_limits={"CustomModel": 200_000},
        )
        conv_dict = _make_conv_dict("c1", "t", "ws", "", "", "", 1, 1795000100, 1795000100, ext)
        self.assertEqual(conv_dict.get("model_ctx_limits"), {"CustomModel": 200_000})
        sm = summarize_extracted_conv(ext, 1795001000)
        self.assertEqual(sm.eff_ctx_limit, 200_000)
        self.assertAlmostEqual(sm.max_ctx_pct, 50.0, places=3)
