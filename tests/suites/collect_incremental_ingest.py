"""Regression tests for hybrid discovery, single-pass native/transcript scan, and P2 incremental ingest."""

from __future__ import annotations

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
from collector.ingest import discovery as idisc
from collector.ingest import native_incremental as ninc
from collector.ingest import native_steps as nsteps
from collector.ingest import sources as isources
from collector.ingest import summaries_db as sdb
from collector.ingest import transcript_scan as itscan
from tests.helpers.collect_fixtures import (
    build_gen_blob,
    create_conv_db,
    enc_checkpoint_meta,
    enc_field_bytes,
    enc_field_varint,
    enc_timestamp,
)


def _enc_browser_with_tool(tool_name: str, ts: int, inp: int, out: int) -> bytes:
    tool_msg = enc_field_bytes(2, tool_name.encode("utf-8"))
    return (
        enc_checkpoint_meta(ts=ts, model_enum=1018, inp=inp, out=out)
        + enc_field_bytes(4, tool_msg)
        + enc_field_bytes(6, enc_timestamp(ts))
        + enc_field_bytes(8, enc_timestamp(ts + 3))
    )


class DiscoveryAndMetadataHashTests(unittest.TestCase):
    def test_hybrid_db_discovery_live_stats_wal_and_builds_identical_fingerprints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "antigravity"
            db_path = root / "conversations" / "conv-wal.db"
            create_conv_db(db_path, gen_blobs=[build_gen_blob(emb_ts=1795000100)])
            wal = Path(f"{db_path}-wal")
            wal.write_bytes(b"active-wal-payload")
            tr = root / "brain" / "conv-wal" / ".system_generated" / "logs" / "transcript.jsonl"
            tr.parent.mkdir(parents=True)
            tr.write_text('{"type":"USER_INPUT","content":"hi"}\n', encoding="utf-8")

            cands = idisc.discover_conversation_db_candidates(root, False, prev_wal_active_ids={"conv-wal"})
            brain = idisc.discover_brain_artifacts(root, False)
            fp_map = idisc.build_all_conv_fingerprints(root, cands, brain)

            self.assertIn("conv-wal", fp_map)
            tr_res, fp_res = fp_map["conv-wal"]
            self.assertEqual(tr_res, tr)
            expected_fp = collect._build_conv_fingerprint(cands["conv-wal"], tr, transcript_stats=brain.transcript_stats)
            self.assertEqual(fp_res, expected_fp)

    def test_s_smart_brain_discovery_skips_cold_enoent_and_probe_missing_catches_active(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "antigravity"
            for cid in ("old-conv", "new-conv"):
                tr = root / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl"
                tr.parent.mkdir(parents=True)
                tr.write_text("{}\n", encoding="utf-8")
                os.utime(tr, (1700000000, 1700000000))

            mem_old = root / "brain" / "old-conv" / ".system_generated" / "swarm" / "members.json"
            mem_old.parent.mkdir(parents=True)
            mem_old.write_text(json.dumps({"title": "旧 Swarm"}), encoding="utf-8")
            os.utime(mem_old, (1700000100, 1700000100))
            mem_cli = Path(tmp) / "antigravity-cli" / "brain" / "old-conv" / ".system_generated" / "swarm" / "members.json"
            mem_cli.parent.mkdir(parents=True)
            mem_cli.write_text(json.dumps({"title": "更新 Swarm"}), encoding="utf-8")
            os.utime(mem_cli, (1700000900, 1700000900))

            # Known cold conv skips swarm stat during parallel pass, then follow-up probe picks fresher mtime.
            art = idisc.discover_brain_artifacts(root, True, prev_known_ids={"old-conv", "new-conv"})
            self.assertNotIn("old-conv", art.swarm_titles)
            swarm_out: dict[str, list[object]] = {}
            art2 = idisc.probe_missing_swarm_titles(art, {"old-conv"}, root_dir=root, is_default_root=True, swarm_cache_out=swarm_out)
            self.assertEqual(art2.swarm_titles.get("old-conv"), "更新 Swarm")
            self.assertEqual(len(swarm_out), 2)

            art_full = idisc.discover_brain_artifacts(root, True)
            self.assertEqual(art_full.swarm_titles.get("old-conv"), "更新 Swarm")

    def test_dir_rank0_not_a_directory_raises_when_root_is_dir_but_skips_when_default_root_is_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "source"
            root.mkdir()
            with mock.patch("collector.discovery.os.scandir", side_effect=NotADirectoryError("corrupt subdir")):
                with self.assertRaises(NotADirectoryError):
                    collect.discover_conversation_db_candidates(root, is_default_root=False)
                with self.assertRaises(NotADirectoryError):
                    collect.discover_brain_artifacts(root, is_default_root=False)

            file_root = Path(tmp) / "antigravity"
            file_root.write_text("not a dir", encoding="utf-8")
            with mock.patch("collector.discovery.os.scandir", side_effect=NotADirectoryError("enotdir")):
                self.assertEqual(collect.discover_conversation_db_candidates(file_root, is_default_root=True), {})
                self.assertEqual(collect.discover_brain_artifacts(file_root, is_default_root=True).transcript_map, {})

    def test_metadata_content_hash_stable_and_sensitive_to_business_fields(self) -> None:
        m1 = {"a": {"title": "T1", "preview": "P", "last_mod_ts": 100, "workspace": "ws", "workspace_path": "/w", "agent": "", "parent": "", "swarm_title": ""}}
        m2 = {"a": dict(m1["a"], extra_ignored_col="noise")}
        m3 = {"a": dict(m1["a"], title="T2")}
        self.assertEqual(sdb.compute_metadata_content_hash(m1), sdb.compute_metadata_content_hash(m2))
        self.assertNotEqual(sdb.compute_metadata_content_hash(m1), sdb.compute_metadata_content_hash(m3))


class SinglePassAndIncrementalExtractTests(unittest.TestCase):
    def test_single_pass_steps_decodes_step85_as_both_browser_and_tool_in_one_sql(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "step85.db"
            ts0 = 1795001000
            create_conv_db(
                db_path,
                steps=[
                    (0, 14, 3, None),
                    (1, 15, 3, enc_field_bytes(1, enc_timestamp(ts0)) + enc_field_varint(11, 1318)),
                    (2, 85, 3, _enc_browser_with_tool("browser_subagent", ts0 + 5, 5000, 400)),
                ],
                gen_blobs=[build_gen_blob(emb_ts=ts0, step_indices=[1], inp=1000, out=100)],
            )
            batch_null = nsteps.decode_step_rows([(3, 23, None, 0, None, None)], ts0 + 100)
            self.assertEqual(batch_null.step_count, 1)
            executed: list[str] = []
            real_conn = sqlite3.connect

            def trace_conn(*a: object, **kw: object) -> sqlite3.Connection:
                c = real_conn(*a, **kw)
                c.set_trace_callback(executed.append)
                return c

            with mock.patch("sqlite3.connect", side_effect=trace_conn):
                res = collect.collect_native_db_raw(db_path, "c85", None)
            self.assertTrue(res.db_ok)
            self.assertEqual(sum(1 for s in executed if "FROM steps" in s), 1)
            self.assertEqual(sum(1 for r in res.raw_records if r.kind == collect.KIND_BROWSER_SUBAGENT), 1)
            self.assertEqual(len(res.raw_tools), 1)
            self.assertEqual(res.raw_tools[0].tool, "browser_subagent")
            self.assertEqual(res.raw_tools[0].inp, 5000)

    def test_transcript_byte_offset_incremental_append_partial_line_and_rewrite_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tr = Path(tmp) / "transcript.jsonl"
            u_line = json.dumps({"type": "USER_INPUT", "step_index": 0, "content": "首条提问"}) + "\n"
            ck1 = json.dumps({"type": "CHECKPOINT", "step_index": 10, "created_at": "2026-11-20T10:00:00Z", "input_tokens": 50000, "cache_read_tokens": 0, "output_tokens": 1000}) + "\n"
            tr.write_bytes((u_line + ck1[:-1]).encode("utf-8"))
            inc0: list[dict[str, object] | None] = []
            recs0, _fu0, _c0, _n0, ok0 = itscan._scan_transcript_checkpoints_and_user_status(tr, need_first_user=True, tr_inc_out=inc0)
            assert inc0[0] is not None
            self.assertTrue(ok0 and len(recs0) == 1)
            self.assertEqual((inc0[0]["offset"], inc0[0]["ckpt_rows"]), (len(u_line.encode("utf-8")), []))

            with open(tr, "ab") as fh:
                fh.write(b"\n")
            inc1: list[dict[str, object] | None] = []
            recs1, fu1, cbs1, _n1, ok1 = itscan._scan_transcript_checkpoints_and_user_status(
                tr, need_first_user=True, prev_tr_inc=inc0[0], prev_first_user=None, tr_inc_out=inc1
            )
            assert inc1[0] is not None
            self.assertTrue(ok1 and len(recs1) == 1 and cbs1 == {10: 1} and "首条提问" in (fu1 or ""))

            ck2 = json.dumps({"type": "CHECKPOINT", "step_index": 20, "created_at": "2026-11-20T10:05:00Z", "input_tokens": 60000, "cache_read_tokens": 0, "output_tokens": 1200}) + "\n"
            with open(tr, "ab") as fh:
                fh.write((ck2 + '{"type":"CHECKPOINT","step_index":30,').encode("utf-8"))
            inc2: list[dict[str, object] | None] = []
            recs2, fu2, cbs2, _n2, ok2 = itscan._scan_transcript_checkpoints_and_user_status(
                tr, need_first_user=True, prev_tr_inc=inc1[0], prev_first_user=fu1, tr_inc_out=inc2
            )
            assert inc2[0] is not None
            self.assertTrue(ok2 and len(recs2) == 2 and cbs2 == {10: 1, 20: 1} and fu2 == fu1)
            self.assertEqual(inc2[0]["offset"], len((u_line + ck1 + ck2).encode("utf-8")))

            tr.write_bytes(u_line.encode("utf-8"))
            recs3, fu3, cbs3, _n3, ok3 = itscan._scan_transcript_checkpoints_and_user_status(
                tr, need_first_user=True, prev_tr_inc=inc2[0], prev_first_user=fu2
            )
            self.assertTrue(ok3 and recs3 == [] and cbs3 == {} and "首条提问" in (fu3 or ""))

    def _make_base_big_db(self, base: Path, ts0: int) -> tuple[Path, Path]:
        db_path = base / "big.db"
        tr_path = base / "transcript.jsonl"
        tr_path.write_text('{"type":"USER_INPUT","content":"大库测试"}\n', encoding="utf-8")
        create_conv_db(
            db_path,
            steps=[
                (0, 14, 3, enc_field_bytes(1, enc_timestamp(ts0))),
                (1, 15, 3, enc_field_bytes(1, enc_timestamp(ts0 + 1)) + enc_field_varint(11, 1535)),
            ],
            gen_blobs=[build_gen_blob(emb_ts=ts0 + 1, step_indices=[1], inp=1000, out=100, ctx_limit=512_000)],
        )
        return db_path, tr_path

    def test_native_db_row_incremental_append_matches_full_parse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ts0 = 1795002000
            db_path, tr_path = self._make_base_big_db(Path(tmp), ts0)
            with (
                mock.patch.object(ninc, "MIN_INCREMENTAL_DB_BYTES", 1),
                mock.patch.object(ninc, "MIN_INCREMENTAL_STEPS", 2),
                mock.patch("collector.ingest.native_collect.MIN_INCREMENTAL_DB_BYTES", 1),
            ):
                ext1 = isources._extract_single_conversation(
                    "big", [(db_path, 1, 1, 0, 0)], tr_path, need_first_user=True, fallback_meta_ts=0
                )
                assert ext1.inc_state is not None and "db_inc" in ext1.inc_state

                with closing(sqlite3.connect(db_path)) as conn, conn:
                    conn.execute(
                        "INSERT INTO steps (idx, step_type, status, metadata) VALUES (?, ?, ?, ?)",
                        (2, 15, 3, enc_field_bytes(1, enc_timestamp(ts0 + 9)) + enc_field_varint(11, 1318)),
                    )
                    conn.execute(
                        "INSERT INTO steps (idx, step_type, status, metadata) VALUES (?, ?, ?, ?)",
                        (3, 20, 3, enc_field_bytes(4, enc_field_bytes(2, b"read_file")) + enc_field_bytes(6, enc_timestamp(ts0 + 10)) + enc_field_bytes(8, enc_timestamp(ts0 + 12))),
                    )
                    conn.execute(
                        "INSERT INTO gen_metadata (idx, data) VALUES (?, ?)",
                        (1, build_gen_blob(emb_ts=ts0 + 10, step_indices=[2], inp=2000, out=200, ctx_limit=512_000)),
                    )

                with mock.patch("collector.ingest.native_collect._read_native_db_tables", side_effect=AssertionError("must use incremental path")):
                    ext2 = isources._extract_single_conversation(
                        "big", [(db_path, 2, 2, 0, 0)], tr_path, need_first_user=True, fallback_meta_ts=0,
                        prev_extracted=ext1, prev_inc_state=ext1.inc_state,
                    )
                ext2_full = isources._extract_single_conversation(
                    "big", [(db_path, 2, 2, 0, 0)], tr_path, need_first_user=True, fallback_meta_ts=0
                )
                self.assertEqual(ext2.raw_records, ext2_full.raw_records)
                self.assertEqual(ext2.raw_tools, ext2_full.raw_tools)
                self.assertEqual(ext2.ctx_limit, ext2_full.ctx_limit)

    def test_native_db_row_incremental_falls_back_on_inplace_update_and_rewind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ts0 = 1795002000
            db_path, tr_path = self._make_base_big_db(Path(tmp), ts0)
            with (
                mock.patch.object(ninc, "MIN_INCREMENTAL_DB_BYTES", 1),
                mock.patch.object(ninc, "MIN_INCREMENTAL_STEPS", 2),
                mock.patch("collector.ingest.native_collect.MIN_INCREMENTAL_DB_BYTES", 1),
            ):
                ext1 = isources._extract_single_conversation("big", [(db_path, 1, 1, 0, 0)], tr_path, need_first_user=True, fallback_meta_ts=0)
                with closing(sqlite3.connect(db_path)) as conn, conn:
                    conn.execute("UPDATE gen_metadata SET data=? WHERE idx=0", (build_gen_blob(emb_ts=ts0 + 500, step_indices=[1], inp=9999, out=99, ctx_limit=512_000),))
                ext2 = isources._extract_single_conversation("big", [(db_path, 2, 2, 0, 0)], tr_path, need_first_user=True, fallback_meta_ts=0, prev_extracted=ext1, prev_inc_state=ext1.inc_state)
                self.assertEqual([r.inp for r in ext2.raw_records], [9999])

                with closing(sqlite3.connect(db_path)) as conn, conn:
                    conn.execute("UPDATE steps SET status=5 WHERE idx=1")
                    conn.execute("INSERT INTO steps (idx, step_type, status, metadata) VALUES (2, 14, 3, NULL)")
                ext3 = isources._extract_single_conversation("big", [(db_path, 3, 3, 0, 0)], tr_path, need_first_user=True, fallback_meta_ts=0, prev_extracted=ext2, prev_inc_state=ext2.inc_state)
                self.assertEqual(ext3.user_msgs, 2)

                tr_path.write_bytes(('{"type":"USER_INPUT","content":"大库测试"}\n{"type":"CHECKPOINT","step_index":50,"created_at":"2026-11-20T10:00:00Z","input_tokens":50000,"output_tokens":500}\n').encode("utf-8"))
                ext4 = isources._extract_single_conversation("big", [(db_path, 4, 4, 0, 0)], tr_path, need_first_user=True, fallback_meta_ts=0)
                tr_path.write_bytes(('{"type":"USER_INPUT","content":"大库测试"}\n{"type":"CHECKPOINT","step_index":50,"created_at":"2026-11-20T10:05:00Z","input_tokens":77777,"output_tokens":700}\n').encode("utf-8"))
                with closing(sqlite3.connect(db_path)) as conn, conn:
                    conn.execute("INSERT INTO steps (idx, step_type, status, metadata) VALUES (3, 14, 3, NULL)")
                ext5 = isources._extract_single_conversation("big", [(db_path, 5, 5, 0, 0)], tr_path, need_first_user=True, fallback_meta_ts=0, prev_extracted=ext4, prev_inc_state=ext4.inc_state)
                self.assertEqual([r.inp for r in ext5.raw_records if r.kind == collect.KIND_COMPACTION], [77777])

    def test_native_db_row_incremental_falls_back_on_timestampless_delta_tool_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ts0 = 1795002000
            db_path = Path(tmp) / "no_step_ts.db"
            tr_path = Path(tmp) / "transcript.jsonl"
            tr_path.write_text('{"type":"USER_INPUT","content":"无步骤时间测试"}\n', encoding="utf-8")
            # Steps have NO timestamps, while gen_metadata has direct embedded ts -> qualifies for db_inc with empty tail_step_ts.
            create_conv_db(
                db_path,
                steps=[
                    (0, 14, 3, None),
                    (1, 15, 3, enc_field_varint(11, 1535)),
                ],
                gen_blobs=[build_gen_blob(emb_ts=ts0 + 1, step_indices=[1], inp=1000, out=100, ctx_limit=512_000)],
            )
            with (
                mock.patch.object(ninc, "MIN_INCREMENTAL_DB_BYTES", 1),
                mock.patch.object(ninc, "MIN_INCREMENTAL_STEPS", 2),
                mock.patch("collector.ingest.native_collect.MIN_INCREMENTAL_DB_BYTES", 1),
            ):
                ext1 = isources._extract_single_conversation(
                    "no_step_ts", [(db_path, 1, 1, 0, 0)], tr_path, need_first_user=True, fallback_meta_ts=ts0
                )
                assert ext1.inc_state is not None and "db_inc" in ext1.inc_state
                self.assertEqual(ext1.inc_state["db_inc"]["tail_step_ts"], [])

                # Append a tool call step that lacks its own timestamp; incremental path must return None to trigger full read.
                with closing(sqlite3.connect(db_path)) as conn, conn:
                    conn.execute(
                        "INSERT INTO steps (idx, step_type, status, metadata) VALUES (?, ?, ?, ?)",
                        (2, 20, 3, enc_field_bytes(4, enc_field_bytes(2, b"read_file"))),
                    )
                inc_res = ninc.try_collect_native_db_incremental(
                    db_path, tr_path, prev_extracted=ext1, prev_inc_state=ext1.inc_state,
                    need_first_user=True, valid_upper=ts0 + 3600,
                    scan_ckpt_fn=itscan._scan_transcript_checkpoints_and_user_status,
                )
                self.assertIsNone(inc_res)

                # Full extraction fallback preserves the tool call using fallback_meta_ts instead of silently dropping it.
                ext2 = isources._extract_single_conversation(
                    "no_step_ts", [(db_path, 2, 2, 0, 0)], tr_path, need_first_user=True, fallback_meta_ts=ts0,
                    prev_extracted=ext1, prev_inc_state=ext1.inc_state,
                )
                self.assertEqual([t.tool for t in ext2.raw_tools], ["read_file"])
                self.assertEqual(ext2.raw_tools[0].ts, ts0)


if __name__ == "__main__":
    unittest.main()
