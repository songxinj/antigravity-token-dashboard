"""Integration tests for static asset serving, LRU file cache, sync sanitization, and refresh scripts."""

from __future__ import annotations

import gzip
import io
import json
import os
import tempfile
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import server
from tests.helpers import ROOT_DIR
from tests.suites.server_http_security import ServerHttpBase


class ServerReloadAndAssetsTests(ServerHttpBase):
    def test_sync_500_sanitized_http_but_logs_traceback_to_stderr(self) -> None:
        secret_path = r"C:\Users\secret_user\private\file.db"

        def boom(**_kwargs):
            raise RuntimeError(f"boom reading {secret_path}")

        captured_stderr = io.StringIO()
        with (
            mock.patch("server._get_run_collect", return_value=boom),
            mock.patch("sys.stderr", captured_stderr),
        ):
            st, _, raw = self._req("POST", "/api/sync", headers={"Sec-Fetch-Site": "same-origin"})

        self.assertEqual(st, 500)
        body_text = raw.decode("utf-8")
        self.assertNotIn("secret_user", body_text)
        self.assertIn("数据采集同步失败", body_text)
        err_log = captured_stderr.getvalue()
        self.assertIn("Traceback", err_log)
        self.assertIn("boom reading", err_log)

    def test_sync_returns_unchanged_flag(self) -> None:
        state_box = {"unchanged": False}

        def fake_run_collect(root=None, out=None, verbose=False, use_cache=True):
            return {
                "generated_at": "2026-11-27T22:00:00+08:00",
                "conversations": 5,
                "records": 20,
                "total": 12345,
                "cache_hits": 5 if use_cache else 0,
                "cache_misses": 0,
                "elapsed_ms": 12,
                "unchanged": bool(state_box["unchanged"] and use_cache),
            }

        hdrs = {"Sec-Fetch-Site": "same-origin"}
        with mock.patch("server._get_run_collect", return_value=fake_run_collect):
            st1, _, raw1 = self._req("POST", "/api/sync", headers=hdrs)
            self.assertEqual(st1, 200)
            self.assertFalse(json.loads(raw1.decode("utf-8"))["unchanged"])

            state_box["unchanged"] = True
            st2, _, raw2 = self._req("POST", "/api/sync", headers=hdrs)
            self.assertEqual(st2, 200)
            self.assertTrue(json.loads(raw2.decode("utf-8"))["unchanged"])

            st3, _, raw3 = self._req("POST", "/api/sync?full=1", headers=hdrs)
            self.assertEqual(st3, 200)
            self.assertFalse(json.loads(raw3.decode("utf-8"))["unchanged"])

    def test_transient_windows_lock_retry_on_static_asset_and_removed_api_data(self) -> None:
        """Transient PermissionError during static file stat must be retried -> 200; /api/data is removed (404)."""
        orig_stat = Path.stat
        with tempfile.TemporaryDirectory() as tmp:
            tmp_base = Path(tmp)
            asset_file = tmp_base / "assets" / "app" / "probe.js"
            asset_file.parent.mkdir(parents=True)
            asset_bytes = b"window.PROBE = 1;\n" * 80
            asset_file.write_bytes(asset_bytes)
            target_norm = os.path.normcase(str(asset_file.resolve()))
            attempts = {"n": 0}

            def flaky_stat(path_self: Path, *args, **kwargs):
                is_target = os.path.normcase(str(path_self)) == target_norm
                if is_target and attempts["n"] < 2:
                    attempts["n"] += 1
                    raise PermissionError(13, "transient replace lock")
                return orig_stat(path_self, *args, **kwargs)

            with (
                mock.patch.object(server, "BASE_DIR", tmp_base),
                mock.patch.object(Path, "stat", flaky_stat),
                mock.patch("time.sleep"),
            ):
                st, _, raw = self._req("GET", "/assets/app/probe.js")
                self.assertEqual(st, 200)
                self.assertEqual(attempts["n"], 2)
                self.assertEqual(raw, asset_bytes)

        st_404, _, raw_404 = self._req("GET", "/api/data")
        self.assertEqual(st_404, 404)
        self.assertFalse(json.loads(raw_404.decode("utf-8"))["ok"])

    def test_modular_nested_assets_serving_and_extension_guard(self) -> None:
        """Nested assets/styles/*.css, assets/app/**/*.js, assets/charts/*.js serve 200 w/ gzip+ETag; ../ and .py stay 403."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_base = Path(tmp)
            styles_dir = tmp_base / "assets" / "styles"
            app_dir = tmp_base / "assets" / "app" / "core"
            charts_dir = tmp_base / "assets" / "charts"
            styles_dir.mkdir(parents=True)
            app_dir.mkdir(parents=True)
            charts_dir.mkdir(parents=True)

            css_body = (":root { --accent: #6366f1; }\n" * 80).encode("utf-8")
            js_body = ("window.AgyApp = window.AgyApp || {};\n" * 80).encode("utf-8")
            chart_body = ("window.Charts = window.Charts || {};\n" * 80).encode("utf-8")
            (styles_dir / "tokens.css").write_bytes(css_body)
            (app_dir / "state.js").write_bytes(js_body)
            (charts_dir / "cartesian.js").write_bytes(chart_body)
            (tmp_base / "assets" / "secret.py").write_text("print('secret')\n", encoding="utf-8")
            (tmp_base / "server.py").write_text("# secret\n", encoding="utf-8")

            with mock.patch.object(server, "BASE_DIR", tmp_base):
                for url, expected_bytes, expected_ct in (
                    ("/assets/styles/tokens.css", css_body, "text/css; charset=utf-8"),
                    ("/assets/app/core/state.js", js_body, "application/javascript; charset=utf-8"),
                    ("/assets/charts/cartesian.js", chart_body, "application/javascript; charset=utf-8"),
                ):
                    st, hdrs, body = self._req("GET", url, headers={"Accept-Encoding": "gzip"})
                    self.assertEqual(st, 200, msg=url)
                    self.assertEqual(hdrs.get("content-type"), expected_ct)
                    self.assertEqual(hdrs.get("content-encoding"), "gzip")
                    self.assertEqual(gzip.decompress(body), expected_bytes)
                    etag = hdrs.get("etag")
                    self.assertTrue(etag)
                    st_304, _, body_304 = self._req("GET", url, headers={"If-None-Match": etag or ""})
                    self.assertEqual(st_304, 304)
                    self.assertEqual(body_304, b"")

                for blocked in (
                    "/assets/secret.py",
                    "/assets/styles/../secret.py",
                    "/assets/../server.py",
                    "/assets/styles/",
                    "/assets/app/",
                ):
                    st_b, _, _ = self._req("GET", blocked)
                    self.assertEqual(st_b, 403, msg=f"{blocked} must return 403")

                st_nf, _, _ = self._req("GET", "/assets/app/missing.js")
                self.assertEqual(st_nf, 404)

    def test_refresh_scripts_strict_health_app_check(self) -> None:
        """refresh.bat (ASCII+CRLF) and refresh.sh (ASCII+LF) check app ID, respect PORT, and fail fast on occupied port."""
        import socket
        from server_core import launcher_probe as lp

        bat_bytes = (ROOT_DIR / "refresh.bat").read_bytes()
        bat_text = bat_bytes.decode("ascii")
        self.assertIn("-B -m server_core.launcher_probe", bat_text)
        self.assertIn('if not defined PORT set "PORT=8765"', bat_text)
        self.assertIn("goto port_in_use", bat_text)
        self.assertIn("'/api/sync'", bat_text)
        self.assertNotIn("?offline=", bat_text)
        self.assertIn("--sync-on-start", bat_text)
        self.assertNotIn("--pause-if-transient", bat_text)
        self.assertLess(bat_text.index("goto port_in_use"), bat_text.index("--sync-on-start"))
        self.assertIn(b"\r\n", bat_bytes)
        self.assertNotIn(b"\n", bat_bytes.replace(b"\r\n", b""))

        # Verify launcher_probe exit codes: 0 (healthy dashboard), 10 (free port), 3 (invalid), 2 (foreign listener).
        self.assertEqual(lp.probe_port(str(self.port)), lp.EXIT_HEALTHY)
        self.assertEqual(lp.probe_port("99999"), lp.EXIT_INVALID_PORT)
        self.assertEqual(lp.probe_port("08765"), lp.EXIT_INVALID_PORT)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as free_sock:
            free_sock.bind(("127.0.0.1", 0))
            free_port = str(free_sock.getsockname()[1])
        self.assertEqual(lp.probe_port(free_port), lp.EXIT_PORT_FREE)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occ_sock:
            occ_sock.bind(("127.0.0.1", 0))
            occ_sock.listen(1)
            occ_port = str(occ_sock.getsockname()[1])
            with mock.patch.object(lp, "_probe_running_health", return_value=None):
                self.assertEqual(lp.probe_port(occ_port), lp.EXIT_PORT_IN_USE)

        sh_path = ROOT_DIR / "refresh.sh"
        if sh_path.is_file():
            sh_bytes = sh_path.read_bytes()
            sh_text = sh_bytes.decode("ascii")
            self.assertNotIn("d.get('app','antigravity-token-dashboard')", sh_text)
            self.assertIn("d.get('app')=='antigravity-token-dashboard'", sh_text)
            self.assertIn('PORT="${PORT:-8765}"', sh_text)
            self.assertIn("s.bind(('127.0.0.1', p))", sh_text)
            self.assertIn("'/api/sync'", sh_text)
            self.assertNotIn("?offline=", sh_text)
            self.assertIn("--sync-on-start", sh_text)
            self.assertLess(sh_text.index("s.bind(('127.0.0.1', p))"), sh_text.index("--sync-on-start"))
            self.assertNotIn(b"\r\n", sh_bytes)

    def test_server_cli_startup_sync_and_missing_root(self) -> None:
        """server.py CLI runs SQLite-only --sync-on-start and handles --allow-missing-default-root."""
        seen: list[dict[str, object]] = []

        def fake_collect(**kwargs):
            seen.append(kwargs)
            return {
                "generated_at": "2026-12-22T20:00:00+08:00",
                "conversations": 2,
                "records": 9,
                "total": 900,
                "cache_hits": 2,
                "cache_misses": 0,
                "elapsed_ms": 5,
            }

        args = server.parse_args(["--sync-on-start", "--allow-missing-default-root"])
        with mock.patch("server._get_run_collect", return_value=fake_collect), mock.patch("sys.stdout", io.StringIO()):
            self.assertTrue(server._run_startup_sync(self.httpd, args))
        self.assertNotIn("write_offline", seen[-1])
        self.assertIsNotNone(self.httpd.last_sync_elapsed_ms)

        def missing_collect(**_kwargs):
            raise FileNotFoundError("missing default root")

        with mock.patch("server._get_run_collect", return_value=missing_collect), mock.patch("sys.stdout", io.StringIO()):
            self.assertTrue(server._run_startup_sync(self.httpd, args))
        args_custom = server.parse_args(["--sync-on-start", "--allow-missing-default-root", "--root", "/bad/root"])
        # Verify strict cp1252 stdout/stderr streams (English Windows without PYTHONUTF8) never raise UnicodeEncodeError.
        cp1252_out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
        cp1252_err = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
        with (
            mock.patch("server._get_run_collect", return_value=missing_collect),
            mock.patch("sys.stdout", cp1252_out),
            mock.patch("sys.stderr", cp1252_err),
        ):
            self.assertFalse(server._run_startup_sync(self.httpd, args_custom))

    def test_static_file_cache_40_files_no_thrash_and_true_lru_eviction(self) -> None:
        """MAX_FILE_CACHE_ENTRIES >= 128 prevents 40-file page thrash; OrderedDict evicts true LRU."""
        from server_core import cache as sc

        self.assertGreaterEqual(sc.MAX_FILE_CACHE_ENTRIES, 128)
        sc.clear_file_cache()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            paths = []
            for i in range(42):
                p = tmp_dir / f"asset_{i:02d}.js"
                p.write_text(f"// file {i}\n" * 10, encoding="utf-8")
                paths.append(p)

            for p in paths:
                sc.get_cached_file(p, "application/javascript; charset=utf-8")
            self.assertEqual(len(sc._FILE_CACHE), 42)

            with mock.patch("server_core.cache.read_file_bytes_and_stat_with_retry", side_effect=AssertionError("cache miss")):
                for p in paths:
                    sc.get_cached_file(p, "application/javascript; charset=utf-8")

            sc.clear_file_cache()
            with mock.patch.object(sc, "MAX_FILE_CACHE_ENTRIES", 3):
                sc.get_cached_file(paths[0], "application/javascript")
                sc.get_cached_file(paths[1], "application/javascript")
                sc.get_cached_file(paths[2], "application/javascript")
                sc.get_cached_file(paths[0], "application/javascript")
                sc.get_cached_file(paths[3], "application/javascript")
                keys = list(sc._FILE_CACHE.keys())
                self.assertEqual(len(keys), 3)
                self.assertIn(paths[0].resolve(), keys)
                self.assertNotIn(paths[1].resolve(), keys)
                self.assertIn(paths[3].resolve(), keys)
