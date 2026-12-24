"""End-to-end title resolution, incremental cache equivalence, and failed-DB recovery tests."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import collect  # noqa: E402
from tests.helpers.collect_fixtures import (  # noqa: E402
    build_gen_blob,
    create_conv_db,
    create_summaries_db,
    enc_checkpoint_meta,
)


class EndToEndTitlesCacheAndDiscoveryTests(unittest.TestCase):
    def _build_fixture_tree(self, base: Path) -> tuple[Path, Path]:
        root = base / "antigravity"
        cli = base / "antigravity-cli"
        out = base / "out"
        root.mkdir(parents=True)
        cli.mkdir(parents=True)

        create_conv_db(
            root / "conversations" / "conv-preview.db",
            steps=[
                (5, 23, 3, enc_checkpoint_meta(ts=1795000005, model_enum=1050, inp=110, out=6)),
                (80, 23, 3, enc_checkpoint_meta(ts=1795000080, model_enum=1320, inp=250000, out=3000)),
            ],
            step_payloads={5: b"title checkpoint", 80: b"<summary>real compaction</summary>"},
            gen_blobs=[
                build_gen_blob(
                    model_enum=1320,
                    mid="gemini-3.8-flash",
                    lbl="Gemini 3.8 Flash (Low)",
                    ctx_limit=256_000,
                )
            ],
        )

        create_conv_db(
            cli / "conversations" / "conv-cli-merge.db",
            gen_blobs=[
                build_gen_blob(
                    model_enum=1527,
                    mid="gemini-4-hydrogen",
                    lbl="Gemini 4 Hydrogen (Low)",
                    ctx_limit=512_000,
                )
            ],
        )

        swarm_dir = root / "brain" / "conv-swarm-root" / ".system_generated" / "swarm"
        swarm_dir.mkdir(parents=True)
        (swarm_dir / "members.json").write_text(
            json.dumps({"title": "物理仿真实验平台", "members": []}, ensure_ascii=False),
            encoding="utf-8",
        )
        create_conv_db(
            root / "conversations" / "conv-worker.db",
            gen_blobs=[
                build_gen_blob(
                    model_enum=1669,
                    mid="gemini-flash-worker-agy",
                    lbl="Wrong Parent Label",
                    emb_ts=1795000100,
                )
            ],
        )

        create_conv_db(root / "conversations" / "conv-dup.db", gen_blobs=[])
        create_conv_db(
            cli / "conversations" / "conv-dup.db",
            gen_blobs=[
                build_gen_blob(
                    model_enum=1438,
                    mid="gemini-4-carbon",
                    lbl="Gemini 4 Carbon (Low)",
                    emb_ts=1795000200,
                )
            ],
        )

        create_conv_db(
            root / "conversations" / "my-wallet.db",
            gen_blobs=[
                build_gen_blob(
                    model_enum=342,
                    mid="gpt-oss-120b-medium",
                    lbl="GPT-OSS 120B (Medium)",
                    emb_ts=1795000300,
                )
            ],
        )

        create_summaries_db(
            root / "conversation_summaries.db",
            rows=[
                ("conv-preview", "", "静态资源服务部署方案", "2026-11-20T10:00:00Z", '["file:///D:/demo-workspace"]', "", ""),
                ("conv-cli-merge", "", "<USER_REQUEST> 很长很长的原始用户提示词不应覆盖兄弟库语义标题", "2026-11-20T10:00:00Z", "", "", ""),
                ("conv-swarm-root", "/swarm 请帮我写一个仿真示例", "/swarm 请帮我写一个仿真示例", "2026-11-20T10:00:00Z", '["file:///D:/demo-workspace"]', "", ""),
                ("conv-worker", "已实现 src/sim.js", "", "2026-11-20T10:01:00Z", "", "ui-renderer", "conv-swarm-root"),
                ("conv-dup", "跨目录重复会话", "", "2026-11-20T10:02:00Z", '["file:///D:/demo-workspace"]', "", ""),
                ("my-wallet", "钱包测试 </script>\u2028行分隔", "", "2026-11-20T10:03:00Z", '["file:///D:/demo-workspace"]', "", ""),
            ],
            parents=[],
        )
        create_summaries_db(
            cli / "conversation_summaries.db",
            rows=[
                ("conv-cli-merge", "Clean Semantic CLI Title", "", "2026-11-20T10:00:00Z", '["file:///D:/demo-workspace"]', "", ""),
            ],
            parents=[],
        )
        return root, out

    def test_titles_models_js_escape_and_incremental_cache_equivalence(self) -> None:
        def read_sqlite_snapshot(db_file: Path) -> tuple[list[str], dict[str, dict[str, object]], list[tuple[object, ...]]]:
            conn = sqlite3.connect(str(db_file))
            try:
                models = [str(r[0]) for r in conn.execute("SELECT name FROM models ORDER BY idx ASC").fetchall()]
                convs = {
                    str(r[0]): {"id": str(r[0]), "title": str(r[1]), "workspace": str(r[2]), "ctx_limit": int(r[3]), "compactions": int(r[4])}
                    for r in conn.execute("SELECT id, title, workspace, ctx_limit, compactions FROM conversations").fetchall()
                }
                recs = conn.execute("SELECT ts, conv_idx, model_idx, input_tokens, cache_read_tokens, output_tokens, dur_s, kind FROM records ORDER BY seq ASC").fetchall()
                return models, convs, recs
            finally:
                conn.close()

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root, out = self._build_fixture_tree(base)

            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                stats_full = collect.run_collect(root=root, out=out, verbose=False, use_cache=False)
                self.assertFalse(stats_full["unchanged"])
                db_file = out / collect.DB_FILENAME
                self.assertTrue(db_file.is_file())
                self.assertFalse((out / "data.json").exists())
                self.assertFalse((out / "data.js").exists())
                db_mtime_before = db_file.stat().st_mtime_ns
                full_models, by_id, full_recs = read_sqlite_snapshot(db_file)

                self.assertEqual(by_id["conv-preview"]["title"], "静态资源服务部署方案")
                self.assertEqual(by_id["conv-preview"]["ctx_limit"], 256_000)
                self.assertEqual(by_id["conv-preview"]["compactions"], 1)
                self.assertEqual(by_id["conv-cli-merge"]["title"], "Clean Semantic CLI Title")
                self.assertEqual(by_id["conv-cli-merge"]["ctx_limit"], 512_000)
                self.assertEqual(by_id["conv-cli-merge"]["compactions"], 0)
                self.assertEqual(by_id["conv-swarm-root"]["title"], "物理仿真实验平台")
                self.assertEqual(by_id["conv-swarm-root"]["ctx_limit"], 0)
                self.assertEqual(by_id["conv-swarm-root"]["compactions"], 0)
                self.assertEqual(by_id["conv-worker"]["title"], "物理仿真实验平台 · ui-renderer")
                self.assertEqual(by_id["conv-worker"]["workspace"], "demo-workspace")
                self.assertIn("conv-dup", by_id)
                self.assertIn("my-wallet", by_id)

                cache_doc = collect.load_collect_cache_doc(out / collect.CACHE_FILENAME, root, True)
                self.assertTrue(cache_doc.valid)
                self.assertEqual(cache_doc.entries["conv-preview"]["ctx_limit"], 256_000)
                self.assertEqual(cache_doc.entries["conv-preview"]["compactions"], 1)
                self.assertNotIn("step_models", cache_doc.entries["conv-preview"])
                self.assertIn("models", cache_doc.entries["conv-preview"])

                self.assertEqual(
                    set(full_models),
                    {
                        "Gemini 3.8 Flash (Low)",
                        "Gemini 4 Hydrogen (Low)",
                        "Gemini Flash Worker",
                        "Gemini 4 Carbon (Low)",
                        "GPT-OSS 120B (Medium)",
                    },
                )
                self.assertEqual(stats_full["cache_hits"], 0)
                self.assertGreater(stats_full["cache_misses"], 0)

                stats_inc = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertTrue(stats_inc["unchanged"])
                self.assertEqual(db_file.stat().st_mtime_ns, db_mtime_before)
                inc_models, inc_by_id, inc_recs = read_sqlite_snapshot(db_file)
                self.assertEqual(stats_inc["cache_misses"], 0)
                self.assertEqual(stats_inc["cache_hits"], stats_full["cache_misses"])
                self.assertEqual(inc_models, full_models)
                self.assertEqual(inc_by_id, by_id)
                self.assertEqual(inc_recs, full_recs)

                swarm_file = root / "brain" / "conv-swarm-root" / ".system_generated" / "swarm" / "members.json"
                swarm_file.write_text(
                    json.dumps({"title": "新版布料实验室", "members": []}, ensure_ascii=False),
                    encoding="utf-8",
                )
                stats_title = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertFalse(stats_title["unchanged"])
                _, by_id_updated, _ = read_sqlite_snapshot(db_file)
                self.assertEqual(stats_title["cache_misses"], 0)
                self.assertEqual(by_id_updated["conv-worker"]["title"], "新版布料实验室 · ui-renderer")

                create_conv_db(
                    root / "conversations" / "my-wallet.db",
                    gen_blobs=[
                        build_gen_blob(model_enum=342, mid="gpt-oss-120b-medium", lbl="GPT-OSS 120B (Medium)", emb_ts=1795000300, inp=2000),
                        build_gen_blob(model_enum=1534, mid="gemini-4-neon", lbl="Gemini 4 Neon (Low)", emb_ts=1795000400, inp=3000),
                    ],
                )
                stats_mod = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertFalse(stats_mod["unchanged"])
                self.assertEqual(stats_mod["cache_misses"], 1)
                mod_models, _, _ = read_sqlite_snapshot(db_file)
                self.assertIn("Gemini 4 Neon (Low)", mod_models)

                (root / "conversations" / "my-wallet.db").unlink()
                stats_del = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertFalse(stats_del["unchanged"])
                self.assertEqual(stats_del["cache_misses"], 0)
                _, del_by_id, _ = read_sqlite_snapshot(db_file)
                self.assertNotIn("my-wallet", del_by_id)

                wal_file = root / "conversations" / "conv-preview.db-wal"
                wal_file.write_bytes(b"")
                stats_zero_wal = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertEqual(stats_zero_wal["cache_misses"], 0)
                self.assertTrue(stats_zero_wal["unchanged"])
                wal_file.write_bytes(b"nonempty-wal-change")
                stats_nonempty_wal = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertEqual(stats_nonempty_wal["cache_misses"], 1)
                self.assertFalse(stats_nonempty_wal["unchanged"])

    def test_failed_db_is_never_cached(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            create_conv_db(
                root / "conversations" / "conv-lock.db",
                gen_blobs=[build_gen_blob(emb_ts=1795000500)],
            )

            with mock.patch(
                "collector.sources.collect_native_db_raw",
                return_value=(False, [], 0, None, {}, 0, False, 0, 0),
            ):
                collect.run_collect(root=root, out=out, verbose=False, use_cache=True)

            cache_data = collect.load_collect_cache_doc(out / collect.CACHE_FILENAME, root, False)
            self.assertNotIn("conv-lock", cache_data.entries)

            stats = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
            self.assertEqual(stats["conversations"], 1)
            self.assertEqual(stats["cache_misses"], 1)
