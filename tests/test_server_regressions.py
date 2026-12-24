#!/usr/bin/env python3
"""Round 2 server regression tests: subpackage hot-reload, [M4] SSRF/timeout, [M5] byte LRU/503, [L11/L12] guards."""

from __future__ import annotations

import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import server
from server_core import cache as sc
from server_core import pricing as sp
from server_core import reload as sreload
from server_core import settings as ssettings
from tests.suites.server_http_security import ServerHttpBase


class ServerSubpackageReloadAndLockTests(unittest.TestCase):
    def test_reentrant_read_lock_does_not_self_deadlock_when_writer_waits(self) -> None:
        rw = sreload.ReadWriteLock()
        entered_outer = threading.Event()
        writer_waiting = threading.Event()
        inner_ok = {"ok": False}

        def writer_worker() -> None:
            entered_outer.wait(timeout=2.0)
            writer_waiting.set()
            with rw.write():
                pass

        wt = threading.Thread(target=writer_worker, daemon=True)
        wt.start()
        with rw.read():
            entered_outer.set()
            writer_waiting.wait(timeout=2.0)
            time.sleep(0.02)
            with rw.read():
                inner_ok["ok"] = True
        wt.join(timeout=2.0)
        self.assertTrue(inner_ok["ok"])
        self.assertFalse(wt.is_alive())

    def test_nested_subpackage_hot_reload_ast_toposort_and_full_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = root / "collector"
            (pkg / "core").mkdir(parents=True)
            (pkg / "storage").mkdir(parents=True)

            (pkg / "__init__.py").write_text("from .storage.pipeline import run_collect\n", encoding="utf-8")
            (pkg / "core" / "__init__.py").write_text("from .constants import VER\n", encoding="utf-8")
            (pkg / "core" / "constants.py").write_text("VER = 10\n", encoding="utf-8")
            (pkg / "storage" / "__init__.py").write_text("", encoding="utf-8")
            (pkg / "storage" / "pipeline.py").write_text(
                "from ..core import VER\n"
                "from typing import TYPE_CHECKING\n"
                "if TYPE_CHECKING:\n"
                "    from .nonexistent_cycle import Foo\n"
                "def run_collect(**kw):\n"
                "    return {'v': VER}\n",
                encoding="utf-8",
            )
            fake_collect = root / "collect.py"
            fake_collect.write_text("from collector import run_collect\n", encoding="utf-8")

            orig_path = server.COLLECT_PATH
            orig_mod = server._COLLECT_MODULE
            orig_sig = server._COLLECT_STAT_SIG
            saved_mods = {k: v for k, v in sys.modules.items() if k == "collector" or k.startswith("collector.")}
            try:
                server.COLLECT_PATH = fake_collect
                server._COLLECT_STAT_SIG = None
                with server.SYNC_LOCK:
                    fn1 = server._get_run_collect()
                    self.assertEqual(fn1()["v"], 10)

                    sub_file = pkg / "core" / "constants.py"
                    sub_file.write_text("VER = 20\n", encoding="utf-8")
                    t1 = time.time_ns() + 1_000_000_000
                    os.utime(sub_file, ns=(t1, t1))
                    fn2 = server._get_run_collect()
                    self.assertEqual(fn2()["v"], 20)
                    live_mod = server._COLLECT_MODULE

                    # Runtime error inside nested submodule rolls back ALL collector.* modules cleanly!
                    sub_file.write_text("raise RuntimeError('boom in subpkg')\n", encoding="utf-8")
                    t2 = time.time_ns() + 2_000_000_000
                    os.utime(sub_file, ns=(t2, t2))
                    with self.assertRaises(RuntimeError):
                        server._get_run_collect()
                    self.assertIs(server._COLLECT_MODULE, live_mod)
                    self.assertEqual(sys.modules["collector.core.constants"].VER, 20)
                    self.assertEqual(server._COLLECT_MODULE.run_collect()["v"], 20)
            finally:
                server.COLLECT_PATH = orig_path
                server._COLLECT_MODULE = orig_mod
                server._COLLECT_STAT_SIG = orig_sig
                for k in list(sys.modules.keys()):
                    if k == "collector" or k.startswith("collector."):
                        sys.modules.pop(k, None)
                sys.modules.update(saved_mods)


class PricingSsrfAndTimeoutRegressionTests(unittest.TestCase):
    def test_m4_dns_private_ipv6_mapped_6to4_and_redirect_ssrf_blocked(self) -> None:
        from server_core.pricing import http_client as hc

        for bad_ip in (
            "127.0.0.1",
            "10.0.0.5",
            "172.16.1.1",
            "192.168.1.1",
            "169.254.169.254",
            "::1",
            "::ffff:127.0.0.1",
            "2002:7f00:0001::1",
        ):
            family = socket.AF_INET6 if ":" in bad_ip else socket.AF_INET
            fake_info = [(family, socket.SOCK_STREAM, 6, "", (bad_ip, 443))]
            with mock.patch("socket.getaddrinfo", return_value=fake_info):
                with self.assertRaises(ValueError, msg=f"must block {bad_ip}"):
                    hc.validate_public_https_url("https://evil-rebind.example/api", allow_dns_failure=False)

        handler = hc.SafeHttpsRedirectHandler()
        with self.assertRaises(ValueError):
            handler.redirect_request(
                mock.MagicMock(), None, 302, "Found", {}, "http://openrouter.ai/downgrade"
            )
        private_info = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))]
        with mock.patch("socket.getaddrinfo", return_value=private_info):
            with self.assertRaises(ValueError):
                handler.redirect_request(
                    mock.MagicMock(), None, 302, "Found", {}, "https://rebind-target.example/meta"
                )

    def test_m4_slow_drip_stream_aborts_within_total_wall_clock_budget_and_sanitizes_error(self) -> None:
        class SlowDripStream:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _n: int = -1) -> bytes:
                time.sleep(0.04)
                return b" " * 1024

        def slow_opener(_req, timeout=1.0):
            return SlowDripStream()

        captured = io.StringIO()
        t0 = time.monotonic()
        with mock.patch("sys.stderr", captured):
            res = sp.sync_live_pricing(["Gemini 4 Neon"], opener=slow_opener, total_budget=0.18)
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 1.5, "slow stream must not block beyond wall-clock budget")
        self.assertFalse(res["ok"])
        # Response warnings must be sanitized (no raw internal Python repr/paths leaked)
        joined = json.dumps(res, ensure_ascii=False)
        self.assertNotIn("Traceback", joined)
        self.assertIn("超时", joined)

    def test_m4_pricing_catalog_reloads_on_mtime_change(self) -> None:
        from server_core.pricing import catalog as pcat

        with tempfile.TemporaryDirectory() as tmp:
            cat_js = Path(tmp) / "pricing-catalog.js"
            cat_js.write_text(
                "/*PRICING_CATALOG_JSON_START*/\n"
                '{"openRouterModelsUrl":"https://openrouter.ai/api/v1/models",'
                '"fxSources":[{"name":"TestFX","url":"https://fx.example/v1"}],'
                '"defaultSyncFamilies":["FamA"],'
                '"openRouterRules":[{"all":["fama"],"candidates":["vendor/fam-a-v1"]}]}\n'
                "/*PRICING_CATALOG_JSON_END*/\n",
                encoding="utf-8",
            )
            saved_snap = pcat._CACHED_SNAPSHOT
            try:
                with mock.patch.object(pcat, "CATALOG_PATH", cat_js):
                    pcat._CACHED_SNAPSHOT = None
                    self.assertEqual(pcat.resolve_openrouter_candidates("FamA"), ["vendor/fam-a-v1"])

                    cat_js.write_text(
                        "/*PRICING_CATALOG_JSON_START*/\n"
                        '{"openRouterModelsUrl":"https://openrouter.ai/api/v1/models",'
                        '"fxSources":[{"name":"TestFX","url":"https://fx.example/v1"}],'
                        '"defaultSyncFamilies":["FamA"],'
                        '"openRouterRules":[{"all":["fama"],"candidates":["vendor/fam-a-v2"]}]}\n'
                        "/*PRICING_CATALOG_JSON_END*/\n",
                        encoding="utf-8",
                    )
                    t_next = time.time_ns() + 1_000_000_000
                    os.utime(cat_js, ns=(t_next, t_next))
                    self.assertEqual(pcat.resolve_openrouter_candidates("FamA"), ["vendor/fam-a-v2"])
            finally:
                pcat._CACHED_SNAPSHOT = saved_snap


class ServerCacheLockAndPostGuardTests(ServerHttpBase):
    def test_m5_file_cache_byte_budget_oversize_skip_and_sync_eviction(self) -> None:
        sc.clear_file_cache()
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            p1 = tdir / "a.bin"
            p2 = tdir / "b.bin"
            p3 = tdir / "c.bin"
            p_huge = tdir / "huge.bin"
            p1.write_bytes(b"a" * 600)
            p2.write_bytes(b"b" * 600)
            p3.write_bytes(b"c" * 600)
            p_huge.write_bytes(b"h" * 2000)

            with (
                mock.patch.object(sc, "MAX_SINGLE_FILE_CACHE_BYTES", 1000),
                mock.patch.object(sc, "MAX_TOTAL_FILE_CACHE_BYTES", 1300),
            ):
                sc.get_cached_file(p_huge, "application/octet-stream")
                self.assertNotIn(p_huge.resolve(), sc._FILE_CACHE)

                sc.get_cached_file(p1, "application/octet-stream")
                sc.get_cached_file(p2, "application/octet-stream")
                self.assertEqual(len(sc._FILE_CACHE), 2)
                sc.get_cached_file(p3, "application/octet-stream")
                self.assertLessEqual(sc._FILE_CACHE_TOTAL_BYTES, 1300)
                self.assertNotIn(p1.resolve(), sc._FILE_CACHE)
                self.assertIn(p3.resolve(), sc._FILE_CACHE)

            sc.clear_file_cache_under(tdir)
            self.assertEqual(len(sc._FILE_CACHE), 0)
            self.assertEqual(sc._FILE_CACHE_TOTAL_BYTES, 0)

    def test_m5_persistent_windows_lock_returns_503_not_404(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_base = Path(tmp)
            asset_file = tmp_base / "assets" / "app" / "locked.js"
            asset_file.parent.mkdir(parents=True)
            asset_file.write_bytes(b"window.LOCKED = 1;\n" * 40)
            target_norm = os.path.normcase(str(asset_file.resolve()))
            orig_stat = Path.stat

            def locked_stat(path_self: Path, *args, **kwargs):
                if os.path.normcase(str(path_self)) == target_norm:
                    raise PermissionError(13, "locked by writer")
                return orig_stat(path_self, *args, **kwargs)

            sc.clear_file_cache()
            with (
                mock.patch.object(server, "BASE_DIR", tmp_base),
                mock.patch.object(Path, "stat", locked_stat),
                mock.patch("time.sleep"),
            ):
                st, hdrs, raw = self._req("GET", "/assets/app/locked.js")
        self.assertEqual(st, 503)
        self.assertEqual(hdrs.get("retry-after"), "1")
        self.assertFalse(json.loads(raw.decode("utf-8"))["ok"])

    def test_l11_l12_post_content_type_415_malformed_json_400_and_corrupt_settings_backup(self) -> None:
        # 1. Missing both Origin and Sec-Fetch-Site without Content-Type: application/json -> 415
        for ep in ("/api/sync", "/api/pricing/sync", "/api/settings"):
            st_no_ct, hdrs_no_ct, _ = self._req("POST", ep, body=b"{}", headers={"Content-Type": "text/plain"})
            self.assertEqual(st_no_ct, 415, msg=ep)
            self.assertEqual(hdrs_no_ct.get("connection"), "close")

        # 2. Malformed JSON or non-object JSON on /api/sync & /api/pricing/sync -> 400 before lock!
        json_hdr = {"Content-Type": "application/json"}
        for ep in ("/api/sync", "/api/pricing/sync"):
            for bad_body in (b"{broken", b"[1, 2, 3]"):
                st_bad, _, raw_bad = self._req("POST", ep, body=bad_body, headers=json_hdr)
                self.assertEqual(st_bad, 400, msg=f"{ep} {bad_body!r}")
                self.assertFalse(json.loads(raw_bad.decode("utf-8"))["ok"])

        # 3. Corrupt settings.json logs warning and creates .corrupt.<ts>.bak on next save
        settings_file = self.out_dir / "settings.json"
        settings_file.write_text("{corrupt json", encoding="utf-8")
        captured = io.StringIO()
        with mock.patch("sys.stderr", captured):
            exists, data = ssettings.read_settings(self.out_dir)
            self.assertFalse(exists)
            self.assertEqual(data, {})
            saved = ssettings.save_settings(self.out_dir, {"ui": {"theme": "light"}})
        self.assertEqual(saved["ui"]["theme"], "light")
        backups = list(self.out_dir.glob("settings.json.corrupt.*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertIn("损坏", captured.getvalue())


if __name__ == "__main__":
    unittest.main()
