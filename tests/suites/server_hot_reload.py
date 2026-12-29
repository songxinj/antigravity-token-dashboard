"""Integration tests for isolated collector hot-reload, syntax rollback, RWLock concurrency, and live sync metadata."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import server
from tests.suites.server_http_security import ServerHttpBase


class ServerHotReloadTests(ServerHttpBase):
    def test_isolated_hot_reload_preserves_live_module_on_syntax_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_collect = Path(tmp) / "collect.py"
            fake_collect.write_text("def run_collect(**kw):\n    return {'v': 1}\n", encoding="utf-8")

            orig_path = server.COLLECT_PATH
            orig_mod = server._COLLECT_MODULE
            orig_sig = server._COLLECT_STAT_SIG
            try:
                server.COLLECT_PATH = fake_collect
                server._COLLECT_STAT_SIG = None
                with server.SYNC_LOCK:
                    fn1 = server._get_run_collect()
                    self.assertEqual(fn1()["v"], 1)
                    good_mod = server._COLLECT_MODULE

                    fake_collect.write_text("def run_collect(:\n    broken syntax\n", encoding="utf-8")
                    os.utime(fake_collect, ns=(time.time_ns() + 1_000_000_000, time.time_ns() + 1_000_000_000))
                    with self.assertRaises(SyntaxError):
                        server._get_run_collect()
                    self.assertIs(server._COLLECT_MODULE, good_mod)
                    self.assertEqual(server._COLLECT_MODULE.run_collect()["v"], 1)

                    fake_collect.write_text("def run_collect(**kw):\n    return {'v': 2, 'ok': True}\n", encoding="utf-8")
                    os.utime(fake_collect, ns=(time.time_ns() + 2_000_000_000, time.time_ns() + 2_000_000_000))
                    fn2 = server._get_run_collect()
                    self.assertEqual(fn2()["v"], 2)
            finally:
                server.COLLECT_PATH = orig_path
                server._COLLECT_MODULE = orig_mod
                server._COLLECT_STAT_SIG = orig_sig

    def test_modular_collector_package_hot_reload_and_syntax_rollback(self) -> None:
        """Hot-reloader watches collector/*.py and rolls back cleanly on submodule SyntaxError."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = root / "collector"
            pkg.mkdir()
            (pkg / "__init__.py").write_text("from collector.pipeline import run_collect\n", encoding="utf-8")
            (pkg / "models.py").write_text("VER = 1\n", encoding="utf-8")
            (pkg / "pipeline.py").write_text(
                "from collector.models import VER\ndef run_collect(**kw):\n    return {'v': VER}\n",
                encoding="utf-8",
            )
            fake_collect = root / "collect.py"
            fake_collect.write_text("from collector import run_collect\n", encoding="utf-8")

            orig_path = server.COLLECT_PATH
            orig_mod = server._COLLECT_MODULE
            orig_sig = server._COLLECT_STAT_SIG
            saved_sys_mods = {
                k: v for k, v in sys.modules.items() if k == "collector" or k.startswith("collector.")
            }
            try:
                server.COLLECT_PATH = fake_collect
                server._COLLECT_STAT_SIG = None
                with server.SYNC_LOCK:
                    fn1 = server._get_run_collect()
                    self.assertEqual(fn1()["v"], 1)

                    (pkg / "models.py").write_text("VER = 2\n", encoding="utf-8")
                    t1 = time.time_ns() + 1_000_000_000
                    os.utime(pkg / "models.py", ns=(t1, t1))
                    fn2 = server._get_run_collect()
                    self.assertEqual(fn2()["v"], 2)
                    live_mod = server._COLLECT_MODULE

                    (pkg / "models.py").write_text("VER = (\n", encoding="utf-8")
                    t2 = time.time_ns() + 2_000_000_000
                    os.utime(pkg / "models.py", ns=(t2, t2))
                    with self.assertRaises(SyntaxError):
                        server._get_run_collect()
                    self.assertIs(server._COLLECT_MODULE, live_mod)
                    self.assertEqual(server._COLLECT_MODULE.run_collect()["v"], 2)

                    (pkg / "models.py").write_text("VER = 3\n", encoding="utf-8")
                    t3 = time.time_ns() + 3_000_000_000
                    os.utime(pkg / "models.py", ns=(t3, t3))
                    fn3 = server._get_run_collect()
                    self.assertEqual(fn3()["v"], 3)
            finally:
                server.COLLECT_PATH = orig_path
                server._COLLECT_MODULE = orig_mod
                server._COLLECT_STAT_SIG = orig_sig
                for k in list(sys.modules.keys()):
                    if k == "collector" or k.startswith("collector."):
                        sys.modules.pop(k, None)
                sys.modules.update(saved_sys_mods)

    def test_hot_reload_concurrency_and_etag_invalidation(self) -> None:
        """Concurrent GET requests never see half-cleared sys.modules during hot reload, and ETag invalidates immediately."""
        from collector.db import DB_FILENAME, build_dashboard_sqlite

        db_path = self.out_dir / DB_FILENAME
        build_dashboard_sqlite(
            db_path,
            {
                "generated_at": "2026-11-27T12:00:00+08:00",
                "root": "C:/test",
                "models": ["M0"],
                "conversations": [{"id": "c0", "title": "T", "workspace": "ws"}],
                "records": [[1795752000, 0, 0, 1000, 2000, 300, 2.0, 0]],
            },
        )
        server.API_RESPONSE_CACHE.clear()

        st1, h1, _ = self._req("GET", "/api/meta")
        self.assertEqual(st1, 200)
        etag1 = h1.get("etag") or ""
        self.assertTrue(etag1)
        st304, _, _ = self._req("GET", "/api/meta", headers={"If-None-Match": etag1})
        self.assertEqual(st304, 304)

        orig_sig = server._COLLECT_STAT_SIG
        try:
            with server.sup.MODULE_RWLOCK.write():
                server._COLLECT_STAT_SIG = (("collect.py", 123456789, 999),)
                server.API_RESPONSE_CACHE.clear()
            st2, h2, _ = self._req("GET", "/api/meta", headers={"If-None-Match": etag1})
            self.assertEqual(st2, 200)
            self.assertNotEqual(h2.get("etag"), etag1)
        finally:
            with server.sup.MODULE_RWLOCK.write():
                server._COLLECT_STAT_SIG = orig_sig
                server.API_RESPONSE_CACHE.clear()

        errors: list[BaseException] = []
        stop_ev = threading.Event()

        def reader_loop() -> None:
            while not stop_ev.is_set():
                try:
                    st_r, _, _ = self._req("GET", "/api/meta")
                    if st_r != 200:
                        errors.append(AssertionError(f"unexpected status {st_r}"))
                except BaseException as exc:
                    errors.append(exc)

        readers = [threading.Thread(target=reader_loop, daemon=True) for _ in range(4)]
        for t in readers:
            t.start()
        try:
            for _ in range(10):
                with server.sup.MODULE_RWLOCK.write():
                    saved = sys.modules.pop("collector.query_meta", None)
                    time.sleep(0.002)
                    if saved is not None:
                        sys.modules["collector.query_meta"] = saved
                time.sleep(0.002)
        finally:
            stop_ev.set()
            for t in readers:
                t.join(timeout=3)
        self.assertEqual(errors, [])

    def test_live_last_sync_ms_in_meta_and_sync_including_unchanged(self) -> None:
        """POST /api/sync (even unchanged: true) returns elapsed_ms + data_version and updates /api/meta last_sync_ms."""
        from collector.db import DB_FILENAME, build_dashboard_sqlite

        db_path = self.out_dir / DB_FILENAME
        ver = build_dashboard_sqlite(
            db_path,
            {
                "generated_at": "2026-11-27T12:00:00+08:00",
                "root": "C:/test",
                "models": ["M0"],
                "conversations": [{"id": "c0", "title": "T", "workspace": "ws"}],
                "records": [[1795752000, 0, 0, 1000, 2000, 300, 2.0, 0]],
                "summary": {"collect_elapsed_ms": 145},
            },
        )
        server.API_RESPONSE_CACHE.clear()

        st0, h0, raw0 = self._req("GET", "/api/meta")
        self.assertEqual(st0, 200)
        self.assertEqual(json.loads(raw0.decode("utf-8"))["last_sync_ms"], 145)
        etag0 = h0.get("etag") or ""

        def fake_unchanged_sync(**_kw):
            return {
                "generated_at": "2026-11-27T12:00:00+08:00",
                "conversations": 1,
                "records": 1,
                "total": 3300,
                "cache_hits": 1,
                "cache_misses": 0,
                "elapsed_ms": 23,
                "unchanged": True,
            }

        with mock.patch("server._get_run_collect", return_value=fake_unchanged_sync):
            st_s, _, raw_s = self._req("POST", "/api/sync", headers={"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(st_s, 200)
        sync_data = json.loads(raw_s.decode("utf-8"))
        self.assertTrue(sync_data["unchanged"])
        self.assertEqual(sync_data["elapsed_ms"], 23)
        self.assertEqual(sync_data["data_version"], ver)

        st1, h1, raw1 = self._req("GET", "/api/meta", headers={"If-None-Match": etag0})
        self.assertEqual(st1, 200)
        self.assertNotEqual(h1.get("etag"), etag0)
        self.assertEqual(json.loads(raw1.decode("utf-8"))["last_sync_ms"], 23)

    def test_runtime_hot_reload_clears_api_cache_outside_module_rwlock(self) -> None:
        """CollectRuntime.get_run_collect must call API_RESPONSE_CACHE.clear() after releasing MODULE_RWLOCK.write()."""
        from server_core import runtime as sruntime

        with tempfile.TemporaryDirectory() as tmp:
            fake_collect = Path(tmp) / "collect.py"
            fake_collect.write_text("def run_collect(**kw):\n    return {'v': 1}\n", encoding="utf-8")
            initial_mod = mock.MagicMock()
            rt = sruntime.CollectRuntime(
                base_dir=Path(tmp),
                collect_path=fake_collect,
                initial_module=initial_mod,
            )
            rt.collect_stat_sig = None

            lock_states: list[tuple[bool, int | None]] = []
            orig_clear = sruntime.API_RESPONSE_CACHE.clear

            def spy_clear() -> None:
                lock_states.append((sruntime.MODULE_RWLOCK._writer_active, sruntime.MODULE_RWLOCK._writer_thread))
                # Another thread can acquire the read lock while cache clear runs (no lock nesting).
                reader_ok = threading.Event()

                def _probe_reader() -> None:
                    with sruntime.MODULE_RWLOCK.read():
                        reader_ok.set()

                t = threading.Thread(target=_probe_reader)
                t.start()
                t.join(timeout=2.0)
                self.assertTrue(reader_ok.is_set(), "MODULE_RWLOCK must not be write-locked during cache clear")
                orig_clear()

            with mock.patch.object(sruntime.API_RESPONSE_CACHE, "clear", side_effect=spy_clear):
                with rt.sync_lock:
                    fn = rt.get_run_collect()
            self.assertEqual(fn()["v"], 1)
            self.assertEqual(lock_states, [(False, None)])
