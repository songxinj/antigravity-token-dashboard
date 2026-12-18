#!/usr/bin/env python3
"""Unit & integration tests for server.py (security, gzip, ETag/304, ?full=1, hot-reload)."""

from __future__ import annotations

import gzip
import http.client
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

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import server  # noqa: E402


class ServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.out_dir = Path(self.tmp_dir.name) / "data"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        # Create payload large enough (>= 1024B) to exercise gzip compression
        sample_payload = {
            "generated_at": "2026-11-26T22:00:00+08:00",
            "root": "C:/test",
            "models": ["Gemini 3.8 Flash (High)"],
            "conversations": [{"id": f"conv-{i:03d}", "title": f"测试会话 {i}"} for i in range(40)],
            "records": [[1795000000 + i, i % 40, 0, 1000, 500, 200, 1.5] for i in range(40)],
        }
        raw_json = json.dumps(sample_payload, ensure_ascii=False, separators=(",", ":"))
        (self.out_dir / "data.json").write_text(raw_json, encoding="utf-8")
        (self.out_dir / "data.js").write_text(f"window.AGY_TOKEN_DATA = {raw_json};", encoding="utf-8")

        self.httpd = server.DashboardHTTPServer(
            ("127.0.0.1", 0),
            server.DashboardHandler,
            root_dir=None,
            out_dir=self.out_dir,
        )
        self.port = int(self.httpd.server_address[1])
        self.thread = threading.Thread(
            target=self.httpd.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)
        self.tmp_dir.cleanup()

    def _req(
        self,
        method: str,
        path: str,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            hdrs = dict(headers or {})
            if body and "Content-Length" not in hdrs:
                hdrs["Content-Length"] = str(len(body))
            conn.request(method, path, body=body, headers=hdrs)
            resp = conn.getresponse()
            raw = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, raw
        finally:
            conn.close()

    def test_health_and_favicon_and_security_headers(self) -> None:
        st, hdrs, body = self._req("GET", "/api/health")
        self.assertEqual(st, 200)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(data, {"ok": True, "app": server.APP_ID})
        self.assertEqual(hdrs.get("cache-control"), "no-store")
        self.assertEqual(hdrs.get("cross-origin-resource-policy"), "same-origin")
        self.assertEqual(hdrs.get("x-content-type-options"), "nosniff")

        # /favicon.ico returns 204 when no favicon.ico exists on disk
        if not (server.BASE_DIR / "favicon.ico").is_file():
            st_fav, _, body_fav = self._req("GET", "/favicon.ico")
            self.assertEqual(st_fav, 204)
            self.assertEqual(body_fav, b"")

    def test_host_validation_and_unsupported_methods(self) -> None:
        # Evil Host rejected across GET, POST, OPTIONS, PUT, DELETE, PATCH
        for method in ("GET", "POST", "OPTIONS", "PUT", "DELETE", "PATCH"):
            st, _, _ = self._req(method, "/api/health", headers={"Host": "evil.example.com"})
            self.assertEqual(st, 403, msg=f"{method} must reject evil Host")

        # Valid Host + unsupported methods return JSON 405 with Allow header
        for method in ("OPTIONS", "PUT", "DELETE", "PATCH"):
            st, hdrs, body = self._req(method, "/api/sync")
            self.assertEqual(st, 405)
            self.assertEqual(hdrs.get("allow"), "POST")
            self.assertEqual(json.loads(body.decode("utf-8"))["ok"], False)

    def test_cross_site_and_same_site_blocked(self) -> None:
        for site in ("cross-site", "same-site"):
            for path in ("/api/data", "/data/data.json", "/data/data.js"):
                st, _, _ = self._req("GET", path, headers={"Sec-Fetch-Site": site})
                self.assertEqual(st, 403, msg=f"{path} must block Sec-Fetch-Site: {site}")
            st_sync, _, _ = self._req("POST", "/api/sync", headers={"Sec-Fetch-Site": site})
            self.assertEqual(st_sync, 403)

        # Illegal Origin blocked on POST /api/sync
        st_org, _, _ = self._req("POST", "/api/sync", headers={"Origin": "http://127.0.0.1:9999"})
        self.assertEqual(st_org, 403)

        # Static whitelist blocks source files and traversal
        for blocked in ("/server.py", "/collect.py", "/README.md", "/assets/../server.py", "/assets/"):
            st_b, _, _ = self._req("GET", blocked)
            self.assertEqual(st_b, 403, msg=f"{blocked} must be blocked")

    def test_gzip_and_etag_304_and_cache_invalidation(self) -> None:
        # 1. Request with gzip
        st, hdrs, body = self._req("GET", "/api/data", headers={"Accept-Encoding": "gzip, deflate"})
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("content-encoding"), "gzip")
        self.assertEqual(hdrs.get("vary"), "Accept-Encoding")
        self.assertEqual(hdrs.get("cache-control"), "no-cache")
        etag = hdrs.get("etag")
        self.assertTrue(etag)
        decompressed = gzip.decompress(body)
        self.assertEqual(decompressed, (self.out_dir / "data.json").read_bytes())

        # 2. Request with gzip;q=0 -> uncompressed
        st_raw, hdrs_raw, body_raw = self._req("GET", "/api/data", headers={"Accept-Encoding": "gzip;q=0"})
        self.assertEqual(st_raw, 200)
        self.assertIsNone(hdrs_raw.get("content-encoding"))
        self.assertEqual(body_raw, decompressed)

        # 3. Matching If-None-Match (exact and weak) -> 304 Not Modified
        st_304, hdrs_304, body_304 = self._req("GET", "/api/data", headers={"If-None-Match": etag or ""})
        self.assertEqual(st_304, 304)
        self.assertEqual(body_304, b"")
        self.assertEqual(hdrs_304.get("etag"), etag)

        st_weak, _, _ = self._req("GET", "/api/data", headers={"If-None-Match": f"W/{etag}"})
        self.assertEqual(st_weak, 304)

        # 4. Mutate data.json -> new ETag, returns 200
        updated = json.loads(decompressed.decode("utf-8"))
        updated["generated_at"] = "2026-11-26T23:59:59+08:00"
        new_bytes = json.dumps(updated, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        # Ensure mtime advances even on coarse filesystem timers
        time.sleep(0.02)
        (self.out_dir / "data.json").write_bytes(new_bytes)
        st_new, hdrs_new, body_new = self._req("GET", "/api/data", headers={"If-None-Match": etag or ""})
        self.assertEqual(st_new, 200)
        self.assertNotEqual(hdrs_new.get("etag"), etag)
        self.assertEqual(body_new, new_bytes)

    def test_sync_incremental_and_full_modes_and_limits(self) -> None:
        calls: list[dict[str, object]] = []

        def fake_run_collect(root=None, out=None, verbose=False, use_cache=True):
            calls.append({"root": root, "out": out, "use_cache": use_cache})
            return {
                "generated_at": "2026-11-26T22:30:00+08:00",
                "conversations": 10,
                "records": 200,
                "total": 99999,
                "cache_hits": 10 if use_cache else 0,
                "cache_misses": 0 if use_cache else 10,
                "elapsed_ms": 42,
            }

        with mock.patch("server._get_run_collect", return_value=fake_run_collect):
            # Default -> incremental (use_cache=True)
            st, _, raw = self._req("POST", "/api/sync", headers={"Sec-Fetch-Site": "same-origin"})
            self.assertEqual(st, 200)
            res = json.loads(raw.decode("utf-8"))
            self.assertEqual(res["mode"], "incremental")
            self.assertEqual(res["cache_hits"], 10)
            self.assertEqual(res["cache_misses"], 0)
            self.assertEqual(res["elapsed_ms"], 42)
            self.assertTrue(calls[-1]["use_cache"])

            # ?full=1 -> full (use_cache=False)
            st2, _, raw2 = self._req("POST", "/api/sync?full=1", headers={"Sec-Fetch-Site": "same-origin"})
            self.assertEqual(st2, 200)
            res2 = json.loads(raw2.decode("utf-8"))
            self.assertEqual(res2["mode"], "full")
            self.assertEqual(res2["cache_hits"], 0)
            self.assertEqual(res2["cache_misses"], 10)
            self.assertFalse(calls[-1]["use_cache"])

            # ?full=true -> full
            st3, _, raw3 = self._req("POST", "/api/sync?full=true")
            self.assertEqual(st3, 200)
            self.assertEqual(json.loads(raw3.decode("utf-8"))["mode"], "full")
            self.assertFalse(calls[-1]["use_cache"])

            # JSON body {"full": true} -> full
            st4, _, raw4 = self._req(
                "POST",
                "/api/sync",
                body=b'{"full":true}',
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(st4, 200)
            self.assertEqual(json.loads(raw4.decode("utf-8"))["mode"], "full")
            self.assertFalse(calls[-1]["use_cache"])

        # Oversized body (> 64KB) -> 413 without acquiring lock, and closes connection cleanly
        st_big, hdrs_big, _ = self._req("POST", "/api/sync", body=b"x" * (server.MAX_BODY_BYTES + 1))
        self.assertEqual(st_big, 413)
        self.assertEqual(hdrs_big.get("connection"), "close")

        # Concurrent sync -> 409
        server.SYNC_LOCK.acquire()
        try:
            st_busy, _, _ = self._req("POST", "/api/sync")
            self.assertEqual(st_busy, 409)
        finally:
            server.SYNC_LOCK.release()

    def test_keep_alive_closes_cleanly_on_403_post_with_body(self) -> None:
        """Rejected 403 POST/Host with unread body must send Connection: close (no framing desync)."""
        for bad_headers in (
            {"Origin": "http://evil.local", "Content-Type": "application/json"},
            {"Sec-Fetch-Site": "cross-site", "Content-Type": "application/json"},
            {"Host": "evil.example.com", "Content-Type": "application/json"},
        ):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            try:
                body = b'{"full":true}'
                hdrs = {**bad_headers, "Content-Length": str(len(body))}
                conn.request("POST", "/api/sync", body=body, headers=hdrs)
                resp = conn.getresponse()
                resp.read()
                self.assertEqual(resp.status, 403)
                self.assertEqual((resp.getheader("Connection") or "").lower(), "close")
                self.assertTrue(resp.will_close)

                # Subsequent request on the HTTPConnection opens a fresh socket and gets clean 200 (never 501).
                conn.request("GET", "/api/health")
                resp2 = conn.getresponse()
                body2 = resp2.read()
                self.assertEqual(resp2.status, 200)
                self.assertTrue(json.loads(body2.decode("utf-8"))["ok"])
            finally:
                conn.close()

    def test_idle_keep_alive_timeout_is_silent_but_mid_request_timeout_logs(self) -> None:
        """Idle keep-alive / pre-connect closes silently; mid-request header/body timeouts still log."""
        done_events: list[threading.Event] = []

        class FastTimeoutHandler(server.DashboardHandler):
            timeout = 0.08

            def finish(self) -> None:
                try:
                    super().finish()
                finally:
                    if done_events:
                        done_events[-1].set()

        fast_httpd = server.DashboardHTTPServer(
            ("127.0.0.1", 0),
            FastTimeoutHandler,
            root_dir=None,
            out_dir=self.out_dir,
        )
        fast_port = int(fast_httpd.server_address[1])
        fast_thread = threading.Thread(
            target=fast_httpd.serve_forever,
            kwargs={"poll_interval": 0.02},
            daemon=True,
        )
        fast_thread.start()
        try:
            # 1. Idle HTTP/1.1 keep-alive connection after a normal 200 response -> ZERO timeout noise
            captured_keepalive = io.StringIO()
            ev1 = threading.Event()
            done_events.append(ev1)
            with mock.patch("sys.stderr", captured_keepalive):
                conn = http.client.HTTPConnection("127.0.0.1", fast_port, timeout=2)
                try:
                    conn.request("GET", "/api/health")
                    resp = conn.getresponse()
                    resp.read()
                    self.assertEqual(resp.status, 200)
                    self.assertFalse(resp.will_close)
                    self.assertIsNotNone(conn.sock)
                    conn.sock.settimeout(2.0)
                    self.assertEqual(conn.sock.recv(1), b"")
                finally:
                    conn.close()
                self.assertTrue(ev1.wait(timeout=2.0))
            self.assertNotIn("Request timed out", captured_keepalive.getvalue())

            # 2. Browser speculative pre-connect (opens TCP socket, sends 0 bytes) -> ZERO timeout noise
            captured_preconnect = io.StringIO()
            ev2 = threading.Event()
            done_events.append(ev2)
            with mock.patch("sys.stderr", captured_preconnect):
                with socket.create_connection(("127.0.0.1", fast_port), timeout=2) as sock:
                    sock.settimeout(2.0)
                    self.assertEqual(sock.recv(1), b"")
                self.assertTrue(ev2.wait(timeout=2.0))
            self.assertNotIn("Request timed out", captured_preconnect.getvalue())

            # 3. Mid-request stalled headers -> MUST keep real Request timed out error log
            captured_hdr_stall = io.StringIO()
            ev3 = threading.Event()
            done_events.append(ev3)
            with mock.patch("sys.stderr", captured_hdr_stall):
                with socket.create_connection(("127.0.0.1", fast_port), timeout=2) as sock:
                    sock.settimeout(2.0)
                    sock.sendall(
                        f"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{fast_port}\r\n".encode("ascii")
                    )
                    self.assertEqual(sock.recv(1), b"")
                self.assertTrue(ev3.wait(timeout=2.0))
            self.assertIn("Request timed out", captured_hdr_stall.getvalue())

            # 4. Mid-request stalled POST body -> returns 408 and keeps Request timed out error log
            captured_body_stall = io.StringIO()
            ev4 = threading.Event()
            done_events.append(ev4)
            with mock.patch("sys.stderr", captured_body_stall):
                with socket.create_connection(("127.0.0.1", fast_port), timeout=2) as sock:
                    sock.settimeout(2.0)
                    req = (
                        f"POST /api/sync HTTP/1.1\r\n"
                        f"Host: 127.0.0.1:{fast_port}\r\n"
                        f"Content-Length: 50\r\n\r\n"
                        f'{{"ful'
                    ).encode("ascii")
                    sock.sendall(req)
                    raw_resp = b""
                    while True:
                        chunk = sock.recv(4096)
                        if not chunk:
                            break
                        raw_resp += chunk
                self.assertTrue(ev4.wait(timeout=2.0))
            self.assertIn(b"408", raw_resp)
            self.assertIn("Request timed out", captured_body_stall.getvalue())
        finally:
            fast_httpd.shutdown()
            fast_httpd.server_close()
            fast_thread.join(timeout=3)

    def test_sync_500_sanitized_http_but_logs_traceback_to_stderr(self) -> None:
        secret_path = r"C:\Users\secret_user\private\file.db"

        def boom(**_kwargs):
            raise RuntimeError(f"boom reading {secret_path}")

        captured_stderr = io.StringIO()
        with (
            mock.patch("server._get_run_collect", return_value=boom),
            mock.patch("sys.stderr", captured_stderr),
        ):
            st, _, raw = self._req("POST", "/api/sync")

        self.assertEqual(st, 500)
        body_text = raw.decode("utf-8")
        self.assertNotIn("secret_user", body_text)
        self.assertIn("数据采集同步失败", body_text)
        err_log = captured_stderr.getvalue()
        self.assertIn("Traceback", err_log)
        self.assertIn("boom reading", err_log)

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

                    # Write broken syntax -> reload raises, live module stays intact!
                    fake_collect.write_text("def run_collect(:\n    broken syntax\n", encoding="utf-8")
                    os.utime(fake_collect, ns=(time.time_ns() + 1_000_000_000, time.time_ns() + 1_000_000_000))
                    with self.assertRaises(SyntaxError):
                        server._get_run_collect()
                    self.assertIs(server._COLLECT_MODULE, good_mod)
                    self.assertEqual(server._COLLECT_MODULE.run_collect()["v"], 1)

                    # Fix syntax -> reloads cleanly to v2
                    fake_collect.write_text("def run_collect(**kw):\n    return {'v': 2, 'ok': True}\n", encoding="utf-8")
                    os.utime(fake_collect, ns=(time.time_ns() + 2_000_000_000, time.time_ns() + 2_000_000_000))
                    fn2 = server._get_run_collect()
                    self.assertEqual(fn2()["v"], 2)
            finally:
                server.COLLECT_PATH = orig_path
                server._COLLECT_MODULE = orig_mod
                server._COLLECT_STAT_SIG = orig_sig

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

        with mock.patch("server._get_run_collect", return_value=fake_run_collect):
            st1, _, raw1 = self._req("POST", "/api/sync")
            self.assertEqual(st1, 200)
            self.assertFalse(json.loads(raw1.decode("utf-8"))["unchanged"])

            state_box["unchanged"] = True
            st2, _, raw2 = self._req("POST", "/api/sync")
            self.assertEqual(st2, 200)
            self.assertTrue(json.loads(raw2.decode("utf-8"))["unchanged"])

            st3, _, raw3 = self._req("POST", "/api/sync?full=1")
            self.assertEqual(st3, 200)
            self.assertFalse(json.loads(raw3.decode("utf-8"))["unchanged"])

    def test_transient_windows_lock_retry_on_stat_and_api_data(self) -> None:
        """Transient PermissionError during os.replace must be retried in _file_stat_sig -> 200 (not 404/500)."""
        orig_stat = Path.stat
        target_norm = os.path.normcase(str((self.out_dir / "data.json").resolve()))
        attempts = {"n": 0}

        def flaky_stat(path_self: Path, *args, **kwargs):
            is_target = os.path.normcase(str(path_self)) == target_norm
            if is_target and attempts["n"] < 2:
                attempts["n"] += 1
                raise PermissionError(13, "transient replace lock")
            return orig_stat(path_self, *args, **kwargs)

        with (
            mock.patch.object(Path, "stat", flaky_stat),
            mock.patch("server.time.sleep"),
        ):
            st, _, raw = self._req("GET", "/api/data")
            self.assertEqual(st, 200)
            self.assertEqual(attempts["n"], 2)
            self.assertIn(b"generated_at", raw)

        # Truly missing data.json still returns clean 404 JSON
        (self.out_dir / "data.json").unlink()
        st_404, _, raw_404 = self._req("GET", "/api/data")
        self.assertEqual(st_404, 404)
        self.assertFalse(json.loads(raw_404.decode("utf-8"))["ok"])

    def test_modular_nested_assets_serving_and_extension_guard(self) -> None:
        """Nested assets/styles/*.css, assets/app/*.js, assets/charts/*.js serve 200 w/ gzip+ETag; ../ and .py stay 403."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_base = Path(tmp)
            styles_dir = tmp_base / "assets" / "styles"
            app_dir = tmp_base / "assets" / "app"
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
                    ("/assets/app/state.js", js_body, "application/javascript; charset=utf-8"),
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

                # Blocked: .py extension, traversal, directory listing
                for blocked in (
                    "/assets/secret.py",
                    "/assets/styles/../secret.py",
                    "/assets/../server.py",
                    "/assets/styles/",
                    "/assets/app/",
                ):
                    st_b, _, _ = self._req("GET", blocked)
                    self.assertEqual(st_b, 403, msg=f"{blocked} must return 403")

                # Missing valid-extension asset returns 404
                st_nf, _, _ = self._req("GET", "/assets/app/missing.js")
                self.assertEqual(st_nf, 404)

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

                    # Edit collector/models.py -> triggers hot-reload to v2!
                    (pkg / "models.py").write_text("VER = 2\n", encoding="utf-8")
                    t1 = time.time_ns() + 1_000_000_000
                    os.utime(pkg / "models.py", ns=(t1, t1))
                    fn2 = server._get_run_collect()
                    self.assertEqual(fn2()["v"], 2)
                    live_mod = server._COLLECT_MODULE

                    # Inject SyntaxError into collector/models.py -> raises & keeps live v2 intact!
                    (pkg / "models.py").write_text("VER = (\n", encoding="utf-8")
                    t2 = time.time_ns() + 2_000_000_000
                    os.utime(pkg / "models.py", ns=(t2, t2))
                    with self.assertRaises(SyntaxError):
                        server._get_run_collect()
                    self.assertIs(server._COLLECT_MODULE, live_mod)
                    self.assertEqual(server._COLLECT_MODULE.run_collect()["v"], 2)

                    # Fix collector/models.py -> reloads cleanly to v3!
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

    def test_refresh_scripts_strict_health_app_check(self) -> None:
        """refresh.bat (ASCII+CRLF) and refresh.sh (ASCII+LF) check app ID, respect PORT, and fail fast on occupied port."""
        bat_bytes = (ROOT_DIR / "refresh.bat").read_bytes()
        bat_text = bat_bytes.decode("ascii")
        self.assertNotIn("d.get('app','antigravity-token-dashboard')", bat_text)
        self.assertIn("d.get('app')=='antigravity-token-dashboard'", bat_text)
        self.assertIn('if not defined PORT set "PORT=8765"', bat_text)
        self.assertIn("goto port_in_use", bat_text)
        self.assertLess(bat_text.index("goto port_in_use"), bat_text.index("collect.py"))
        self.assertIn(b"\r\n", bat_bytes)
        self.assertNotIn(b"\n", bat_bytes.replace(b"\r\n", b""))

        sh_path = ROOT_DIR / "refresh.sh"
        if sh_path.is_file():
            sh_bytes = sh_path.read_bytes()
            sh_text = sh_bytes.decode("ascii")
            self.assertNotIn("d.get('app','antigravity-token-dashboard')", sh_text)
            self.assertIn("d.get('app')=='antigravity-token-dashboard'", sh_text)
            self.assertIn('PORT="${PORT:-8765}"', sh_text)
            self.assertIn("s.bind(('127.0.0.1', p))", sh_text)
            self.assertLess(sh_text.index("s.bind(('127.0.0.1', p))"), sh_text.index("collect.py"))
            self.assertNotIn(b"\r\n", sh_bytes)

    def test_truncated_post_body_rejected_with_400_not_silent_incremental_sync(self) -> None:
        """Client disconnecting before full Content-Length must get HTTP 400 and NEVER call run_collect."""
        called = {"n": 0}

        def should_not_run(**_kwargs):
            called["n"] += 1
            return {}

        with mock.patch("server._get_run_collect", return_value=should_not_run):
            with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
                sock.settimeout(5.0)
                req = (
                    f"POST /api/sync HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{self.port}\r\n"
                    f"Content-Type: application/json\r\n"
                    f"Content-Length: 14\r\n\r\n"
                    f'{{"ful'
                ).encode("ascii")
                sock.sendall(req)
                sock.shutdown(socket.SHUT_WR)
                raw_resp = b""
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    raw_resp += chunk
        self.assertIn(b"400", raw_resp.splitlines()[0])
        self.assertIn(b"connection: close", raw_resp.lower())
        self.assertEqual(called["n"], 0)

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

            # Second pass across all 42 files must be 100% cache hits (0 disk reads!)
            with mock.patch("server_core.cache.read_file_bytes_and_stat_with_retry", side_effect=AssertionError("cache miss")):
                for p in paths:
                    sc.get_cached_file(p, "application/javascript; charset=utf-8")

            # Verify true LRU eviction when capacity is bounded to 3
            sc.clear_file_cache()
            with mock.patch.object(sc, "MAX_FILE_CACHE_ENTRIES", 3):
                sc.get_cached_file(paths[0], "application/javascript")
                sc.get_cached_file(paths[1], "application/javascript")
                sc.get_cached_file(paths[2], "application/javascript")
                # Touch paths[0] so paths[1] becomes least recently used
                sc.get_cached_file(paths[0], "application/javascript")
                sc.get_cached_file(paths[3], "application/javascript")
                keys = list(sc._FILE_CACHE.keys())
                self.assertEqual(len(keys), 3)
                self.assertIn(paths[0].resolve(), keys)
                self.assertNotIn(paths[1].resolve(), keys)
                self.assertIn(paths[3].resolve(), keys)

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

        # 1. Capture ETag before hot-reload signature bump
        st1, h1, _ = self._req("GET", "/api/meta")
        self.assertEqual(st1, 200)
        etag1 = h1.get("etag") or ""
        self.assertTrue(etag1)
        st304, _, _ = self._req("GET", "/api/meta", headers={"If-None-Match": etag1})
        self.assertEqual(st304, 304)

        # 2. Simulate code-sig change (hot reload) -> ETag MUST invalidate immediately (200, NOT 304!)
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

        # 3. Stress concurrent GET readers alongside MODULE_RWLOCK.write() swaps -> zero errors!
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
            for i in range(10):
                with server.sup.MODULE_RWLOCK.write():
                    # Simulate transient sys.modules mutation inside write lock — readers must be excluded!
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

        # Before any live sync, /api/meta returns DB meta.last_sync_ms (145)
        st0, h0, raw0 = self._req("GET", "/api/meta")
        self.assertEqual(st0, 200)
        self.assertEqual(json.loads(raw0.decode("utf-8"))["last_sync_ms"], 145)
        etag0 = h0.get("etag") or ""

        # Trigger unchanged=True sync with elapsed_ms=23 and omitted data_version -> server fills data_version!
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
            st_s, _, raw_s = self._req("POST", "/api/sync")
        self.assertEqual(st_s, 200)
        sync_data = json.loads(raw_s.decode("utf-8"))
        self.assertTrue(sync_data["unchanged"])
        self.assertEqual(sync_data["elapsed_ms"], 23)
        self.assertEqual(sync_data["data_version"], ver)

        # /api/meta immediately reflects live last_sync_ms=23 and invalidates old ETag!
        st1, h1, raw1 = self._req("GET", "/api/meta", headers={"If-None-Match": etag0})
        self.assertEqual(st1, 200)
        self.assertNotEqual(h1.get("etag"), etag0)
        self.assertEqual(json.loads(raw1.decode("utf-8"))["last_sync_ms"], 23)


class PricingSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.out_dir = Path(self.tmp_dir.name) / "data"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.httpd = server.DashboardHTTPServer(
            ("127.0.0.1", 0),
            server.DashboardHandler,
            root_dir=None,
            out_dir=self.out_dir,
        )
        self.port = int(self.httpd.server_address[1])
        self.thread = threading.Thread(
            target=self.httpd.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)
        self.tmp_dir.cleanup()

    def _req(
        self,
        method: str,
        path: str,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            hdrs = dict(headers or {})
            if body and "Content-Length" not in hdrs:
                hdrs["Content-Length"] = str(len(body))
            conn.request(method, path, body=body, headers=hdrs)
            resp = conn.getresponse()
            raw = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, raw
        finally:
            conn.close()

    @staticmethod
    def _mock_resp(payload: dict[str, object]) -> mock.MagicMock:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        cm = mock.MagicMock()
        cm.__enter__.return_value = io.BytesIO(raw)
        cm.__exit__.return_value = False
        return cm

    def test_server_pricing_fx_fallback_and_model_mapping(self) -> None:
        from server_core import pricing as sp

        openrouter_catalog = {
            "data": [
                {
                    "id": "google/gemini-4-neon",
                    "pricing": {"prompt": "0.000003", "input_cache_read": "0.00000015", "completion": "0.000015"},
                },
                {
                    "id": "google/gemini-3.8-flash",
                    "pricing": {"prompt": "0.000000825", "input_cache_read": "0.0000000825", "completion": "0.000004125"},
                },
                {
                    "id": "google/gemini-3.1-pro-preview",
                    "pricing": {"prompt": "0.000002", "completion": "0.000012"},
                },
                {
                    "id": "anthropic/claude-opus-5.5",
                    "pricing": {"prompt": "0.000004", "input_cache_read": "0.0000002", "completion": "0.00002"},
                },
                {
                    "id": "openai/gpt-oss-120b",
                    "pricing": {"prompt": "0.00000005", "input_cache_read": "0.00000005", "completion": "0.00000025"},
                },
            ]
        }

        def fake_opener(req, timeout=6.0):
            url = req.full_url
            if "open.er-api.com" in url:
                raise OSError("primary down")
            if "currency-api" in url:
                return self._mock_resp({"date": "2026-11-29", "usd": {"cny": 6.67891}})
            if "openrouter.ai" in url:
                return self._mock_resp(openrouter_catalog)
            raise AssertionError(f"unexpected url: {url}")

        res = sp.sync_live_pricing(
            ["Gemini 4 Neon", "Orchestrator (Neon)", "Gemini 3.8 Flash", "Gemini 3.1 Pro", "Claude Opus 5.5", "GPT-OSS 120B", "Context Compaction"],
            opener=fake_opener,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["rate"], 6.6789)
        self.assertEqual(res["rate_source"], "Fawaz Currency API")
        self.assertEqual(res["rate_date"], "2026-11-29")
        self.assertEqual(res["price_source"], "OpenRouter")
        self.assertEqual(res["warnings"], [])
        self.assertEqual(res["prices"]["Gemini 4 Neon"]["input"], 3.0)
        self.assertEqual(res["prices"]["Orchestrator (Neon)"]["remote_id"], "google/gemini-4-neon")
        self.assertEqual(res["prices"]["Gemini 3.8 Flash"]["output"], 4.125)
        self.assertEqual(res["prices"]["Gemini 3.1 Pro"]["cache"], 0.2)
        self.assertEqual(res["prices"]["GPT-OSS 120B"]["input"], 0.05)
        self.assertNotIn("Context Compaction", res["prices"])

    def test_server_pricing_partial_and_total_failure(self) -> None:
        from server_core import pricing as sp

        def only_fx_opener(req, timeout=6.0):
            if "open.er-api.com" in req.full_url:
                return self._mock_resp({"rates": {"CNY": 6.675}, "time_last_update_utc": "Sun, 29 Nov 2026 00:00:00 +0000"})
            raise OSError("openrouter unreachable")

        partial = sp.sync_live_pricing(["Gemini 4 Neon"], opener=only_fx_opener)
        self.assertTrue(partial["ok"])
        self.assertEqual(partial["rate"], 6.675)
        self.assertEqual(partial["matched_count"], 0)
        self.assertEqual(len(partial["warnings"]), 1)

        def fail_all_opener(req, timeout=6.0):
            raise OSError("offline")

        failed = sp.sync_live_pricing(["Gemini 4 Neon"], opener=fail_all_opener)
        self.assertFalse(failed["ok"])
        self.assertEqual(len(failed["warnings"]), 2)

    def test_http_pricing_sync_endpoint_security_and_statuses(self) -> None:
        st_get, hdrs_get, _ = self._req("GET", "/api/pricing/sync")
        self.assertEqual(st_get, 405)
        self.assertEqual(hdrs_get.get("allow"), "POST")

        st_cs, _, _ = self._req("POST", "/api/pricing/sync", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(st_cs, 403)
        st_org, _, _ = self._req("POST", "/api/pricing/sync", headers={"Origin": "http://127.0.0.1:9999"})
        self.assertEqual(st_org, 403)

        # Lock held -> 409
        server.PRICING_SYNC_LOCK.acquire()
        try:
            st_busy, _, _ = self._req("POST", "/api/pricing/sync")
            self.assertEqual(st_busy, 409)
        finally:
            server.PRICING_SYNC_LOCK.release()

        # Success -> 200 and parses families payload
        with mock.patch("server.spricing.sync_live_pricing", return_value={"ok": True, "rate": 6.675, "prices": {}}) as m_sync:
            st_ok, _, raw_ok = self._req(
                "POST",
                "/api/pricing/sync",
                body=json.dumps({"families": ["Gemini 4 Neon", "Gemini 4 Neon", 123]}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"},
            )
            self.assertEqual(st_ok, 200)
            self.assertEqual(json.loads(raw_ok.decode("utf-8"))["rate"], 6.675)
            m_sync.assert_called_once_with(["Gemini 4 Neon"])

        # Upstream all failed -> 502
        with mock.patch("server.spricing.sync_live_pricing", return_value={"ok": False, "error": "unreachable"}):
            st_bad, _, _ = self._req("POST", "/api/pricing/sync")
            self.assertEqual(st_bad, 502)

    def test_sync_cross_process_lock_timeout_returns_409_not_500(self) -> None:
        with mock.patch("server._get_run_collect", return_value=mock.Mock(side_effect=TimeoutError("lock timeout"))):
            st, _, raw = self._req("POST", "/api/sync", headers={"Sec-Fetch-Site": "same-origin"})
            self.assertEqual(st, 409)
            body = json.loads(raw.decode("utf-8"))
            self.assertFalse(body["ok"])
            self.assertIn("采集", body["error"])

    def test_security_headers_csp_frame_and_referrer(self) -> None:
        st, hdrs, _ = self._req("GET", "/api/health")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("x-frame-options"), "DENY")
        self.assertEqual(hdrs.get("referrer-policy"), "no-referrer")
        csp = hdrs.get("content-security-policy") or ""
        self.assertIn("default-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("connect-src 'self'", csp)

    def test_in_memory_asset_bundling_and_raw_mode(self) -> None:
        # Bundled index.html collapses CSS/JS links into bundle.css and bundle.js
        st, hdrs, raw_html = self._req("GET", "/index.html")
        self.assertEqual(st, 200)
        html_text = raw_html.decode("utf-8")
        self.assertIn("assets/bundle.css?v=", html_text)
        self.assertIn("assets/bundle.js?v=", html_text)
        self.assertNotIn('src="assets/app/state.js"', html_text)
        etag_html = hdrs.get("etag")
        self.assertTrue(etag_html)

        # 304 Not Modified works on bundled HTML
        st_304, _, body_304 = self._req("GET", "/index.html", headers={"If-None-Match": etag_html or ""})
        self.assertEqual(st_304, 304)
        self.assertEqual(body_304, b"")

        # ?raw=1 returns original modular index.html for per-file debugging
        st_raw, _, raw_orig = self._req("GET", "/index.html?raw=1")
        self.assertEqual(st_raw, 200)
        self.assertIn('src="assets/app/state.js"', raw_orig.decode("utf-8"))

        # /assets/bundle.css and /assets/bundle.js support gzip & ETag/304
        for path, marker in (
            ("/assets/bundle.css", b"assets/styles/tokens.css"),
            ("/assets/bundle.js", b"assets/app/url-state.js"),
        ):
            st_b, hdrs_b, gz_b = self._req("GET", path, headers={"Accept-Encoding": "gzip"})
            self.assertEqual(st_b, 200)
            self.assertEqual(hdrs_b.get("content-encoding"), "gzip")
            plain = gzip.decompress(gz_b)
            self.assertIn(marker, plain)
            st_b304, _, _ = self._req("GET", path, headers={"If-None-Match": hdrs_b.get("etag") or ""})
            self.assertEqual(st_b304, 304)

    def test_settings_api_persistence_validation_and_security(self) -> None:
        # Initially no settings.json
        st0, _, raw0 = self._req("GET", "/api/settings")
        self.assertEqual(st0, 200)
        body0 = json.loads(raw0.decode("utf-8"))
        self.assertTrue(body0["ok"])
        self.assertFalse(body0["exists"])

        # Cross-site GET/POST blocked
        st_cs_g, _, _ = self._req("GET", "/api/settings", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(st_cs_g, 403)
        st_cs_p, _, _ = self._req("POST", "/api/settings", body=b"{}", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(st_cs_p, 403)

        # Save sanitized pricing & UI settings
        payload = {
            "pricing": {
                "currency": "CNY",
                "rate": 7.12345,
                "autoSync": True,
                "overrides": {"Gemini 4 Neon": {"input": 2.5, "cache": 0.1, "output": 12.0}},
            },
            "ui": {"theme": "light", "pageSize": 50},
            "unknown_key": "ignored",
        }
        st1, _, raw1 = self._req(
            "POST",
            "/api/settings",
            body=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"},
        )
        self.assertEqual(st1, 200)
        res1 = json.loads(raw1.decode("utf-8"))
        self.assertEqual(res1["settings"]["pricing"]["currency"], "CNY")
        self.assertEqual(res1["settings"]["pricing"]["rate"], 7.1235)
        self.assertTrue(res1["settings"]["pricing"]["autoSync"])
        self.assertNotIn("unknown_key", res1["settings"])

        # Persisted on disk & readable via GET
        st2, _, raw2 = self._req("GET", "/api/settings")
        self.assertEqual(st2, 200)
        res2 = json.loads(raw2.decode("utf-8"))
        self.assertTrue(res2["exists"])
        self.assertEqual(res2["settings"]["pricing"]["overrides"]["Gemini 4 Neon"]["input"], 2.5)
        self.assertEqual(res2["settings"]["ui"]["pageSize"], 50)

        # Invalid JSON body -> 400
        st_bad, _, _ = self._req("POST", "/api/settings", body=b"[1,2,3]")
        self.assertEqual(st_bad, 400)

    def test_sync_offline_zero_passes_write_offline_false(self) -> None:
        seen_kwargs: list[dict[str, object]] = []

        def fake_collect(**kwargs):
            seen_kwargs.append(kwargs)
            return {
                "generated_at": "2026-12-17T22:00:00+08:00",
                "conversations": 1,
                "records": 2,
                "total": 300,
                "cache_hits": 1,
                "cache_misses": 0,
                "elapsed_ms": 5,
            }

        with mock.patch("server._get_run_collect", return_value=fake_collect):
            st, _, _ = self._req("POST", "/api/sync?offline=0", headers={"Sec-Fetch-Site": "same-origin"})
            self.assertEqual(st, 200)
            self.assertEqual(seen_kwargs[-1].get("write_offline"), False)

            st2, _, _ = self._req("POST", "/api/sync", headers={"Sec-Fetch-Site": "same-origin"})
            self.assertEqual(st2, 200)
            self.assertNotIn("write_offline", seen_kwargs[-1])

    def test_shared_pricing_catalog_loaded_by_backend(self) -> None:
        from server_core import pricing as sp

        self.assertTrue(sp._SHARED_CATALOG, "server_core.pricing should load assets/app/pricing-catalog.js")
        self.assertIn("Gemini 4 Neon", sp.DEFAULT_SYNC_FAMILIES)
        self.assertEqual(sp.resolve_openrouter_candidates("Gemini 4 Neon"), ["google/gemini-4-neon"])
        self.assertEqual(sp.resolve_openrouter_candidates("Claude Opus 5.5"), ["anthropic/claude-opus-5.5"])

    def test_modular_html_templates_and_index_sync_and_strict_script_csp(self) -> None:
        from server_core import html_assembler as ha

        # 1. On-disk index.html stays 100% synchronized with modular templates/
        self.assertTrue(ha.has_modular_templates(server.BASE_DIR))
        self.assertTrue(
            ha.is_index_html_in_sync(server.BASE_DIR),
            "index.html is out of sync with templates/; run `python -m server_core.html_assembler`",
        )

        # 2. Bundled HTML keeps synchronous theme-init.js, zero inline <script>, and strict script-src 'self'
        st, hdrs, raw_html = self._req("GET", "/index.html")
        self.assertEqual(st, 200)
        html_text = raw_html.decode("utf-8")
        self.assertIn('src="assets/theme-init.js"', html_text)
        self.assertNotIn("<script>", html_text)
        csp = hdrs.get("content-security-policy") or ""
        self.assertIn("script-src 'self';", csp)

        # 3. Path traversal and cyclic @include are rejected cleanly
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            tdir = troot / "templates"
            tdir.mkdir()
            (tdir / "shell.html").write_text("<!-- @include ../secret.txt -->\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                ha.assemble_html(troot)

            (tdir / "a.html").write_text("<!-- @include b.html -->\n", encoding="utf-8")
            (tdir / "b.html").write_text("<!-- @include a.html -->\n", encoding="utf-8")
            (tdir / "shell.html").write_text("<!-- @include a.html -->\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                ha.assemble_html(troot)

    def test_head_invalid_host_empty_body_bundle_error_500_and_https_ssrf_guard(self) -> None:
        from server_core import bundle as sbundle
        from server_core import pricing as sp

        # 1. HEAD with invalid Host returns 403 and strictly empty body (RFC 9110)
        st_h, _, raw_h = self._req("HEAD", "/api/health", headers={"Host": "evil.example"})
        self.assertEqual(st_h, 403)
        self.assertEqual(raw_h, b"")

        # 2. Bundle build failure returns sanitized 500 JSON instead of dropping the connection
        with mock.patch.object(sbundle, "get_bundled_resource", side_effect=OSError("disk locked")):
            st_b, _, raw_b = self._req("GET", "/assets/bundle.js")
        self.assertEqual(st_b, 500)
        self.assertFalse(json.loads(raw_b.decode("utf-8"))["ok"])

        # 3. Pricing URL validator blocks HTTP downgrade, file://, loopback & metadata IPs
        for bad_url in (
            "http://openrouter.ai/api/v1/models",
            "file:///etc/passwd",
            "https://127.0.0.1/api",
            "https://169.254.169.254/latest/meta-data/",
            "https://localhost:8765/api/meta",
        ):
            with self.assertRaises(ValueError):
                sp._validate_public_https_url(bad_url)
        sp._validate_public_https_url("https://openrouter.ai/api/v1/models")


if __name__ == "__main__":
    unittest.main()
