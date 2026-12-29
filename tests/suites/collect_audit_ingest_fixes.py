"""Regression tests for P0-1, P1-5/6/7/8/9, P2, and P3 core/ingest audit fixes."""

from __future__ import annotations

import errno
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import collect
from collector.core import locks as clocks
from collector.core import math_utils, model_norm, proto
from collector.core.constants import NO_WORKSPACE_LABEL
from collector.core.records import NativeDbExtraction, RawToolCall
from collector.ingest import brain_discovery as bdisc
from collector.ingest import cache_io
from collector.ingest import discovery as idisc
from collector.ingest import native_collect as ncollect
from collector.ingest import native_incremental as ninc
from collector.ingest import native_steps as nsteps
from collector.ingest import native_tools as ntools
from collector.ingest import summaries_db as sdb
from collector.ingest import transcript as itranscript
from collector.ingest import transcript_scan as itscan
from collector.ingest import uris as iuris
from tests.helpers.collect_fixtures import (
    build_gen_blob,
    create_conv_db,
    enc_checkpoint_meta,
    enc_field_bytes,
    enc_field_varint,
    enc_timestamp,
)


class IngestAuditFixTests(unittest.TestCase):
    def test_p0_1_production_run_collect_hits_native_db_incremental(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "antigravity"
            out = Path(tmp) / "out"
            ts0 = 1795010000
            db_path = root / "conversations" / "big-prod.db"
            tr_path = root / "brain" / "big-prod" / ".system_generated" / "logs" / "transcript.jsonl"
            tr_path.parent.mkdir(parents=True)
            tr_path.write_text('{"type":"USER_INPUT","content":"生产增量验证"}\n', encoding="utf-8")
            create_conv_db(
                db_path,
                steps=[
                    (0, 14, 3, enc_field_bytes(1, enc_timestamp(ts0))),
                    (1, 15, 3, enc_field_bytes(1, enc_timestamp(ts0 + 1)) + enc_field_varint(11, 1535)),
                ],
                gen_blobs=[build_gen_blob(emb_ts=ts0 + 1, step_indices=[1], inp=1000, out=100, ctx_limit=512_000)],
            )

            with (
                mock.patch.object(ninc, "MIN_INCREMENTAL_DB_BYTES", 1),
                mock.patch.object(ninc, "MIN_INCREMENTAL_STEPS", 2),
                mock.patch.object(ncollect, "MIN_INCREMENTAL_DB_BYTES", 1),
            ):
                st1 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertEqual(st1["conversations"], 1)

                with closing(sqlite3.connect(db_path)) as conn, conn:
                    conn.execute(
                        "INSERT INTO steps (idx, step_type, status, metadata) VALUES (?, ?, ?, ?)",
                        (2, 15, 3, enc_field_bytes(1, enc_timestamp(ts0 + 10)) + enc_field_varint(11, 1535)),
                    )
                    conn.execute(
                        "INSERT INTO gen_metadata (idx, data) VALUES (?, ?)",
                        (1, build_gen_blob(emb_ts=ts0 + 10, step_indices=[2], inp=2200, out=220, ctx_limit=512_000)),
                    )

                inc_hits: list[bool] = []
                real_inc = ninc.try_collect_native_db_incremental

                def spy_inc(*args: object, **kwargs: object) -> NativeDbExtraction | None:
                    res = real_inc(*args, **kwargs)
                    inc_hits.append(res is not None)
                    return res

                with (
                    mock.patch.object(ncollect, "try_collect_native_db_incremental", side_effect=spy_inc),
                    mock.patch.object(ncollect, "_read_native_db_tables", side_effect=AssertionError("must use incremental path")),
                ):
                    st2 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)

                self.assertEqual(inc_hits, [True])
                self.assertEqual(st2["records"], 2)

    def test_p1_5_ro_multi_select_wrapped_in_begin_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "snap.db"
            ts0 = 1795011000
            create_conv_db(
                db_path,
                steps=[(0, 15, 3, enc_field_bytes(1, enc_timestamp(ts0)) + enc_field_varint(11, 1318))],
                gen_blobs=[build_gen_blob(emb_ts=ts0, step_indices=[0], inp=500, out=50)],
            )
            executed: list[str] = []
            real_conn = sqlite3.connect

            def trace_conn(*args: object, **kwargs: object) -> sqlite3.Connection:
                conn = real_conn(*args, **kwargs)
                conn.set_trace_callback(executed.append)
                return conn

            with mock.patch("sqlite3.connect", side_effect=trace_conn):
                res = collect.collect_native_db_raw(db_path, "snap", None)
            self.assertTrue(res.db_ok)
            self.assertIn("BEGIN", executed)
            self.assertIn("ROLLBACK", executed)

    def test_p1_6_incremental_guards_nonterminal_future_step_and_trailing_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ts0 = 1795012000
            db_pending = Path(tmp) / "pending.db"
            create_conv_db(
                db_pending,
                steps=[
                    (0, 14, 3, enc_field_bytes(1, enc_timestamp(ts0))),
                    (1, 15, 1, enc_field_bytes(1, enc_timestamp(ts0 + 1)) + enc_field_varint(11, 1318)),
                ],
                gen_blobs=[build_gen_blob(emb_ts=ts0 + 1, step_indices=[1], inp=1000, out=100)],
            )
            with (
                mock.patch.object(ninc, "MIN_INCREMENTAL_DB_BYTES", 1),
                mock.patch.object(ninc, "MIN_INCREMENTAL_STEPS", 2),
                mock.patch.object(ncollect, "MIN_INCREMENTAL_DB_BYTES", 1),
            ):
                ext_pending = collect.collect_native_db_raw(db_pending, "pending", None)
                self.assertIsNone((ext_pending.inc_state or {}).get("db_inc"))

                db_future = Path(tmp) / "future.db"
                create_conv_db(
                    db_future,
                    steps=[
                        (0, 14, 3, enc_field_bytes(1, enc_timestamp(ts0))),
                        (1, 15, 3, enc_field_bytes(1, enc_timestamp(ts0 + 1)) + enc_field_varint(11, 1318)),
                    ],
                    gen_blobs=[build_gen_blob(emb_ts=ts0 + 1, step_indices=[1, 99], inp=1000, out=100)],
                )
                ext_future = collect.collect_native_db_raw(db_future, "future", None)
                self.assertIsNone((ext_future.inc_state or {}).get("db_inc"))

            tr = Path(tmp) / "tr.jsonl"
            line0 = json.dumps({"type": "PLANNER_RESPONSE", "step_index": 1, "content": "no user input"}) + "\n"
            tail_ckpt = json.dumps({"type": "CHECKPOINT", "step_index": 5, "content": "<summary>compacted</summary>"})
            tr.write_bytes((line0 + tail_ckpt).encode("utf-8"))
            inc0: list[dict[str, object] | None] = []
            _r0, _fu0, cbs0, _n0, ok0 = itscan._scan_transcript_checkpoints_and_user_status(
                tr, need_first_user=True, tr_inc_out=inc0
            )
            self.assertTrue(ok0 and cbs0 == {5: 1})
            assert inc0[0] is not None and inc0[0]["first_user_checked"] is True

            # Incremental tail scan on identical file keeps trailing unterminated 0-token checkpoint & avoids full rescan.
            with mock.patch.object(itscan, "_scan_full_single_pass", side_effect=AssertionError("must use incremental tail")):
                _r1, _fu1, cbs1, _n1, ok1 = itscan._scan_transcript_checkpoints_and_user_status(
                    tr, need_first_user=True, prev_tr_inc=inc0[0], prev_first_user=None
                )
            self.assertTrue(ok1 and cbs1 == {5: 1})

    def test_p1_7_transcript_sorting_same_second_oob_and_unsorted_turn_picker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tr = Path(tmp) / "tr.jsonl"
            lines = [
                json.dumps({"type": "TOOL_RESULT", "step_index": 2, "created_at": "2026-11-20T10:00:05Z"}),
                json.dumps({
                    "type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "2026-11-20T10:00:05Z",
                    "model": "gemini-4-neon-high", "input_tokens": 500, "output_tokens": 50,
                    "tool_calls": [{"name": "read_file"}],
                }),
                json.dumps({
                    "type": "PLANNER_RESPONSE", "step_index": -1, "created_at": "2026-11-20T10:00:01Z",
                    "model": "gemini-4-neon-high", "input_tokens": 200, "output_tokens": 20,
                }),
            ]
            tr.write_text("\n".join(lines) + "\n", encoding="utf-8")
            steps_out: list[int | None] = []
            recs, _u, _fu, _c = itranscript._collect_transcript_raw_with_compactions(tr, record_steps_out=steps_out)
            self.assertEqual([r.ts for r in recs], sorted(r.ts for r in recs))
            self.assertIsNone(steps_out[0])
            self.assertEqual(steps_out[1], 1)

        # Unsorted reg_ts must still find the latest ts <= dtc_ts instead of breaking early.
        self.assertEqual(ntools._pick_regular_turn_index(150, [200, 120, 140], False), 2)

    def test_p1_8_discovery_transient_lock_and_deleted_hot_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "antigravity"
            cdir = root / "conversations"
            cdir.mkdir(parents=True)
            db_ok = cdir / "ok.db"
            db_gone = cdir / "gone.db"
            create_conv_db(db_ok, gen_blobs=[build_gen_blob(emb_ts=1795013000)])
            create_conv_db(db_gone, gen_blobs=[build_gen_blob(emb_ts=1795013000)])
            db_files = {"ok": (db_ok, 1, 100), "gone": (db_gone, 1, 100)}
            db_gone.unlink()
            idisc._refresh_active_db_stats(
                db_files, {"ok": (1, 10), "gone": (1, 10)}, set(), None, os.stat, lambda _s: None
            )
            self.assertIn("ok", db_files)
            self.assertNotIn("gone", db_files)

            bdir = root / "brain" / "conv-lock" / ".system_generated" / "swarm"
            bdir.mkdir(parents=True)
            (bdir / "members.json").write_text('{"title":"T"}', encoding="utf-8")
            with mock.patch("collector.ingest.brain_discovery.log_stderr"):
                art = bdisc.discover_brain_artifacts(
                    root, False, stat_fn=mock.Mock(side_effect=PermissionError("av lock")), sleep_fn=lambda _s: None
                )
            self.assertTrue(art.swarm_read_failed)

    def test_p1_9_locks_fail_fast_on_non_contention_and_refcount_eviction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / ".collect.lock"
            perm_err = OSError(errno.EINVAL, "invalid lock operation")
            with mock.patch.object(clocks, "_is_lock_contention_error", return_value=False):
                with mock.patch("collector.core.locks.msvcrt.locking" if os.name == "nt" else "collector.core.locks.fcntl.flock", side_effect=perm_err):
                    with self.assertRaises(OSError) as ctx:
                        with clocks.interprocess_file_lock(lock_path, timeout_sec=5.0):
                            pass
            self.assertEqual(ctx.exception.errno, errno.EINVAL)

            slot = clocks._checkout_thread_lock("test-refcount-key")
            try:
                self.assertEqual(slot.refs, 1)
                self.assertFalse(slot.lock.locked())
                with clocks._PROCESS_LOCKS_GUARD:
                    clocks._evict_idle_thread_locks()
                    self.assertIs(clocks._PROCESS_LOCKS.get("test-refcount-key"), slot)
            finally:
                clocks._checkin_thread_lock("test-refcount-key", slot)

    def test_p2_p3_browser_over_64kb_records_norm_uris_cache_and_math(self) -> None:
        # Browser Subagent metadata > 64KB still emits browser_billed.
        ts0 = 1795014000
        big_pad = enc_field_bytes(99, b"x" * 70_000)
        blob = enc_checkpoint_meta(ts=ts0, model_enum=1018, inp=3333, out=222) + big_pad
        batch = nsteps.decode_step_rows([(1, 85, 3, 0, blob, None)], ts0 + 100)
        self.assertEqual(len(batch.browser_billed), 1)
        self.assertEqual(batch.browser_billed[0][3], 3333)

        # NativeDbExtraction __eq__ and _replace honor extra fields.
        e1 = NativeDbExtraction(True, [], 0, None, {}, 0, False, raw_tools=[RawToolCall(ts0, "m", "t", 1.0, 0)])
        e2 = NativeDbExtraction(True, [], 0, None, {}, 0, False, raw_tools=[])
        self.assertNotEqual(e1, e2)
        e3 = e1._replace(user_msgs=5)
        self.assertEqual(e3.user_msgs, 5)
        self.assertEqual(e3.raw_tools, e1.raw_tools)

        # Symmetric pro vs flash mismatch & empty URI fallback & percentile_linear & proto merge.
        self.assertEqual(model_norm.normalize_model_name("gemini-3.1-pro-preview", "Gemini 3.8 Flash (High)", 0), "gemini-3.1-pro-preview")
        self.assertEqual(iuris.parse_workspace('["file://"]'), (NO_WORKSPACE_LABEL, ""))
        self.assertEqual(math_utils.percentile_linear([10.0, 20.0, 30.0], 0.5), 20.0)
        merged = proto.parse_fields(
            enc_field_bytes(1, b"abc") + enc_field_bytes(1, b"def") + enc_field_bytes(1, b"ghi"),
            wanted=frozenset((1,)),
            merge_fields=frozenset((1,)),
        )
        self.assertEqual(merged[1], b"abcdefghi")

        # Newer summary entry wins across sibling roots; sqlite cache preferred over stale JSON.
        cur = {"title": "Old", "preview": "", "last_mod_ts": 100, "workspace": "w1", "workspace_path": "/w1", "agent": "", "parent": "", "swarm_title": ""}
        sdb._merge_summary_entry(cur, {"title": "New", "preview": "P", "last_mod_ts": 200, "workspace": "w2", "workspace_path": "/w2", "agent": "", "parent": "", "swarm_title": ""})
        self.assertEqual((cur["title"], cur["last_mod_ts"], cur["workspace"]), ("New", 200, "w2"))

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / ".collect_cache.json").write_text("{}", encoding="utf-8")
            (out / ".collect_cache.sqlite").write_bytes(b"placeholder")
            called: list[Path] = []
            doc = cache_io.load_collect_cache_doc(
                out / ".collect_cache.json", out, False,
                sqlite_loader=lambda p, _r, _d: (called.append(p) or cache_io.LoadedCacheDoc({}, None, None, None, None, True)),
            )
            self.assertTrue(doc.valid)
            self.assertEqual(called, [out / ".collect_cache.sqlite"])


if __name__ == "__main__":
    unittest.main()
