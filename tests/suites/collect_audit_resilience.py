"""Audit regression tests: mid-scan I/O recovery, SQLite-only mode, streaming hash, and INT64 clamp."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import collect  # noqa: E402


class AuditResilienceAndOfflineModeTests(unittest.TestCase):
    def test_checkpoint_scan_logs_error_and_preserves_already_scanned_records(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tr = Path(tmp) / "transcript.jsonl"
            line1 = (
                json.dumps({
                    "type": "CHECKPOINT",
                    "step_index": 50,
                    "created_at": "2026-11-20T11:00:00Z",
                    "input_tokens": 50000,
                    "cache_read_tokens": 0,
                    "output_tokens": 1000,
                })
                + "\n"
            ).encode("utf-8")
            tr.write_bytes(line1)

            class FlakyReader:
                def __enter__(self) -> FlakyReader:
                    self._i = 0
                    return self

                def __exit__(self, *args: object) -> None:
                    pass

                def __iter__(self) -> FlakyReader:
                    return self

                def __next__(self) -> bytes:
                    if self._i == 0:
                        self._i += 1
                        return line1
                    raise OSError("simulated mid-read I/O error")

            with (
                mock.patch("collector.transcript_scan._file_contains_token_bytes", return_value=True),
                mock.patch("builtins.open", return_value=FlakyReader()),
                mock.patch("collector.transcript_scan.log_stderr") as mock_log,
            ):
                recs, _fu, counts_by_step, _no_step = collect._scan_transcript_checkpoints_and_user_full(tr)
            self.assertEqual(len(recs), 1)
            self.assertEqual(counts_by_step.get(50), 1)
            self.assertGreaterEqual(mock_log.call_count, 1)

    def test_run_collect_write_offline_false_skips_json_js_and_recovers_when_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            out = Path(tmp) / "out"
            brain = root / "brain" / "conv-offline-test" / ".system_generated" / "logs"
            brain.mkdir(parents=True)
            (brain / "transcript.jsonl").write_text(
                json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "created_at": "2026-12-01T10:00:00Z",
                    "model": "gemini-4-neon-high",
                    "input_tokens": 1200,
                    "cache_read_tokens": 300,
                    "output_tokens": 250,
                })
                + "\n",
                encoding="utf-8",
            )

            st1 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
            self.assertFalse(st1["unchanged"])
            self.assertTrue((out / "dashboard.sqlite").is_file())
            self.assertFalse((out / "data.json").exists())
            self.assertFalse((out / "data.js").exists())

            st2 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
            self.assertTrue(st2["unchanged"])
            self.assertFalse((out / "data.json").exists())
            self.assertFalse((out / "data.js").exists())

    def test_transient_transcript_and_swarm_errors_streaming_hash_and_int64_clamp(self) -> None:
        from collector import db as cdb
        from collector import discovery as cdisc
        from collector import sources as csources
        from collector import transcript_scan as ctscan

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            tr = troot / "transcript.jsonl"
            tr.write_text('{"type":"USER_INPUT","content":"hello"}\n', encoding="utf-8")
            with mock.patch("collector.transcript_scan._file_contains_token_bytes", side_effect=PermissionError("locked")):
                _recs, _fu, _cbs, _ns, tr_ok = ctscan._scan_transcript_checkpoints_and_user_status(
                    tr, need_first_user=True
                )
            self.assertFalse(tr_ok)

            mem_dir = troot / "brain" / "conv-swarm" / ".system_generated" / "swarm"
            mem_dir.mkdir(parents=True)
            mem_file = mem_dir / "members.json"
            mem_file.write_text('{"title": "Swarm Alpha"}', encoding="utf-8")
            swarm_out: dict[str, list[object]] = {}
            with mock.patch.object(Path, "read_text", side_effect=PermissionError("av lock")):
                art_fail = cdisc.discover_brain_artifacts(troot, False, swarm_cache_out=swarm_out)
            self.assertTrue(art_fail.swarm_read_failed)
            self.assertEqual(art_fail.swarm_titles, {})
            self.assertEqual(swarm_out, {})

            swarm_out_ok: dict[str, list[object]] = {}
            art_ok = cdisc.discover_brain_artifacts(troot, False, swarm_cache_out=swarm_out_ok)
            self.assertFalse(art_ok.swarm_read_failed)
            self.assertEqual(art_ok.swarm_titles.get("conv-swarm"), "Swarm Alpha")
            self.assertEqual(len(swarm_out_ok), 1)

            tr_quote = troot / "quote-transcript.jsonl"
            tr_quote.write_text(
                json.dumps({"type": "USER_INPUT", "content": "Human root prompt"}) + "\n",
                encoding="utf-8",
            )
            ext = csources._extract_single_conversation(
                "conv-quote",
                [],
                tr_quote,
                need_first_user=True,
                fallback_meta_ts=0,
                max_valid_ts=collect.max_valid_epoch_sec(),
            )
            self.assertEqual(ext.source_kind, "empty")
            self.assertEqual(ext.user_msgs, 1)
            self.assertEqual(ext.first_user_content, "Human root prompt")

            big_payload = {
                "generated_at": "2026-12-01T00:00:00Z",
                "root": str(troot),
                "models": ["Gemini 4 Neon (High)"],
                "tools": [],
                "conversations": [{"id": "c1", "title": "t1", "workspace": "ws", "first_ts": 1796000000, "last_ts": 1796000000}],
                "records": [[1796000000 + i, 0, 0, 100, 50, 20, 1.0, 0] for i in range(5000)],
                "tool_calls": [],
            }
            raw_json = json.dumps(big_payload, ensure_ascii=False, separators=(",", ":"))
            self.assertEqual(
                cdb.compute_data_version(big_payload, raw_json=None),
                cdb.compute_data_version(big_payload, raw_json=raw_json),
            )

            huge = (1 << 62) + 12345
            overflow_payload = {
                "generated_at": "2026-12-01T00:00:00Z",
                "root": str(troot),
                "models": ["Gemini 4 Neon (High)"],
                "tools": ["read_file"],
                "conversations": [{"id": "c1", "title": "t1", "workspace": "ws", "user_msgs": huge}],
                "records": [
                    [1796000000, 0, 0, huge, huge, huge, 1.0, 0],
                    [1796000010, 0, 0, huge, huge, huge, 1.0, 1],
                ],
                "tool_calls": [[1796000000, 0, 0, 0, 0.5, 0, huge, huge, huge]],
            }
            out_db = troot / "overflow.sqlite"
            ver = cdb.build_dashboard_sqlite(out_db, overflow_payload)
            self.assertEqual(len(ver), 24)
