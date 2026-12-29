"""Integration tests for HTTP/1.1 keep-alive connection framing, idle pre-connect, and stalled/truncated bodies."""

from __future__ import annotations

import http.client
import io
import json
import socket
import threading
from unittest import mock

import tests.helpers  # noqa: F401
import server
from tests.suites.server_http_security import ServerHttpBase


class ServerHttpTransportTests(ServerHttpBase):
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

            captured_preconnect = io.StringIO()
            ev2 = threading.Event()
            done_events.append(ev2)
            with mock.patch("sys.stderr", captured_preconnect):
                with socket.create_connection(("127.0.0.1", fast_port), timeout=2) as sock:
                    sock.settimeout(2.0)
                    self.assertEqual(sock.recv(1), b"")
                self.assertTrue(ev2.wait(timeout=2.0))
            self.assertNotIn("Request timed out", captured_preconnect.getvalue())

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

            captured_body_stall = io.StringIO()
            ev4 = threading.Event()
            done_events.append(ev4)
            with mock.patch("sys.stderr", captured_body_stall):
                with socket.create_connection(("127.0.0.1", fast_port), timeout=2) as sock:
                    sock.settimeout(2.0)
                    req = (
                        f"POST /api/sync HTTP/1.1\r\n"
                        f"Host: 127.0.0.1:{fast_port}\r\n"
                        f"Content-Type: application/json\r\n"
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

    def test_get_and_head_framing_guards_and_unused_constant_cleanup(self) -> None:
        """GET/HEAD reject Transfer-Encoding and non-zero/invalid Content-Length with 400 + Connection: close, while allowing CL: 0."""
        from server_core import handler as shandler
        from server_core import http_server as shttp

        self.assertFalse(hasattr(shttp, "CONNECTION_ACQUIRE_TIMEOUT_SEC"))
        self.assertFalse(hasattr(shandler, "CONNECTION_ACQUIRE_TIMEOUT_SEC"))

        # Valid GET/HEAD with Content-Length: 0 remains allowed on keep-alive
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", "/api/health", headers={"Content-Length": "0"})
            r1 = conn.getresponse()
            r1.read()
            self.assertEqual(r1.status, 200)
            self.assertFalse(r1.will_close)

            conn.request("HEAD", "/api/health", headers={"Content-Length": "0"})
            r2 = conn.getresponse()
            r2.read()
            self.assertEqual(r2.status, 200)
            self.assertFalse(r2.will_close)
        finally:
            conn.close()

        # Invalid framing headers on GET/HEAD return 400 + Connection: close
        for method in ("GET", "HEAD"):
            for bad_hdr_block in (
                "Content-Length: 5\r\n",
                "Content-Length:   \r\n",
                "Content-Length: 0\r\nContent-Length: 0\r\n",
                "Transfer-Encoding: chunked\r\n",
            ):
                with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
                    sock.settimeout(5.0)
                    raw_req = (
                        f"{method} /api/health HTTP/1.1\r\n"
                        f"Host: 127.0.0.1:{self.port}\r\n"
                        f"{bad_hdr_block}\r\n"
                    ).encode("ascii")
                    sock.sendall(raw_req)
                    raw_resp = b""
                    while True:
                        chunk = sock.recv(4096)
                        if not chunk:
                            break
                        raw_resp += chunk
                self.assertIn(b"400", raw_resp.splitlines()[0], msg=f"{method} {bad_hdr_block!r}")
                self.assertIn(b"connection: close", raw_resp.lower(), msg=f"{method} {bad_hdr_block!r}")
