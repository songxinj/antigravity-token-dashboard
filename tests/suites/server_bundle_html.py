"""Integration tests for in-memory CSS/JS bundling, HTML template assembly, CSP headers, and SSRF guards."""

from __future__ import annotations

import gzip
import json
import re
import socket
import tempfile
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import server
from tests.suites.server_pricing_bundle import ServerPricingBase


class BundleAndHtmlTests(ServerPricingBase):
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
        st, hdrs, raw_html = self._req("GET", "/index.html")
        self.assertEqual(st, 200)
        html_text = raw_html.decode("utf-8")
        self.assertIn("assets/bundle.css?v=", html_text)
        self.assertIn("assets/bundle.js?v=", html_text)
        self.assertNotIn('src="assets/charts.js"', html_text)
        etag_html = hdrs.get("etag")
        self.assertTrue(etag_html)

        st_304, _, body_304 = self._req("GET", "/index.html", headers={"If-None-Match": etag_html or ""})
        self.assertEqual(st_304, 304)
        self.assertEqual(body_304, b"")

        st_raw, _, raw_orig = self._req("GET", "/index.html?raw=1")
        self.assertEqual(st_raw, 200)
        orig_text = raw_orig.decode("utf-8")
        self.assertRegex(orig_text, re.compile(r'<script\s+defer\s+src="assets/'))

        for path, marker in (
            ("/assets/bundle.css", b"assets/styles/tokens.css"),
            ("/assets/bundle.js", b"assets/charts.js"),
        ):
            st_b, hdrs_b, gz_b = self._req("GET", path, headers={"Accept-Encoding": "gzip"})
            self.assertEqual(st_b, 200)
            self.assertEqual(hdrs_b.get("content-encoding"), "gzip")
            plain = gzip.decompress(gz_b)
            self.assertIn(marker, plain)
            st_b304, _, _ = self._req("GET", path, headers={"If-None-Match": hdrs_b.get("etag") or ""})
            self.assertEqual(st_b304, 304)

    def test_modular_html_templates_and_strict_script_csp(self) -> None:
        from server_core import html_assembler as ha

        self.assertTrue(ha.has_modular_templates(server.BASE_DIR))
        self.assertFalse((server.BASE_DIR / "index.html").exists())
        assembled_html, used_rels = ha.assemble_html(server.BASE_DIR)
        self.assertGreaterEqual(len(used_rels), 8)
        self.assertIn('id="emptySyncBtn"', assembled_html)
        self.assertNotIn('id="importJsonBtn"', assembled_html)

        st, hdrs, raw_html = self._req("GET", "/")
        self.assertEqual(st, 200)
        html_text = raw_html.decode("utf-8")
        self.assertIn('src="assets/theme-init.js"', html_text)
        self.assertNotIn("<script>", html_text)
        csp = hdrs.get("content-security-policy") or ""
        self.assertIn("script-src 'self';", csp)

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

        st_h, _, raw_h = self._req("HEAD", "/api/health", headers={"Host": "evil.example"})
        self.assertEqual(st_h, 403)
        self.assertEqual(raw_h, b"")

        with mock.patch.object(sbundle, "get_bundled_resource", side_effect=OSError("disk locked")):
            st_b, _, raw_b = self._req("GET", "/assets/bundle.js")
        self.assertEqual(st_b, 500)
        self.assertFalse(json.loads(raw_b.decode("utf-8"))["ok"])

        for bad_url in (
            "http://openrouter.ai/api/v1/models",
            "file:///etc/passwd",
            "https://127.0.0.1/api",
            "https://169.254.169.254/latest/meta-data/",
            "https://localhost:8765/api/meta",
        ):
            with self.assertRaises(ValueError):
                sp._validate_public_https_url(bad_url)

        public_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("104.18.2.3", 443))]
        with mock.patch("socket.getaddrinfo", return_value=public_addr):
            sp._validate_public_https_url("https://openrouter.ai/api/v1/models")
