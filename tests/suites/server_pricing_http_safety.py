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
        self.assertEqual(handler.max_repeats, 1)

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
        for bad_proxy in ("socks5://127.0.0.1:1080", "https://proxy.example.com:8443"):
            with mock.patch("urllib.request.getproxies", return_value={"https": bad_proxy}):
                with self.assertRaises(ValueError, msg=bad_proxy):
                    proxy_handler.https_open(urllib.request.Request("https://openrouter.ai/api"))
        bare_req = urllib.request.Request("https://openrouter.ai/api")
        with (
            mock.patch("urllib.request.getproxies", return_value={"https": "proxy.local:8080"}),
            mock.patch("urllib.request.proxy_bypass", return_value=False),
        ):
            self.assertIsNone(proxy_handler.https_open(bare_req))
            self.assertEqual(bare_req._tunnel_host, "openrouter.ai")
            self.assertEqual(bare_req.host, "proxy.local:8080")

    def test_ssrf_blocks_ipv6_site_local_and_idna_fullwidth_dots(self) -> None:
        for bad_url in (
            "https://[fec0::1]/api",
            "https://localhost\u3002/api",
            "https://evil.localhost\uff0e/api",
            "https://127\u30020\u30020\u30021/api",
        ):
            with self.assertRaises(ValueError, msg=f"must block {bad_url!r}"):
                hc.validate_public_https_url(bad_url, skip_dns_resolution=True)
            with self.assertRaises(ValueError, msg=f"must block direct {bad_url!r}"):
                hc.validate_public_https_url(bad_url, allow_dns_failure=False)

    def test_redirect_bounded_drain_pingpong_limit_and_dual_stack_timeout_fallback(self) -> None:
        handler = hc.SafeHttpsRedirectHandler()
        opened: list[str] = []

        class _CountingFp:
            def __init__(self) -> None:
                self.read_sizes: list[int] = []
                self.closed = False

            def read(self, n: int = -1) -> bytes:
                self.read_sizes.append(n)
                return b"x" * (n if n > 0 else 1024 * 1024)

            def close(self) -> None:
                self.closed = True

        class _FakeParent:
            def open(self, next_req, timeout=None):
                opened.append(next_req.full_url)
                return next_req

        handler.parent = _FakeParent()
        fp = _CountingFp()
        req = urllib.request.Request("https://openrouter.ai/a")
        setattr(req, "_wall_deadline", time.monotonic() + 5.0)
        pub_info = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("104.18.2.3", 443))]
        with mock.patch("socket.getaddrinfo", return_value=pub_info):
            next_req = handler.http_error_302(req, fp, 302, "Found", {"location": "https://cdn.openrouter.ai/b"})
            self.assertEqual(opened, ["https://cdn.openrouter.ai/b"])
            self.assertEqual(fp.read_sizes, [hc.MAX_REDIRECT_DRAIN_BYTES])
            self.assertTrue(fp.closed)
            # Repeating a previously visited URL (ping-pong) is immediately rejected (max_repeats=1)
            fp2 = _CountingFp()
            with self.assertRaises(urllib.error.HTTPError):
                handler.http_error_302(next_req, fp2, 302, "Found", {"location": "https://cdn.openrouter.ai/b"})

        # Dual-stack IPv6 timeout falls back to IPv4 when wall_deadline remains
        good_sock = _FakeSock()
        attempts: list[str] = []

        def fake_connect(addr, _timeout):
            attempts.append(addr[0])
            if ":" in addr[0]:
                raise socket.timeout("ipv6 blackhole")
            return good_sock

        conn = hc._PinnedHTTPSConnection(
            "openrouter.ai",
            443,
            validated_ips=("2606:4700:4700::1111", "104.18.2.3"),
            wall_deadline=time.monotonic() + 5.0,
            timeout=2.0,
        )
        with mock.patch("socket.create_connection", side_effect=fake_connect):
            sock = conn._open_raw_socket()
        self.assertIs(sock, good_sock)
        self.assertEqual(attempts, ["2606:4700:4700::1111", "104.18.2.3"])

    def test_redirect_rejects_ftp_encodes_utf8_location_and_drains_fp_on_limit_exceeded(self) -> None:
        base_req = urllib.request.Request("https://openrouter.ai/api/v1/models")

        # 1. ftp:// redirect target must be rejected at scheme validation
        with self.assertRaises(urllib.error.HTTPError) as ftp_ctx:
            hc._resolve_redirect_target(base_req, {"location": "ftp://files.example.com/pricing.json"})
        self.assertEqual(ftp_ctx.exception.code, 302)

        # 2. Non-ASCII UTF-8 Location header must percent-encode with UTF-8 (never iso-8859-1 error)
        utf8_url = hc._resolve_redirect_target(base_req, {"location": "https://openrouter.ai/模型/价格?q=测试"})
        self.assertIsNotNone(utf8_url)
        assert utf8_url is not None
        self.assertIn("%E6%A8%A1%E5%9E%8B", utf8_url)
        self.assertIn("%E4%BB%B7%E6%A0%BC", utf8_url)

        # 3. Exceeding redirect limit (both repeat hop and max_redirections) drains & closes fp and raises HTTPError(..., None)
        class _CountingFp:
            def __init__(self) -> None:
                self.read_sizes: list[int] = []
                self.closed = False

            def read(self, n: int = -1) -> bytes:
                self.read_sizes.append(n)
                return b"y" * (n if n > 0 else 1024)

            def close(self) -> None:
                self.closed = True

        handler = hc.SafeHttpsRedirectHandler()
        pub_info = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("104.18.2.3", 443))]
        deadline = time.monotonic() + 5.0

        # Case A: max_redirections exceeded
        req_max = urllib.request.Request("https://openrouter.ai/step3")
        setattr(req_max, "_wall_deadline", deadline)
        setattr(req_max, "_redirect_count", hc.MAX_REDIRECTS)
        fp_max = _CountingFp()
        with mock.patch("socket.getaddrinfo", return_value=pub_info):
            with self.assertRaises(urllib.error.HTTPError) as exc_max:
                handler.http_error_302(req_max, fp_max, 302, "Found", {"location": "https://cdn.openrouter.ai/step4"})
        self.assertIsNot(exc_max.exception.fp, fp_max)
        self.assertTrue(exc_max.exception.fp is None or isinstance(exc_max.exception.fp, io.BytesIO))
        self.assertEqual(fp_max.read_sizes, [hc.MAX_REDIRECT_DRAIN_BYTES])
        self.assertTrue(fp_max.closed)

        # Case B: repeat URL exceeded
        req_rep = urllib.request.Request("https://openrouter.ai/loop")
        setattr(req_rep, "_wall_deadline", deadline)
        setattr(req_rep, "redirect_dict", {"https://cdn.openrouter.ai/target": 1})
        fp_rep = _CountingFp()
        with mock.patch("socket.getaddrinfo", return_value=pub_info):
            with self.assertRaises(urllib.error.HTTPError) as exc_rep:
                handler.http_error_302(req_rep, fp_rep, 302, "Found", {"location": "https://cdn.openrouter.ai/target"})
        self.assertIsNot(exc_rep.exception.fp, fp_rep)
        self.assertTrue(exc_rep.exception.fp is None or isinstance(exc_rep.exception.fp, io.BytesIO))
        self.assertEqual(fp_rep.read_sizes, [hc.MAX_REDIRECT_DRAIN_BYTES])
        self.assertTrue(fp_rep.closed)

        # 4. Early rejection in _resolve_redirect_target (ftp://) or redirect_request (SSRF) must close fp
        fp_ftp = _CountingFp()
        with self.assertRaises(urllib.error.HTTPError):
            handler.http_error_302(base_req, fp_ftp, 302, "Found", {"location": "ftp://files.example.com/a"})
        self.assertTrue(fp_ftp.closed)

        fp_ssrf = _CountingFp()
        with self.assertRaises(ValueError):
            handler.http_error_302(base_req, fp_ssrf, 302, "Found", {"location": "https://127.0.0.1/internal"})
        self.assertTrue(fp_ssrf.closed)

        # 5. Proxy scheme ValueError is classified accurately (not as generic response validation failure)
        from server_core.pricing import fetchers as pfetch

        self.assertEqual(
            pfetch._classify_upstream_failure(ValueError("不支持的 HTTPS 代理协议: socks5")),
            "不支持的 HTTPS 代理协议",
        )
