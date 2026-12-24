"""Regression tests for collector.core.sqlite_io safety, retry/fallback ordering, and WAL staging."""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from collector.core import sqlite_io, sqlite_wal_stage
from collector.core.constants import DB_SCHEMA_VERSION


def _create_uncheckpointed_wal_pair(base_dir: Path, name: str = "conv_wal.db") -> Path:
    """Create a `.db` + non-empty `.db-wal` pair isolated from its live writer."""
    src_dir = base_dir / "writer_src"
    out_dir = base_dir / "ro_target"
    src_dir.mkdir(exist_ok=True)
    out_dir.mkdir(exist_ok=True)

    live_db = src_dir / name
    writer = sqlite3.connect(str(live_db))
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE steps (idx INT, val TEXT)")
        writer.execute("INSERT INTO steps VALUES (1, 'wal_row')")
        writer.commit()
        shutil.copyfile(live_db, out_dir / name)
        shutil.copyfile(f"{live_db}-wal", out_dir / f"{name}-wal")
    finally:
        writer.close()
    return out_dir / name


def _win_oserror(code: int, msg: str) -> OSError:
    err = OSError(msg)
    err.winerror = code  # type: ignore[attr-defined]
    return err


def _create_meta_db(db_path: Path, rows: list[tuple[str, str]]) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        conn.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", rows)
        conn.commit()
    finally:
        conn.close()


class SqliteIoSafetyTests(unittest.TestCase):
    def test_stage_wal_propagates_keyboard_interrupt_and_cleans_temp_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ro_db = _create_uncheckpointed_wal_pair(Path(tmp))
            created_dirs: list[str] = []
            real_mkdtemp = tempfile.mkdtemp

            def track_mkdtemp(*args: object, **kwargs: object) -> str:
                tdir = real_mkdtemp(*args, **kwargs)
                created_dirs.append(tdir)
                return tdir

            with (
                mock.patch.object(sqlite_wal_stage.tempfile, "mkdtemp", side_effect=track_mkdtemp),
                mock.patch.object(sqlite_io.shutil, "copyfile", side_effect=KeyboardInterrupt("abort")),
            ):
                with self.assertRaises(KeyboardInterrupt):
                    sqlite_io._try_stage_wal_ro_copy(ro_db.resolve(), timeout=2.0, pragmas=(), probe_sql=None)

            self.assertEqual(len(created_dirs), 1)
            self.assertFalse(os.path.exists(created_dirs[0]))

    def test_run_sqlite_ro_defers_immutable_until_final_retry_on_transient_errors(self) -> None:
        seen_imm: list[bool] = []
        sleeps: list[float] = []

        def flaky_open(_path: Path, **kwargs: object) -> sqlite3.Connection:
            seen_imm.append(bool(kwargs["allow_immutable"]))
            if len(seen_imm) < 3:
                raise sqlite3.OperationalError("unable to open database file")
            return sqlite3.connect(":memory:")

        ok, val, exc = sqlite_io.run_sqlite_ro_with_retry(
            Path("dummy.db"),
            lambda conn: conn.execute("SELECT 42").fetchone()[0],
            open_fn=flaky_open,
            max_attempts=3,
            base_delay=0.05,
            sleep_fn=sleeps.append,
        )
        self.assertTrue(ok)
        self.assertEqual(val, 42)
        self.assertIsNone(exc)
        self.assertEqual(seen_imm, [False, False, True])
        self.assertEqual(sleeps, [0.05, 0.10])

    def test_run_sqlite_ro_falls_back_immediately_on_non_transient_readonly_error(self) -> None:
        seen_imm: list[bool] = []
        sleeps: list[float] = []

        def readonly_open(_path: Path, **kwargs: object) -> sqlite3.Connection:
            allow_imm = bool(kwargs["allow_immutable"])
            seen_imm.append(allow_imm)
            if not allow_imm:
                raise sqlite3.OperationalError("attempt to write a readonly database")
            return sqlite3.connect(":memory:")

        ok, val, exc = sqlite_io.run_sqlite_ro_with_retry(
            Path("ro.db"),
            lambda conn: conn.execute("SELECT 7").fetchone()[0],
            open_fn=readonly_open,
            max_attempts=3,
            base_delay=0.05,
            sleep_fn=sleeps.append,
        )
        self.assertTrue(ok)
        self.assertEqual(val, 7)
        self.assertIsNone(exc)
        self.assertEqual(seen_imm, [False, True])
        self.assertEqual(sleeps, [])

        # Non-transient non-immutable errors (e.g. FileNotFoundError) must fail immediately without fallback.
        missing_calls: list[bool] = []

        def missing_open(_path: Path, **kwargs: object) -> sqlite3.Connection:
            missing_calls.append(bool(kwargs["allow_immutable"]))
            raise FileNotFoundError("no such db")

        ok2, val2, exc2 = sqlite_io.run_sqlite_ro_with_retry(
            Path("absent.db"), lambda _c: 1, open_fn=missing_open, max_attempts=3, sleep_fn=sleeps.append
        )
        self.assertFalse(ok2)
        self.assertIsNone(val2)
        self.assertIsInstance(exc2, FileNotFoundError)
        self.assertEqual(missing_calls, [False])
        self.assertEqual(sleeps, [])

    def test_stage_wal_rejects_torn_wal_snapshot_modified_mid_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Resolve upfront so Windows 8.3 short paths (e.g. RUNNER~1) and macOS /var symlinks match `src`.
            ro_db = _create_uncheckpointed_wal_pair(Path(tmp)).resolve()
            wal_path = Path(f"{ro_db}-wal")
            created_dirs: list[str] = []
            mutated = {"count": 0}
            real_mkdtemp = tempfile.mkdtemp
            real_copyfile = shutil.copyfile

            def track_mkdtemp(*args: object, **kwargs: object) -> str:
                tdir = real_mkdtemp(*args, **kwargs)
                created_dirs.append(tdir)
                return tdir

            def tearing_copyfile(src: object, dst: object) -> object:
                res = real_copyfile(src, dst)
                if Path(str(src)).resolve() == ro_db:
                    with open(wal_path, "ab") as fh:
                        fh.write(b"\x00" * 64)
                    mutated["count"] += 1
                return res

            with (
                mock.patch.object(sqlite_wal_stage.tempfile, "mkdtemp", side_effect=track_mkdtemp),
                mock.patch.object(sqlite_io.shutil, "copyfile", side_effect=tearing_copyfile),
            ):
                conn = sqlite_io._try_stage_wal_ro_copy(ro_db, timeout=2.0, pragmas=(), probe_sql=None)

            self.assertEqual(mutated["count"], 1)
            self.assertIsNone(conn)
            self.assertEqual(len(created_dirs), 1)
            self.assertFalse(os.path.exists(created_dirs[0]))

    def test_custom_connect_fn_never_bypasses_and_close_survives_cleared_shutil(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ro_db = _create_uncheckpointed_wal_pair(Path(tmp))
            created_dirs: list[str] = []
            real_mkdtemp = tempfile.mkdtemp
            called_uris: list[str] = []

            def track_mkdtemp(*args: object, **kwargs: object) -> str:
                tdir = real_mkdtemp(*args, **kwargs)
                created_dirs.append(tdir)
                return tdir

            def deny_all(database: str, *_a: object, **_kw: object) -> sqlite3.Connection:
                called_uris.append(database)
                raise sqlite3.OperationalError("unable to open database file")

            def no_factory_connect(database: str, *, uri: bool = True, timeout: float = 2.0) -> sqlite3.Connection:
                del database, uri, timeout
                raise sqlite3.OperationalError("unable to open database file")

            # Custom connect_fn must intercept every open (0 bypasses to sqlite3.connect) and leave 0 temp dirs.
            with (
                mock.patch.object(sqlite_wal_stage.tempfile, "mkdtemp", side_effect=track_mkdtemp),
                mock.patch("sqlite3.connect", side_effect=AssertionError("must not bypass connect_fn")),
            ):
                with self.assertRaises(sqlite3.OperationalError):
                    sqlite_io.connect_sqlite_ro_with_retry(ro_db, max_attempts=1, connect_fn=deny_all)
                with self.assertRaises(sqlite3.OperationalError):
                    sqlite_io.connect_sqlite_ro_with_retry(ro_db, max_attempts=1, connect_fn=no_factory_connect)

            self.assertEqual(len(called_uris), 2)
            self.assertTrue(all(not os.path.exists(d) for d in created_dirs))

            # _TempWalRoConnection.close() must still remove tdir even when module shutil globals are None.
            staged_conn = sqlite_io._try_stage_wal_ro_copy(ro_db.resolve(), timeout=2.0, pragmas=(), probe_sql=None)
            self.assertIsNotNone(staged_conn)
            staged_dir = getattr(staged_conn, "_temp_wal_dir", None)
            self.assertTrue(staged_dir and os.path.isdir(staged_dir))
            with (
                mock.patch.object(sqlite_io, "shutil", None),
                mock.patch.object(sqlite_wal_stage, "shutil", None),
            ):
                sqlite_io.close_sqlite_quietly(staged_conn)
            self.assertFalse(os.path.exists(str(staged_dir)))

    def test_replace_file_with_retry_backoff_and_fail_fast(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src, dst = base / "src.tmp", base / "dst.db"
            src.write_bytes(b"new-payload")
            dst.write_bytes(b"old-payload")

            real_replace = os.replace
            calls = {"n": 0}
            sleeps: list[float] = []

            def flaky_replace(s: Path, d: Path) -> None:
                calls["n"] += 1
                if calls["n"] == 1:
                    raise PermissionError("access denied")
                if calls["n"] == 2:
                    raise _win_oserror(32, "sharing violation")
                real_replace(s, d)

            with mock.patch.object(sqlite_io.os, "replace", side_effect=flaky_replace):
                sqlite_io.replace_file_with_retry(src, dst, max_attempts=5, sleep_fn=sleeps.append)
            self.assertEqual(dst.read_bytes(), b"new-payload")
            self.assertEqual(len(sleeps), 2)

            non_transient_sleeps: list[float] = []
            with mock.patch.object(sqlite_io.os, "replace", side_effect=_win_oserror(2, "missing")):
                with self.assertRaises(OSError):
                    sqlite_io.replace_file_with_retry(src, dst, max_attempts=5, sleep_fn=non_transient_sleeps.append)
            self.assertEqual(non_transient_sleeps, [])

    def test_dashboard_meta_quick_and_freshness_states(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            missing_db = base / "missing.sqlite"
            self.assertIsNone(sqlite_io.read_dashboard_meta_quick(missing_db))
            self.assertFalse(sqlite_io.is_dashboard_sqlite_fresh(missing_db))

            corrupt_db = base / "corrupt.sqlite"
            corrupt_db.write_bytes(b"not-a-valid-sqlite-header")
            self.assertIsNone(sqlite_io.read_dashboard_meta_quick(corrupt_db))
            self.assertFalse(sqlite_io.is_dashboard_sqlite_fresh(corrupt_db))

            valid_db = base / "valid.sqlite"
            _create_meta_db(valid_db, [("schema_version", str(DB_SCHEMA_VERSION)), ("data_version", "ver-abc")])
            self.assertEqual(
                sqlite_io.read_dashboard_meta_quick(valid_db),
                {"schema_version": str(DB_SCHEMA_VERSION), "data_version": "ver-abc"},
            )
            self.assertTrue(sqlite_io.is_dashboard_sqlite_fresh(valid_db))
            self.assertTrue(sqlite_io.is_dashboard_sqlite_fresh(valid_db, "ver-abc"))
            self.assertFalse(sqlite_io.is_dashboard_sqlite_fresh(valid_db, "ver-other"))

            old_schema_db = base / "old_schema.sqlite"
            _create_meta_db(old_schema_db, [("schema_version", "1"), ("data_version", "ver-abc")])
            self.assertFalse(sqlite_io.is_dashboard_sqlite_fresh(old_schema_db))
