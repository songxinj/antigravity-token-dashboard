"""Integration tests for HTTP security headers, Host/Origin/CSRF guards, gzip/ETag/304, and sync modes."""

from __future__ import annotations

import gzip
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import collect
import server
from collector.db import DB_FILENAME
from tests.helpers.db_fixtures import http_request


class ServerHttpBase(unittest.TestCase):
    """Shared HTTP server fixture backed by sample dashboard.sqlite."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.out_dir = (Path(self.tmp_dir.name) / "data").resolve()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        sample_payload = {
            "generated_at": "2026-11-26T22:00:00+08:00",
            "root": "C:/test",
            "models": ["Gemini 3.8 Flash (High)"],
            "tools": [],
            "conversations": [{"id": f"conv-{i:03d}", "title": f"测试会话 {i}"} for i in range(40)],
            "records": [[1795000000 + i, i % 40, 0, 1000, 500, 200, 1.5, 0] for i in range(40)],
            "tool_calls": [],
        }
        collect.build_dashboard_sqlite(self.out_dir / DB_FILENAME, sample_payload)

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
        return http_request(self.port, method, path, body=body, headers=headers)


class ServerHttpSecurityTests(ServerHttpBase):
    def test_health_and_favicon_and_security_headers(self) -> None:
        st, hdrs, body = self._req("GET", "/api/health")
        self.assertEqual(st, 200)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(data, {"ok": True, "app": server.APP_ID})
        self.assertEqual(hdrs.get("cache-control"), "no-store")
        self.assertEqual(hdrs.get("cross-origin-resource-policy"), "same-origin")
        self.assertEqual(hdrs.get("x-content-type-options"), "nosniff")

        if not (server.BASE_DIR / "favicon.ico").is_file():
            st_fav, _, body_fav = self._req("GET", "/favicon.ico")
            self.assertEqual(st_fav, 204)
            self.assertEqual(body_fav, b"")

    def test_host_validation_and_unsupported_methods(self) -> None:
        for method in ("GET", "POST", "OPTIONS", "PUT", "DELETE", "PATCH"):
            st, _, _ = self._req(method, "/api/health", headers={"Host": "evil.example.com"})
            self.assertEqual(st, 403, msg=f"{method} must reject evil Host")

        for method in ("OPTIONS", "PUT", "DELETE", "PATCH"):
            st, hdrs, body = self._req(method, "/api/sync")
            self.assertEqual(st, 405)
            self.assertEqual(hdrs.get("allow"), "POST")
            self.assertEqual(json.loads(body.decode("utf-8"))["ok"], False)

    def test_cross_site_and_same_site_blocked(self) -> None:
        for site in ("cross-site", "same-site"):
            for path in ("/api/meta", "/api/overview", "/api/settings"):
                st, _, _ = self._req("GET", path, headers={"Sec-Fetch-Site": site})
                self.assertEqual(st, 403, msg=f"{path} must block Sec-Fetch-Site: {site}")
            st_sync, _, _ = self._req("POST", "/api/sync", headers={"Sec-Fetch-Site": site})
            self.assertEqual(st_sync, 403)

        st_org, _, _ = self._req("POST", "/api/sync", headers={"Origin": "http://127.0.0.1:9999"})
        self.assertEqual(st_org, 403)

        # Removed offline endpoints are no longer served
        st_data_api, _, _ = self._req("GET", "/api/data")
        self.assertEqual(st_data_api, 404)
        for blocked in (
            "/data/data.json",
            "/data/data.js",
            "/server.py",
            "/collect.py",
            "/README.md",
            "/assets/../server.py",
            "/assets/",
        ):
            st_b, _, _ = self._req("GET", blocked)
            self.assertEqual(st_b, 403, msg=f"{blocked} must be blocked")

    def test_gzip_and_etag_304_and_cache_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_base = Path(tmp)
            asset_file = tmp_base / "assets" / "app" / "etag_test.js"
            asset_file.parent.mkdir(parents=True)
            v1_bytes = ("window.ETAG_TEST = 'v1'; // padding to trigger gzip compression\n" * 60).encode("utf-8")
            asset_file.write_bytes(v1_bytes)

            with mock.patch.object(server, "BASE_DIR", tmp_base):
                st, hdrs, body = self._req("GET", "/assets/app/etag_test.js", headers={"Accept-Encoding": "gzip, deflate"})
                self.assertEqual(st, 200)
                self.assertEqual(hdrs.get("content-encoding"), "gzip")
                self.assertEqual(hdrs.get("vary"), "Accept-Encoding")
                self.assertEqual(hdrs.get("cache-control"), "no-cache")
                etag = hdrs.get("etag")
                self.assertTrue(etag)
                decompressed = gzip.decompress(body)
                self.assertEqual(decompressed, v1_bytes)

                st_raw, hdrs_raw, body_raw = self._req(
                    "GET", "/assets/app/etag_test.js", headers={"Accept-Encoding": "gzip;q=0"}
                )
                self.assertEqual(st_raw, 200)
                self.assertIsNone(hdrs_raw.get("content-encoding"))
                self.assertEqual(body_raw, decompressed)

                st_304, hdrs_304, body_304 = self._req(
                    "GET", "/assets/app/etag_test.js", headers={"If-None-Match": etag or ""}
                )
                self.assertEqual(st_304, 304)
                self.assertEqual(body_304, b"")
                self.assertEqual(hdrs_304.get("etag"), etag)

                st_weak, _, _ = self._req(
                    "GET", "/assets/app/etag_test.js", headers={"If-None-Match": f"W/{etag}"}
                )
                self.assertEqual(st_weak, 304)

                v2_bytes = ("window.ETAG_TEST = 'v2-updated'; // padding to trigger gzip\n" * 65).encode("utf-8")
                time.sleep(0.02)
                asset_file.write_bytes(v2_bytes)
                st_new, hdrs_new, body_new = self._req(
                    "GET", "/assets/app/etag_test.js", headers={"If-None-Match": etag or ""}
                )
                self.assertEqual(st_new, 200)
                self.assertNotEqual(hdrs_new.get("etag"), etag)
                self.assertEqual(body_new, v2_bytes)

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

        same_orig = {"Sec-Fetch-Site": "same-origin"}
        with mock.patch("server._get_run_collect", return_value=fake_run_collect):
            st, _, raw = self._req("POST", "/api/sync", headers=same_orig)
            self.assertEqual(st, 200)
            res = json.loads(raw.decode("utf-8"))
            self.assertEqual(res["mode"], "incremental")
            self.assertEqual(res["cache_hits"], 10)
            self.assertEqual(res["cache_misses"], 0)
            self.assertEqual(res["elapsed_ms"], 42)
            self.assertTrue(calls[-1]["use_cache"])

            st2, _, raw2 = self._req("POST", "/api/sync?full=1", headers=same_orig)
            self.assertEqual(st2, 200)
            res2 = json.loads(raw2.decode("utf-8"))
            self.assertEqual(res2["mode"], "full")
            self.assertEqual(res2["cache_hits"], 0)
            self.assertEqual(res2["cache_misses"], 10)
            self.assertFalse(calls[-1]["use_cache"])

            st3, _, raw3 = self._req("POST", "/api/sync?full=true", headers={"Content-Type": "application/json"})
            self.assertEqual(st3, 200)
            self.assertEqual(json.loads(raw3.decode("utf-8"))["mode"], "full")
            self.assertFalse(calls[-1]["use_cache"])

            st4, _, raw4 = self._req(
                "POST",
                "/api/sync",
                body=b'{"full":true}',
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(st4, 200)
            self.assertEqual(json.loads(raw4.decode("utf-8"))["mode"], "full")
            self.assertFalse(calls[-1]["use_cache"])

        st_big, hdrs_big, _ = self._req(
            "POST",
            "/api/sync",
            body=b"x" * (server.MAX_BODY_BYTES + 1),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(st_big, 413)
        self.assertEqual(hdrs_big.get("connection"), "close")

        server.SYNC_LOCK.acquire()
        try:
            st_busy, _, _ = self._req("POST", "/api/sync", headers=same_orig)
            self.assertEqual(st_busy, 409)
        finally:
            server.SYNC_LOCK.release()

    def test_blank_content_length_returns_400_and_quota_refresh_flags_single_pass(self) -> None:
        import io
        import socket
        import urllib.parse
        from server_core import request_guards as rguards

        # Blank or whitespace-only Content-Length must be rejected with HTTP 400
        for blank_cl in ("", "   ", "\t "):
            st, err, body = rguards.read_bounded_request_body(
                {"Content-Length": blank_cl}, io.BytesIO(b""), max_body_bytes=1024
            )
            self.assertEqual(st, 400, msg=f"blank Content-Length {blank_cl!r} must return 400")
            self.assertEqual(body, b"")
            self.assertTrue(err)

        # Absent Content-Length remains allowed (0 bytes)
        st_absent, err_absent, body_absent = rguards.read_bounded_request_body(
            {}, io.BytesIO(b""), max_body_bytes=1024
        )
        self.assertEqual((st_absent, err_absent, body_absent), (200, "", b""))

        # End-to-end raw HTTP socket with whitespace Content-Length returns 400
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.settimeout(5.0)
            raw_req = (
                f"POST /api/sync HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                f"Sec-Fetch-Site: same-origin\r\n"
                f"Content-Type: application/json\r\n"
                f"Content-Length:    \r\n\r\n"
            ).encode("ascii")
            sock.sendall(raw_req)
            resp_head = sock.recv(4096)
        self.assertIn(b"400", resp_head.splitlines()[0])

        # parse_quota_refresh_flags parses JSON body and query string in a single pass
        with (
            mock.patch.object(rguards, "parse_json_object_body", wraps=rguards.parse_json_object_body) as m_json,
            mock.patch.object(urllib.parse, "parse_qs", wraps=urllib.parse.parse_qs) as m_qs,
        ):
            async_mode, force = rguards.parse_quota_refresh_flags(
                "async=1&force=0", b'{"async": false, "force": true}'
            )
            self.assertEqual((async_mode, force), (True, False))
            self.assertEqual(m_json.call_count, 1)
            self.assertEqual(m_qs.call_count, 1)

        self.assertEqual(rguards.parse_quota_refresh_flags("", b'{"async": true, "force": 1}'), (True, True))
        with self.assertRaises(ValueError):
            rguards.parse_quota_refresh_flags("async=1", b"{bad-json")
