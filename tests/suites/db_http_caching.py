"""Integration tests for SQLite HTTP API response LRU caching, ETag quantization, and TOCTOU guards."""

from __future__ import annotations

import gzip
import json
import tempfile
import time
import urllib.parse
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401
import server
from collector.db import build_dashboard_sqlite
from tests.helpers.db_fixtures import utc_ts
from tests.suites.db_http_routes import SqliteHttpApiBase


class SqliteHttpCachingTests(SqliteHttpApiBase):
    def test_api_lru_cache_hit_eviction_invalidation_and_submodule_order(self) -> None:
        from server_core import support as sup

        order = list(server.COLLECTOR_SUBMODULE_ORDER)
        for name in ("db", "pipeline", "query_common", "query_timelines", "query_overview", "query_conversations", "query"):
            self.assertIn(name, order)
        self.assertLess(order.index("db"), order.index("pipeline"))
        self.assertLess(order.index("pipeline"), order.index("query_common"))
        self.assertLess(order.index("query_common"), order.index("query_timelines"))
        self.assertLess(order.index("query_timelines"), order.index("query_overview"))
        self.assertLess(order.index("query_common"), order.index("query_conversations"))
        self.assertLess(order.index("query_overview"), order.index("query"))
        self.assertLess(order.index("query_conversations"), order.index("query"))

        lru = sup.ApiResponseCache(max_entries=3)
        dummy_resp = sup.CachedApiResponse('"e"', "application/json", (), b"{}", None)
        p = self.db_path.resolve()
        lru.put((p, "v1", "/api/a", ""), dummy_resp)
        lru.put((p, "v1", "/api/b", ""), dummy_resp)
        lru.put((p, "v1", "/api/c", ""), dummy_resp)
        self.assertIsNotNone(lru.get((p, "v1", "/api/a", "")))
        lru.put((p, "v1", "/api/d", ""), dummy_resp)
        self.assertEqual(lru.stats()["size"], 3)
        self.assertIsNone(lru.get((p, "v1", "/api/b", "")))
        self.assertIsNotNone(lru.get((p, "v1", "/api/a", "")))

        server.API_RESPONSE_CACHE.clear()
        url = f"/api/overview?preset=all&tz_offset=-480&now_ts={self.now_ts}"
        st1, _, b1 = self._req("GET", url, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st1, 200)
        stats_after_1 = server.API_RESPONSE_CACHE.stats()
        self.assertEqual(stats_after_1["misses"], 1)
        self.assertEqual(stats_after_1["hits"], 0)

        with mock.patch.object(server._COLLECT_MODULE, "query_overview", side_effect=AssertionError("should hit LRU")):
            st2, _, b2 = self._req("GET", url, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st2, 200)
        self.assertEqual(b1, b2)
        self.assertEqual(server.API_RESPONSE_CACHE.stats()["hits"], 1)

        self.payload["generated_at"] = "2026-11-27T17:00:00+08:00"
        time.sleep(0.02)
        new_ver = build_dashboard_sqlite(self.db_path, self.payload)
        st3, _, b3 = self._req("GET", url, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st3, 200)
        self.assertEqual(json.loads(gzip.decompress(b3).decode("utf-8"))["data_version"], new_ver)

    def test_canonical_cache_keys_now_ts_quantization_csv_skip_and_sync_toctou(self) -> None:
        server.API_RESPONSE_CACHE.clear()

        st1, h1, _ = self._req("GET", f"/api/overview?preset=all&tz_offset=-480&now_ts={self.now_ts}")
        self.assertEqual(st1, 200)
        with mock.patch.object(server._COLLECT_MODULE, "query_overview", side_effect=AssertionError("must hit LRU")):
            st2, h2, _ = self._req("GET", f"/api/overview?preset=all&tz_offset=-480&now_ts={self.now_ts + 777}")
        self.assertEqual(st2, 200)
        self.assertEqual(h1.get("etag"), h2.get("etag"))
        st304, _, _ = self._req(
            "GET",
            f"/api/overview?preset=all&tz_offset=-480&now_ts={self.now_ts + 999}",
            headers={"If-None-Match": h1.get("etag") or ""},
        )
        self.assertEqual(st304, 304)

        st_c1, hc1, _ = self._req("GET", f"/api/conversations?preset=all&now_ts={self.now_ts}")
        self.assertEqual(st_c1, 200)
        with mock.patch.object(server._COLLECT_MODULE, "query_conversations", side_effect=AssertionError("must hit LRU")):
            st_c2, hc2, _ = self._req("GET", f"/api/conversations?preset=all&now_ts={self.now_ts + 555}")
        self.assertEqual(st_c2, 200)
        self.assertEqual(hc1.get("etag"), hc2.get("etag"))

        day_s = utc_ts(2026, 11, 27, 0, 0, 0, -480)
        day_e = utc_ts(2026, 11, 28, 0, 0, 0, -480)
        t_bucket = (self.now_ts // 60) * 60
        # Implicit now_ts (real browser queries without explicit now_ts param) quantizes to 60s buckets & hits LRU.
        with mock.patch("collector.queries.params.time.time", return_value=t_bucket + 5):
            st_t1, ht1, _ = self._req(
                "GET", f"/api/overview?preset=today&start={day_s}&end={day_e}&tz_offset=-480"
            )
        self.assertEqual(st_t1, 200)
        with (
            mock.patch("collector.queries.params.time.time", return_value=t_bucket + 55),
            mock.patch.object(server._COLLECT_MODULE, "query_overview", side_effect=AssertionError("must hit 60s bucket")),
        ):
            st_t2, ht2, _ = self._req(
                "GET", f"/api/overview?preset=today&start={day_s}&end={day_e}&tz_offset=-480"
            )
        self.assertEqual(st_t2, 200)
        self.assertEqual(ht1.get("etag"), ht2.get("etag"))
        with mock.patch("collector.queries.params.time.time", return_value=t_bucket + 65):
            st_t3, ht3, _ = self._req(
                "GET", f"/api/overview?preset=today&start={day_s}&end={day_e}&tz_offset=-480"
            )
        self.assertEqual(st_t3, 200)
        self.assertNotEqual(ht1.get("etag"), ht3.get("etag"))

        # Explicit now_ts within the same 60s bucket MUST NOT collide on stale cache keys (P1-13).
        st_ex1, hex1, _ = self._req(
            "GET", f"/api/overview?preset=today&start={day_s}&end={day_e}&tz_offset=-480&now_ts={t_bucket + 5}"
        )
        st_ex2, hex2, _ = self._req(
            "GET", f"/api/overview?preset=today&start={day_s}&end={day_e}&tz_offset=-480&now_ts={t_bucket + 55}"
        )
        self.assertEqual(st_ex1, 200)
        self.assertEqual(st_ex2, 200)
        self.assertNotEqual(hex1.get("etag"), hex2.get("etag"))

        _, hd1, _ = self._req("GET", f"/api/overview?preset=today&preset=7d&tz_offset=-480&now_ts={t_bucket}")
        _, hd2, _ = self._req("GET", f"/api/overview?preset=7d&preset=today&tz_offset=-480&now_ts={t_bucket}")
        self.assertNotEqual(hd1.get("etag"), hd2.get("etag"))

        size_before = server.API_RESPONSE_CACHE.stats()["size"]
        st_csv, _, _ = self._req("GET", "/api/export/conversations.csv?preset=all&tz_offset=-480")
        self.assertEqual(st_csv, 404)
        self.assertEqual(server.API_RESPONSE_CACHE.stats()["size"], size_before)

        server.API_RESPONSE_CACHE.clear()
        orig_overview = server._COLLECT_MODULE.query_overview

        def toctou_overview(db_path, params):
            res = dict(orig_overview(db_path, params))
            res["data_version"] = "v2-raced-version"
            return res

        with mock.patch.object(server._COLLECT_MODULE, "query_overview", side_effect=toctou_overview):
            st_race, _, raw_race = self._req("GET", "/api/overview?preset=all&tz_offset=-480")
        self.assertEqual(st_race, 200)
        self.assertEqual(json.loads(raw_race.decode("utf-8"))["data_version"], "v2-raced-version")
        self.assertEqual(server.API_RESPONSE_CACHE.stats()["size"], 0)

    def test_scoped_heatmap_explicit_bounds_exclude_workspace_and_single_day_all_cache(self) -> None:
        server.API_RESPONSE_CACHE.clear()

        old_s = utc_ts(2026, 11, 10, 0, 0, 0, -480)
        old_e = utc_ts(2026, 11, 11, 0, 0, 0, -480)
        st_hm, _, raw_hm = self._req(
            "GET",
            f"/api/overview?preset=7d&start={old_s}&end={old_e}&heatmap_scope=7d&tz_offset=-480&now_ts={self.now_ts}",
        )
        self.assertEqual(st_hm, 200)
        body_hm = json.loads(raw_hm.decode("utf-8"))
        self.assertEqual(body_hm["kpi"]["total"], 0)
        self.assertGreater(body_hm["heatmap"]["total"], 0)

        st_m, _, raw_m = self._req("GET", "/api/meta")
        self.assertEqual(st_m, 200)
        ws_names = [w["name"] for w in json.loads(raw_m.decode("utf-8"))["workspaces"]]
        self.assertGreaterEqual(len(ws_names), 2)
        keep_ws = ws_names[0]
        excl_qs = "&".join(f"exclude_workspace={urllib.parse.quote(w)}" for w in ws_names[1:])
        st_inc, h_inc, raw_inc = self._req(
            "GET",
            f"/api/overview?preset=all&workspace={urllib.parse.quote(keep_ws)}&tz_offset=-480&now_ts={self.now_ts}",
        )
        st_exc, h_exc, raw_exc = self._req(
            "GET",
            f"/api/overview?preset=all&{excl_qs}&tz_offset=-480&now_ts={self.now_ts}",
        )
        self.assertEqual(st_inc, 200)
        self.assertEqual(st_exc, 200)
        inc_total = json.loads(raw_inc.decode("utf-8"))["kpi"]["total"]
        exc_total = json.loads(raw_exc.decode("utf-8"))["kpi"]["total"]
        self.assertGreater(inc_total, 0)
        self.assertEqual(inc_total, exc_total)
        self.assertNotEqual(h_inc.get("etag"), h_exc.get("etag"))

        with tempfile.TemporaryDirectory() as tmp:
            single_db = Path(tmp) / "dashboard.sqlite"
            today_ts = utc_ts(2026, 11, 27, 9, 15, 0, -480)
            single_payload = {
                "generated_at": "2026-11-27T10:00:00+08:00",
                "root": tmp,
                "models": ["Gemini 4 Neon (High)"],
                "tools": [],
                "conversations": [{"id": "c-today", "title": "Today Only", "workspace": "ws-a"}],
                "records": [[today_ts, 0, 0, 1000, 200, 300, 2.0, 0]],
                "tool_calls": [],
            }
            build_dashboard_sqlite(single_db, single_payload)
            orig_out = self.httpd.out_dir
            self.httpd.out_dir = Path(tmp)
            server.API_RESPONSE_CACHE.clear()
            try:
                t0 = utc_ts(2026, 11, 27, 9, 30, 0, -480)
                st1, h1, b1 = self._req("GET", f"/api/overview?preset=all&tz_offset=-480&now_ts={t0}")
                st2, h2, b2 = self._req("GET", f"/api/overview?preset=all&tz_offset=-480&now_ts={t0 + 3600}")
                self.assertEqual(st1, 200)
                self.assertEqual(st2, 200)
                self.assertEqual(json.loads(b1.decode("utf-8"))["trend"]["mode"], "today")
                self.assertEqual(json.loads(b2.decode("utf-8"))["trend"]["mode"], "today")
                self.assertNotEqual(h1.get("etag"), h2.get("etag"))
                st3, _, _ = self._req(
                    "GET",
                    f"/api/overview?preset=all&tz_offset=-480&now_ts={t0 + 3600}",
                    headers={"If-None-Match": h1.get("etag") or ""},
                )
                self.assertEqual(st3, 200)
            finally:
                self.httpd.out_dir = orig_out
                server.API_RESPONSE_CACHE.clear()

    def test_scoped_heatmap_lru_reused_across_presets_and_invalidated_on_version_change(self) -> None:
        from collector.queries import heatmap_cache as hcache
        from collector.queries import overview as qov
        from collector.queries.filters import QueryParams
        from server_core import api as sapi
        from server_core import support as sup

        hcache.clear_heatmap_cache()
        p_today = QueryParams(preset="today", heatmap_scope="all", tz_offset=-480, now_ts=self.now_ts)
        p_7d = QueryParams(preset="7d", heatmap_scope="all", tz_offset=-480, now_ts=self.now_ts)
        p_all = QueryParams(preset="all", heatmap_scope="all", tz_offset=-480, now_ts=self.now_ts)

        r1 = qov.query_overview(self.db_path, p_today)
        self.assertEqual(hcache.get_heatmap_cache_stats()["misses"], 1)
        r1["heatmap"]["matrix"][0][0] = 999_999_999  # Mutating caller copy must not corrupt cache

        with mock.patch.object(qov, "_query_scoped_heatmap", side_effect=AssertionError("heatmap LRU must hit")):
            r2 = qov.query_overview(self.db_path, p_7d)
        self.assertEqual(hcache.get_heatmap_cache_stats()["hits"], 1)
        self.assertNotEqual(r2["heatmap"]["matrix"][0][0], 999_999_999)

        # Cold cache warmed via preset=all reuse avoids scoped query on subsequent preset=today
        hcache.clear_heatmap_cache()
        qov.query_overview(self.db_path, p_all)
        with mock.patch.object(qov, "_query_scoped_heatmap", side_effect=AssertionError("warmed LRU must hit")):
            qov.query_overview(self.db_path, p_today)

        # Rebuild DB with a new data_version -> heatmap cache auto-invalidates
        self.payload["generated_at"] = "2026-11-27T18:30:00+08:00"
        time.sleep(0.02)
        new_ver = build_dashboard_sqlite(self.db_path, self.payload)
        before_misses = hcache.get_heatmap_cache_stats()["misses"]
        r3 = qov.query_overview(self.db_path, p_today)
        self.assertEqual(r3["data_version"], new_ver)
        self.assertEqual(hcache.get_heatmap_cache_stats()["misses"], before_misses + 1)

        # finalize_sync_response reports max(stats_elapsed, duration_ms) and primes DB version cache
        sup.invalidate_db_version_cache(self.db_path)
        sync_payload, sync_elapsed = sapi.finalize_sync_response(
            {
                "generated_at": self.payload["generated_at"], "conversations": 1, "records": 1,
                "total": 100, "elapsed_ms": 10, "data_version": new_ver, "unchanged": False,
            },
            sync_mode="incremental", duration_ms=55, out_dir=self.out_dir,
            get_module_and_sig=lambda: (server._COLLECT_MODULE, None),
        )
        self.assertEqual(sync_elapsed, 55)
        self.assertEqual(sync_payload["elapsed_ms"], 55)
        with mock.patch.object(server._COLLECT_MODULE, "read_dashboard_meta_quick", side_effect=AssertionError("primed version cache must hit")):
            self.assertEqual(sup.get_dashboard_data_version(self.db_path, server._COLLECT_MODULE), new_ver)

        # prime_db_version_cache must evict stale API_RESPONSE_CACHE entries when data_version drifts (e.g. external CLI + unchanged=True)
        resolved_db = self.db_path.resolve()
        stale_key = (resolved_db, new_ver, "", "/api/meta", "", "")
        sup.API_RESPONSE_CACHE.put(stale_key, sup.CachedApiResponse('"old"', "application/json", (), b"{}", None))
        sup.prime_db_version_cache(self.db_path, "v-external-cli-next")
        self.assertIsNone(sup.API_RESPONSE_CACHE.get(stale_key))
        sup.invalidate_db_version_cache(self.db_path)

        # Boolean elapsed_ms values must not be coerced to 1/0 over real duration_ms
        _, bool_elapsed = sapi.finalize_sync_response(
            {
                "generated_at": self.payload["generated_at"], "conversations": 1, "records": 1,
                "total": 100, "elapsed_ms": True, "data_version": new_ver, "unchanged": True,
            },
            sync_mode="incremental", duration_ms=17, out_dir=self.out_dir,
            get_module_and_sig=lambda: (server._COLLECT_MODULE, None),
        )
        self.assertEqual(bool_elapsed, 17)

    def test_probe_locked_sqlite_uses_sqlite_file_uri_and_surfaces_transient_lock(self) -> None:
        import sqlite3
        from collector.core import sqlite_io
        from server_core import cache as scache

        resolved = self.db_path.resolve()
        fake_uri = "file:////server/share/dashboard.sqlite"
        with (
            mock.patch.object(sqlite_io, "_sqlite_file_uri", return_value=fake_uri) as m_uri,
            mock.patch.object(sqlite3, "connect", side_effect=sqlite3.OperationalError("database is locked")) as m_conn,
        ):
            with self.assertRaises(scache.TransientFileLockError):
                scache._probe_locked_sqlite(resolved)
        m_uri.assert_called_once_with(resolved)
        m_conn.assert_called_once_with(f"{fake_uri}?mode=ro", uri=True, timeout=0.1)
