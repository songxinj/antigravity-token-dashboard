"""Integration tests for live pricing sync, FX fallback, settings persistence, and shared catalog loading."""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import server
from tests.helpers.db_fixtures import http_request


class ServerPricingBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.out_dir = (Path(self.tmp_dir.name) / "data").resolve()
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
        return http_request(self.port, method, path, body=body, headers=headers)

    @staticmethod
    def _mock_resp(payload: dict[str, object]) -> mock.MagicMock:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        cm = mock.MagicMock()
        cm.__enter__.return_value = io.BytesIO(raw)
        cm.__exit__.return_value = False
        return cm


class PricingAndSettingsTests(ServerPricingBase):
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

        same_orig = {"Sec-Fetch-Site": "same-origin"}
        server.PRICING_SYNC_LOCK.acquire()
        try:
            st_busy, _, _ = self._req("POST", "/api/pricing/sync", headers=same_orig)
            self.assertEqual(st_busy, 409)
        finally:
            server.PRICING_SYNC_LOCK.release()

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

        with mock.patch("server.spricing.sync_live_pricing", return_value={"ok": False, "error": "unreachable"}):
            st_bad, _, _ = self._req("POST", "/api/pricing/sync", headers=same_orig)
            self.assertEqual(st_bad, 502)

    def test_sync_cross_process_lock_timeout_returns_409_not_500(self) -> None:
        with mock.patch("server._get_run_collect", return_value=mock.Mock(side_effect=TimeoutError("lock timeout"))):
            st, _, raw = self._req("POST", "/api/sync", headers={"Sec-Fetch-Site": "same-origin"})
            self.assertEqual(st, 409)
            body = json.loads(raw.decode("utf-8"))
            self.assertFalse(body["ok"])
            self.assertIn("采集", body["error"])

    def test_settings_api_persistence_validation_and_security(self) -> None:
        st0, _, raw0 = self._req("GET", "/api/settings")
        self.assertEqual(st0, 200)
        body0 = json.loads(raw0.decode("utf-8"))
        self.assertTrue(body0["ok"])
        self.assertFalse(body0["exists"])

        st_cs_g, _, _ = self._req("GET", "/api/settings", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(st_cs_g, 403)
        st_cs_p, _, _ = self._req("POST", "/api/settings", body=b"{}", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(st_cs_p, 403)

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

        st2, _, raw2 = self._req("GET", "/api/settings")
        self.assertEqual(st2, 200)
        res2 = json.loads(raw2.decode("utf-8"))
        self.assertTrue(res2["exists"])
        self.assertEqual(res2["settings"]["pricing"]["overrides"]["Gemini 4 Neon"]["input"], 2.5)
        self.assertEqual(res2["settings"]["ui"]["pageSize"], 50)

        st_bad, _, _ = self._req(
            "POST",
            "/api/settings",
            body=b"[1,2,3]",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(st_bad, 400)

    def test_sync_sqlite_only_and_inline_meta_response(self) -> None:
        import collect

        collect.build_dashboard_sqlite(
            self.out_dir / collect.DB_FILENAME,
            {
                "generated_at": "2026-12-17T22:00:00+08:00",
                "root": "C:/test",
                "models": ["Gemini 4 Neon"],
                "tools": [],
                "conversations": [{"id": "c1", "title": "sync test"}],
                "records": [[1795000000, 0, 0, 100, 100, 100, 1.0, 0]],
                "tool_calls": [],
            },
        )
        seen_kwargs: list[dict[str, object]] = []
        state = {"unchanged": False}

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
                "unchanged": state["unchanged"],
            }

        with mock.patch("server._get_run_collect", return_value=fake_collect):
            st, _, raw = self._req("POST", "/api/sync", headers={"Sec-Fetch-Site": "same-origin"})
            self.assertEqual(st, 200)
            self.assertNotIn("write_offline", seen_kwargs[-1])
            body = json.loads(raw.decode("utf-8"))
            self.assertTrue(body["ok"])
            self.assertIn("meta", body)
            self.assertTrue(body["meta"]["ok"])
            self.assertIn("data_version", body["meta"])
            self.assertIsNotNone(body["meta"].get("last_sync_ms"))

            state["unchanged"] = True
            st2, _, raw2 = self._req("POST", "/api/sync", headers={"Sec-Fetch-Site": "same-origin"})
            self.assertEqual(st2, 200)
            body2 = json.loads(raw2.decode("utf-8"))
            self.assertTrue(body2["unchanged"])
            self.assertNotIn("meta", body2)

    def test_shared_pricing_catalog_loaded_by_backend(self) -> None:
        from server_core import pricing as sp
        from server_core.pricing import catalog as pcat

        self.assertTrue(sp._SHARED_CATALOG, "server_core.pricing should load assets/app/pricing-catalog.js")
        self.assertIn("Gemini 4 Neon", sp.DEFAULT_SYNC_FAMILIES)
        self.assertFalse(any("tiered" in f.lower() for f in pcat.FALLBACK_SYNC_FAMILIES))
        neon_cands = sp.resolve_openrouter_candidates("Gemini 4 Neon")
        self.assertTrue(neon_cands and neon_cands[0] == "google/gemini-4-neon")
        claude_55 = sp.resolve_openrouter_candidates("Claude Opus 5.5")
        self.assertEqual(claude_55[0], "anthropic/claude-opus-5.5")

        # Tier stripping: all tiers & Tiered variants map to the exact same canonical model candidates
        self.assertEqual(pcat._strip_pricing_tier_suffixes("Gemini 4 Hydrogen Tiered (High)"), "Gemini 4 Hydrogen")
        self.assertEqual(pcat._strip_pricing_tier_suffixes("Gemini 3.8 Flash (Tiered)"), "Gemini 3.8 Flash")
        self.assertEqual(pcat._strip_pricing_tier_suffixes("Gemini Lithium (XHigh)"), "Gemini Lithium")
        self.assertEqual(pcat._strip_pricing_tier_suffixes("gemini-4-helium-xhigh"), "gemini-4-helium")
        self.assertEqual(
            sp.resolve_openrouter_candidates("Gemini 4 Hydrogen Tiered (High)"),
            sp.resolve_openrouter_candidates("Gemini 4 Hydrogen"),
        )
        self.assertEqual(
            sp.resolve_openrouter_candidates("Gemini 3.8 Flash (Tiered)"),
            sp.resolve_openrouter_candidates("Gemini 3.8 Flash"),
        )

        # L1/L2 Helium, Orchestrator (Carbon), and generalized future codename / Claude / GPT derivation
        helium_cands = sp.resolve_openrouter_candidates("Gemini Helium")
        self.assertEqual(helium_cands, ["google/gemini-helium", "google/gemini-4-helium", "~google/gemini-helium-latest"])
        self.assertIn("google/gemini-4-carbon", sp.resolve_openrouter_candidates("Orchestrator (Carbon)"))
        self.assertEqual(
            sp.resolve_openrouter_candidates("Gemini Lithium (XHigh)"),
            ["google/gemini-lithium", "google/gemini-4-lithium", "~google/gemini-lithium-latest"],
        )
        self.assertEqual(
            sp.resolve_openrouter_candidates("Gemini 5 Krypton (Max)"),
            ["google/gemini-krypton", "google/gemini-5-krypton", "google/gemini-4-krypton", "~google/gemini-krypton-latest"],
        )
        self.assertEqual(
            sp.resolve_openrouter_candidates("Claude Opus 6.0 (Thinking)"),
            ["anthropic/claude-opus-6.0", "anthropic/claude-opus-6-0", "anthropic/claude-6.0-opus", "anthropic/claude-6-0-opus"],
        )
        self.assertEqual(
            sp.resolve_openrouter_candidates("Orchestrator (Krypton)"),
            ["google/gemini-krypton", "google/gemini-4-krypton", "~google/gemini-krypton-latest"],
        )
        self.assertEqual(
            sp.resolve_openrouter_candidates("GPT 5.2 (High)"),
            ["openai/gpt-5.2", "openai/gpt-5-2"],
        )

    def test_openrouter_l1_l2_l3_display_name_fallback_and_variant_exclusion(self) -> None:
        from server_core import pricing as sp

        catalog_payload = {
            "data": [
                {
                    "id": "google/gemini-helium",
                    "name": "Google: Gemini Helium",
                    "pricing": {"prompt": "0.0000015", "input_cache_read": "0.000000075", "completion": "0.0000075"},
                },
                {
                    "id": "google/gemini-5-krypton",
                    "name": "Google: Gemini 5 Krypton",
                    "pricing": {"prompt": "0.000002", "input_cache_read": "0.0000001", "completion": "0.00001"},
                },
                {
                    "id": "anthropic/claude-6-0-opus",
                    "name": "Anthropic: Claude Opus 6.0",
                    "pricing": {"prompt": "0.000005", "input_cache_read": "0.0000005", "completion": "0.000025"},
                },
                {
                    "id": "acme/super-alpha:batch",
                    "name": "Acme: Super Alpha",
                    "pricing": {"prompt": "0.0000001", "completion": "0.0000002"},
                },
                {
                    "id": "acme/super-alpha-v1",
                    "name": "Acme: Super Alpha",
                    "pricing": {"prompt": "0.000003", "input_cache_read": "0.0000003", "completion": "0.000012"},
                },
                {
                    "id": "acme/nebula-custom-id",
                    "name": "Acme: Nebula Core",
                    "pricing": {"prompt": "0.0000025", "input_cache_read": "0.00000025", "completion": "0.00001"},
                },
            ]
        }

        def fake_opener(_req, timeout=6.0):
            return self._mock_resp(catalog_payload)

        res = sp.fetch_live_model_prices(
            [
                "Gemini Helium (XHigh)",
                "Gemini 5 Krypton (Max)",
                "Claude Opus 6.0 (Thinking)",
                "Super Alpha (High)",
                "Nebula 4 Core (Low)",
            ],
            opener=fake_opener,
        )
        self.assertEqual(res["matched_count"], 5)
        self.assertEqual(
            res["prices"]["Gemini Helium (XHigh)"],
            {"input": 1.5, "cache": 0.075, "output": 7.5, "remote_id": "google/gemini-helium"},
        )
        self.assertEqual(res["prices"]["Gemini 5 Krypton (Max)"]["remote_id"], "google/gemini-5-krypton")
        self.assertEqual(res["prices"]["Claude Opus 6.0 (Thinking)"]["remote_id"], "anthropic/claude-6-0-opus")
        # L3 display-name fallback skips `:batch` variant and matches canonical entry without leaking `name`
        self.assertEqual(
            res["prices"]["Super Alpha (High)"],
            {"input": 3.0, "cache": 0.3, "output": 12.0, "remote_id": "acme/super-alpha-v1"},
        )
        # L3 versionless equivalence matches `Nebula 4 Core (Low)` -> `Acme: Nebula Core`
        self.assertEqual(res["prices"]["Nebula 4 Core (Low)"]["remote_id"], "acme/nebula-custom-id")
