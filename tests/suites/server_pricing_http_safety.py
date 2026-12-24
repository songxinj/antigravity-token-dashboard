"""Targeted safety tests for pricing SSRF guard, DNS pinning, redirect limits, and stream bounds."""

from __future__ import annotations

import io
import socket
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

import tests.helpers  # noqa: F401
from server_core.pricing import http_client as hc


class _FakeSock:
    def __init__(self, fail_wrap: bool = False) -> None:
        self.closed = False
        self.timeouts: list[float | None] = []
        self._fail_wrap = fail_wrap

    def settimeout(self, t: float | None) -> None:
        self.timeouts.append(t)

    def close(self) -> None:
        self.closed = True


class PricingHttpClientSafetyTests(unittest.TestCase):
    def test_ssrf_blocks_cgnat_nat64_v4_translated_legacy_v4_control_chars_and_zero_port(self) -> None:
        blocked_ips = (
            "100.64.0.1",
            "100.127.255.254",
            "0.1.2.3",
            "198.18.0.1",
            "240.0.0.1",
            "::ffff:100.64.0.1",
            "::ffff:0:127.0.0.1",
            "64:ff9b::127.0.0.1",
            "64:ff9b::169.254.169.254",
            "64:ff9b::100.64.0.1",
            "64:ff9b:1::1.1.1.1",
            "2002:6440:0001::1",
        )
        for bad_ip in blocked_ips:
            family = socket.AF_INET6 if ":" in bad_ip else socket.AF_INET
            fake_info = [(family, socket.SOCK_STREAM, 6, "", (bad_ip, 443))]
            with mock.patch("socket.getaddrinfo", return_value=fake_info):
                with self.assertRaises(ValueError, msg=f"DNS IP must be blocked: {bad_ip}"):
                    hc.validate_public_https_url("https://rebind.example/v1", allow_dns_failure=False)

        for bad_url in (
            "https://100.64.0.1/api",
            "https://0177.0.0.1/api",
            "https://2130706433/api",
            "https://0x7f000001/api",
            "https://127.1/api",
            "https://[64:ff9b::127.0.0.1]/api",
            "https://[64:ff9b:1::1.1.1.1]/api",
            "https://[::ffff:0:127.0.0.1]/api",
            "https://openrouter.ai:0/api",
            "https://user:pass@openrouter.ai/api",
            "https://openrouter.ai/api\r\nX-Injected: 1",
        ):
            with self.assertRaises(ValueError, msg=f"URL must be blocked: {bad_url!r}"):
                hc.validate_public_https_url(bad_url, skip_dns_resolution=True)

        # Public IPs including NAT64-wrapped and IPv4-mapped public addresses remain allowed.
        for pub_ip in ("104.18.2.3", "2606:4700:4700::1111", "::ffff:1.1.1.1", "64:ff9b::1.1.1.1"):
            family = socket.AF_INET6 if ":" in pub_ip else socket.AF_INET
            fake_info = [(family, socket.SOCK_STREAM, 6, "", (pub_ip, 443))]
            with mock.patch("socket.getaddrinfo", return_value=fake_info):
                host, port, ips = hc.validate_public_https_url("https://openrouter.ai/api", allow_dns_failure=False)
                self.assertEqual((host, port), ("openrouter.ai", 443))
                self.assertEqual(len(ips), 1)

    def test_safe_opener_drops_non_https_handlers_and_strips_sensitive_redirect_headers(self) -> None:
        handler_names = {type(h).__name__ for h in hc.SAFE_HTTPS_OPENER.handlers}
        for forbidden in ("HTTPHandler", "FTPHandler", "FileHandler", "DataHandler"):
            self.assertNotIn(forbidden, handler_names)

        for scheme_url in ("http://openrouter.ai/v1", "file:///etc/passwd", "ftp://example.com/a"):
            with self.assertRaises(urllib.error.URLError, msg=scheme_url):
                hc.SAFE_HTTPS_OPENER.open(urllib.request.Request(scheme_url))

        handler = hc.SafeHttpsRedirectHandler()
        self.assertEqual(handler.max_redirections, hc.MAX_REDIRECTS)
        self.assertEqual(handler.max_repeats, hc.MAX_REDIRECTS)

        req = urllib.request.Request(
            "https://openrouter.ai/old",
            headers={"Authorization": "Bearer secret", "Cookie": "sid=1", "Accept": "application/json"},
        )
        req.add_unredirected_header("Proxy-Authorization", "Basic abc")
        deadline = time.monotonic() + 5.0
        setattr(req, "_wall_deadline", deadline)
        public_info = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("104.18.2.3", 443))]
        with mock.patch("socket.getaddrinfo", return_value=public_info):
            next_req = handler.redirect_request(req, None, 302, "Found", {}, "https://cdn.openrouter.ai/new")

        self.assertIsNotNone(next_req)
        assert next_req is not None
        self.assertEqual(getattr(next_req, "_wall_deadline", None), deadline)
        lower_hdrs = {k.lower() for k in next_req.headers} | {k.lower() for k in next_req.unredirected_hdrs}
        self.assertNotIn("authorization", lower_hdrs)
        self.assertNotIn("cookie", lower_hdrs)
        self.assertNotIn("proxy-authorization", lower_hdrs)
        self.assertIn("accept", lower_hdrs)

    def test_pinned_connection_closes_raw_socket_on_tls_failure_and_respects_deadline(self) -> None:
        raw_sock = _FakeSock()
        fake_ctx = mock.MagicMock()
        fake_ctx.wrap_socket.side_effect = RuntimeError("tls handshake failed")
        conn = hc._PinnedHTTPSConnection(
            "openrouter.ai",
            443,
            validated_ips=("104.18.2.3",),
            wall_deadline=time.monotonic() + 5.0,
            timeout=2.0,
            context=fake_ctx,
        )
        with mock.patch("socket.create_connection", return_value=raw_sock):
            with self.assertRaises(RuntimeError):
                conn.connect()
        self.assertTrue(raw_sock.closed)
        self.assertIsNone(conn.sock)

        expired_conn = hc._PinnedHTTPSConnection(
            "openrouter.ai",
            443,
            validated_ips=("104.18.2.3",),
            wall_deadline=time.monotonic() - 1.0,
            timeout=2.0,
            context=fake_ctx,
        )
        with self.assertRaises(TimeoutError):
            expired_conn.connect()

    def test_bounded_stream_rejects_oversize_and_invalid_max_bytes_and_non_http_proxy(self) -> None:
        buf = io.BytesIO(b"x" * 128)
        with self.assertRaises(ValueError):
            hc.read_bounded_stream_with_deadline(
                buf, per_op_timeout=1.0, wall_deadline=time.monotonic() + 5.0, max_bytes=64
            )
        with self.assertRaises(ValueError):
            hc.read_bounded_stream_with_deadline(
                io.BytesIO(b"{}"), per_op_timeout=1.0, wall_deadline=time.monotonic() + 5.0, max_bytes=0
            )
        ok_bytes = hc.read_bounded_stream_with_deadline(
            io.BytesIO(b'{"ok":1}'), per_op_timeout=1.0, wall_deadline=time.monotonic() + 5.0, max_bytes=8
        )
        self.assertEqual(ok_bytes, b'{"ok":1}')

        proxy_handler = hc._DynamicHttpsProxyHandler()
        with mock.patch("urllib.request.getproxies", return_value={"https": "socks5://127.0.0.1:1080"}):
            with self.assertRaises(ValueError):
                proxy_handler.https_open(urllib.request.Request("https://openrouter.ai/api"))
        bare_req = urllib.request.Request("https://openrouter.ai/api")
        with (
            mock.patch("urllib.request.getproxies", return_value={"https": "proxy.local:8080"}),
            mock.patch("urllib.request.proxy_bypass", return_value=False),
        ):
            self.assertIsNone(proxy_handler.https_open(bare_req))
            self.assertEqual(bare_req._tunnel_host, "openrouter.ai")
            self.assertEqual(bare_req.host, "proxy.local:8080")
