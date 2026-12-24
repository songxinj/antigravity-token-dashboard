"""Atomic snapshot publication, rollback recovery, and concurrent collection tests."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from unittest import mock

import tests.helpers  # noqa: F401
import collect  # noqa: E402
from tests.helpers.collect_fixtures import (  # noqa: E402
    build_gen_blob,
    create_conv_db,
    create_summaries_db,
)


class CollectionSnapshotTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.root = base / "source"
        self.out = base / "out"
        self.conv = self.root / "conversations" / "c1.db"
        self.ts = 1795000000
        create_conv_db(self.conv, gen_blobs=[build_gen_blob(emb_ts=self.ts)])

    def collect(self, *, use_cache: bool = True) -> dict:
        return collect.run_collect(self.root, self.out, verbose=False, use_cache=use_cache)

    def update_conversation(self, ts: int | None) -> None:
        with closing(sqlite3.connect(self.conv)) as conn, conn:
            conn.execute("UPDATE gen_metadata SET data=?", (build_gen_blob(emb_ts=ts),))

    def snapshot(self) -> dict[str, bytes]:
        from collector.cache import CACHE_DB_FILENAME

        names = (collect.DB_FILENAME, CACHE_DB_FILENAME)
        return {name: (self.out / name).read_bytes() for name in names}

    def db_timestamp(self) -> int:
        with closing(sqlite3.connect(self.out / collect.DB_FILENAME)) as conn:
            row = conn.execute("SELECT ts FROM records ORDER BY ts ASC LIMIT 1").fetchone()
            return int(row[0]) if row else -1

    def db_record_count(self) -> int:
        with closing(sqlite3.connect(self.out / collect.DB_FILENAME)) as conn:
            return int(conn.execute("SELECT COUNT(*) FROM records").fetchone()[0])

    def test_source_scan_errors_leave_complete_snapshot(self) -> None:
        self.collect()
        previous = self.snapshot()
        real_scandir = os.scandir
        for error_type in (PermissionError, NotADirectoryError):
            for dirname in ("conversations", "brain"):
                def scan(path):
                    if path == self.root / dirname:
                        raise error_type(os.fspath(path))
                    return real_scandir(path)

                with self.subTest(dirname=dirname, error=error_type.__name__):
                    with mock.patch("collector.discovery.os.scandir", side_effect=scan):
                        with self.assertRaises(error_type):
                            self.collect()
                    self.assertEqual(self.snapshot(), previous)
        with self.assertRaises(NotADirectoryError):
            collect.run_collect(self.conv, self.out, verbose=False)
        self.assertEqual(self.snapshot(), previous)
        self.assertTrue(self.collect()["unchanged"])

    def test_sqlite_build_and_mid_publish_errors_leave_complete_snapshot(self) -> None:
        self.collect()
        previous = self.snapshot()
        self.update_conversation(self.ts + 3600)

        with mock.patch("collector.pipeline.build_dashboard_sqlite", side_effect=OSError("build failed")):
            with self.assertRaisesRegex(OSError, "build failed"):
                self.collect()
        self.assertEqual(self.snapshot(), previous)

        def replace(src, dst):
            if dst == self.out / collect.DB_FILENAME and src.parent.name == "incoming":
                raise OSError("publish failed")
            collect._replace_with_retry(src, dst)

        with mock.patch("collector.outputs._replace_with_retry", side_effect=replace):
            with self.assertRaisesRegex(OSError, "publish failed"):
                self.collect(use_cache=False)
        self.assertEqual(self.snapshot(), previous)
        self.assertEqual(list(self.out.glob(".collect-*")), [])

        result = self.collect()
        self.assertEqual(self.db_timestamp(), self.ts + 3600)
        self.assertEqual(
            collect.read_dashboard_meta_quick(self.out / collect.DB_FILENAME)["data_version"],
            result["data_version"],
        )

    def test_next_sync_recovers_interrupted_publication_before_scanning(self) -> None:
        self.collect()
        previous = self.snapshot()
        self.update_conversation(self.ts + 3600)

        def replace(src, dst):
            if dst.name == "retired" and src == self.out / ".collect-publish":
                raise KeyboardInterrupt()
            collect._replace_with_retry(src, dst)

        with (
            mock.patch("collector.outputs._replace_with_retry", side_effect=replace),
            mock.patch("collector.outputs._rollback_snapshot", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.collect(use_cache=False)
        self.assertNotEqual(self.snapshot()[collect.DB_FILENAME], previous[collect.DB_FILENAME])

        with mock.patch("collector.pipeline.discover_conversation_db_candidates", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.collect()
        self.assertEqual(self.snapshot(), previous)
        self.assertEqual(list(self.out.glob(".collect-*")), [])

    def test_concurrent_collects_read_sources_in_publication_order(self) -> None:
        first_ready = Event()
        release_first = Event()
        second_started = Event()
        real_build_payload = collect.build_payload
        build_count = 0

        def build(*args, **kwargs):
            nonlocal build_count
            build_count += 1
            first = build_count == 1
            result = real_build_payload(*args, **kwargs)
            if first:
                first_ready.set()
                if not release_first.wait(4):
                    raise TimeoutError("test did not release first collector")
            return result

        def second_collect():
            second_started.set()
            return self.collect(use_cache=False)

        with mock.patch("collector.pipeline.build_payload", side_effect=build):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(self.collect, use_cache=False)
                try:
                    self.assertTrue(first_ready.wait(3))
                    self.update_conversation(self.ts + 3600)
                    second = pool.submit(second_collect)
                    self.assertTrue(second_started.wait(3))
                    with self.assertRaises(FutureTimeoutError):
                        second.result(timeout=0.15)
                    self.assertEqual(build_count, 1)
                finally:
                    release_first.set()
                first.result(timeout=3)
                newest = second.result(timeout=3)

        self.assertEqual(self.db_timestamp(), self.ts + 3600)
        self.assertEqual(
            collect.read_dashboard_meta_quick(self.out / collect.DB_FILENAME)["data_version"],
            newest["data_version"],
        )

    def test_metadata_timestamp_change_invalidates_only_affected_native_cache(self) -> None:
        self.update_conversation(None)
        os.utime(self.conv, (self.ts, self.ts))
        create_conv_db(
            self.root / "conversations" / "c2.db",
            gen_blobs=[build_gen_blob(emb_ts=self.ts + 7200)],
        )
        self.collect()
        self.assertEqual(self.db_timestamp(), self.ts)

        new_ts = self.ts + 3600
        summary_ts = datetime.fromtimestamp(new_ts, tz=timezone.utc).isoformat()
        c2_summary_ts = datetime.fromtimestamp(self.ts + 9000, tz=timezone.utc).isoformat()
        create_summaries_db(
            self.root / "conversation_summaries.db",
            rows=[
                ("c1", "Title", "", summary_ts, "", "", ""),
                ("c2", "Title 2", "", c2_summary_ts, "", "", ""),
            ],
        )
        changed = self.collect()
        self.assertEqual((changed["cache_hits"], changed["cache_misses"]), (1, 1))
        self.assertEqual(self.db_timestamp(), new_ts)
        self.assertTrue(self.collect()["unchanged"])
        self.collect(use_cache=False)
        self.assertEqual(self.db_timestamp(), new_ts)

    def test_new_summary_recovers_records_from_an_empty_cached_conversation(self) -> None:
        self.update_conversation(None)
        os.utime(self.conv, (1, 1))
        self.collect()
        self.assertEqual(self.db_record_count(), 0)
        self.assertTrue(self.collect()["unchanged"])

        new_ts = self.ts + 3600
        summary_ts = datetime.fromtimestamp(new_ts, tz=timezone.utc).isoformat()
        create_summaries_db(
            self.root / "conversation_summaries.db",
            rows=[("c1", "Title", "", summary_ts, "", "", "")],
        )
        updated = self.collect()
        self.assertEqual((updated["cache_hits"], updated["cache_misses"]), (0, 1))
        self.assertEqual(self.db_timestamp(), new_ts)
        self.assertTrue(self.collect()["unchanged"])

    def test_scratch_cleanup_lock_does_not_fail_committed_sync_and_reaps_orphans(self) -> None:
        self.collect()
        self.update_conversation(self.ts + 3600)

        with (
            mock.patch("collector.outputs.shutil.rmtree", side_effect=PermissionError("WinError 32")),
            mock.patch("collector.outputs.time.sleep"),
        ):
            res = self.collect(use_cache=False)
        self.assertEqual(self.db_timestamp(), self.ts + 3600)
        self.assertEqual(
            collect.read_dashboard_meta_quick(self.out / collect.DB_FILENAME)["data_version"],
            res["data_version"],
        )
        leftovers = [p for p in self.out.glob(".collect-*") if p.name != ".collect-publish"]
        self.assertEqual(len(leftovers), 1)

        res2 = self.collect()
        self.assertTrue(res2["unchanged"])
        self.assertEqual(list(self.out.glob(".collect-*")), [])

    def test_discovery_tolerates_transient_wal_lock_and_missing_brain_dirs(self) -> None:
        from collector.cache import LoadedCacheDoc

        self.assertIsNone(LoadedCacheDoc({}, None, None, None).swarm_cache)

        wal = Path(f"{self.conv}-wal")
        wal.write_bytes(b"transient-wal")
        real_stat = os.stat

        def flaky_stat(path, *args, **kwargs):
            if os.fspath(path) == os.fspath(wal):
                raise PermissionError(5, "Access is denied", os.fspath(path))
            return real_stat(path, *args, **kwargs)

        with (
            mock.patch("collector.discovery.os.stat", side_effect=flaky_stat),
            mock.patch("collector.discovery.time.sleep"),
        ):
            cands = collect.discover_conversation_db_candidates(self.root, is_default_root=False)
        self.assertIn("c1", cands)

        artifacts = collect.discover_brain_artifacts(self.root, is_default_root=False)
        self.assertEqual(artifacts.transcript_map, {})

        (self.root / "brain" / "vanishing").mkdir(parents=True)

        class _VanishingEntry:
            name = "vanishing"
            path = str(self.root / "brain" / "vanishing")

            def is_dir(self, *, follow_symlinks: bool = True) -> bool:
                raise FileNotFoundError(self.path)

        class _FakeScandir:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def __iter__(self):
                return iter([_VanishingEntry()])

        with mock.patch("collector.discovery.os.scandir", return_value=_FakeScandir()):
            artifacts2 = collect.discover_brain_artifacts(self.root, is_default_root=False)
        self.assertEqual(artifacts2.transcript_map, {})
