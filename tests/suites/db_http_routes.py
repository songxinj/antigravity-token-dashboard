"""Integration tests for SQLite HTTP API routes, gzip/ETag/304, security validation, and collect fast-path."""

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
from collector.db import (
    DB_FILENAME,
    build_dashboard_sqlite,
    is_dashboard_sqlite_fresh,
)
from collector.models import KIND_REGULAR
from tests.helpers.db_fixtures import build_rich_payload, http_request


class SqliteHttpApiBase(unittest.TestCase):
    """Shared HTTP server fixture backed by a multi-conversation dashboard.sqlite."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.out_dir = Path(self.tmp_dir.name) / "data"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.payload, self.now_ts = build_rich_payload()
        for i in range(12):
            idx = len(self.payload["conversations"])
            self.payload["conversations"].append(
                {
                    "id": f"extra-conv-{i:02d}",
                    "title": f"扩展验证会话条目编号 {i:02d} —— 用于测试 gzip 压缩与分页",
                    "workspace": "demo-workspace",
                    "workspace_path": "d:/demo-workspace",
                    "parent": "",
                    "agent": "",
                    "user_msgs": 2,
                    "first_ts": self.now_ts - 3600,
                    "last_ts": self.now_ts - 60 * i,
                    "ctx_limit": 256_000,
                    "compactions": 0,
                }
            )
            self.payload["records"].append(
                [self.now_ts - 60 * i, idx, 0, 1200 + i, 2400, 300, 2.5, KIND_REGULAR]
            )
        self.db_path = self.out_dir / DB_FILENAME
        self.data_version = build_dashboard_sqlite(self.db_path, self.payload)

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
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        return http_request(self.port, method, path, headers=headers)


class SqliteHttpRoutesTests(SqliteHttpApiBase):
    def test_all_sqlite_routes_gzip_etag_304_and_invalidation(self) -> None:
        st, hdrs, raw = self._req("GET", "/api/meta", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("cache-control"), "no-cache")
        self.assertEqual(hdrs.get("vary"), "Accept-Encoding")
        etag_meta = hdrs.get("etag")
        self.assertTrue(etag_meta)
        body = gzip.decompress(raw) if hdrs.get("content-encoding") == "gzip" else raw
        meta = json.loads(body.decode("utf-8"))
        self.assertTrue(meta["ok"])
        self.assertEqual(meta["data_version"], self.data_version)

        st304, _, b304 = self._req("GET", "/api/meta", headers={"If-None-Match": etag_meta or ""})
        self.assertEqual(st304, 304)
        self.assertEqual(b304, b"")

        ov_url = f"/api/overview?preset=all&tz_offset=-480&now_ts={self.now_ts}"
        st_ov, hdrs_ov, raw_ov = self._req("GET", ov_url, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st_ov, 200)
        self.assertEqual(hdrs_ov.get("content-encoding"), "gzip")
        ov = json.loads(gzip.decompress(raw_ov).decode("utf-8"))
        self.assertTrue(ov["ok"])
        self.assertEqual(ov["kpi"]["requests"], len(self.payload["records"]))

        st_ov_304, _, _ = self._req("GET", ov_url, headers={"If-None-Match": hdrs_ov.get("etag") or ""})
        self.assertEqual(st_ov_304, 304)

        cv_url = "/api/conversations?preset=all&tz_offset=-480&page=1&page_size=5&sort=total&dir=desc"
        st_cv, hdrs_cv, raw_cv = self._req("GET", cv_url, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st_cv, 200)
        body_cv = gzip.decompress(raw_cv) if hdrs_cv.get("content-encoding") == "gzip" else raw_cv
        cv_data = json.loads(body_cv.decode("utf-8"))
        self.assertEqual(len(cv_data["items"]), 5)
        self.assertGreater(cv_data["total"], 10)

        det_url = "/api/conversations/conv-root-1?preset=all&tz_offset=-480&rollup=1"
        st_d, hdrs_d, raw_d = self._req("GET", det_url, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st_d, 200)
        body_d = gzip.decompress(raw_d) if hdrs_d.get("content-encoding") == "gzip" else raw_d
        det = json.loads(body_d.decode("utf-8"))
        self.assertTrue(det["ok"])
        self.assertEqual(det["conv"]["id"], "conv-root-1")
        st_d304, _, _ = self._req("GET", det_url, headers={"If-None-Match": hdrs_d.get("etag") or ""})
        self.assertEqual(st_d304, 304)

        st_csv, hdrs_csv, raw_csv = self._req(
            "GET",
            "/api/export/conversations.csv?preset=all&tz_offset=-480",
            headers={"Accept-Encoding": "gzip"},
        )
        self.assertEqual(st_csv, 200)
        self.assertIn("text/csv", hdrs_csv.get("content-type", ""))
        self.assertIn("attachment;", hdrs_csv.get("content-disposition", ""))
        csv_bytes = gzip.decompress(raw_csv) if hdrs_csv.get("content-encoding") == "gzip" else raw_csv
        self.assertTrue(csv_bytes.startswith(b"\xef\xbb\xbf"))
        self.assertIn("'=CMD|", csv_bytes.decode("utf-8-sig"))

        st_hm, _, raw_hm = self._req(
            "GET",
            f"/api/overview?preset=today&heatmap_scope=all&tz_offset=-480&now_ts={self.now_ts}",
        )
        self.assertEqual(st_hm, 200)
        ov_hm = json.loads(raw_hm.decode("utf-8"))
        self.assertEqual(ov_hm["heatmap"]["scope"], "all")
        self.assertGreater(ov_hm["heatmap"]["total"], ov_hm["kpi"]["total"])
        self.assertGreater(ov_hm["heatmap"]["req_total"], ov_hm["kpi"]["requests"])
        self.assertGreater(ov_hm["heatmap"]["active_days"], 1)
        self.assertFalse(ov_hm["heatmap"]["is_single_day"])

        st_hm_follow, _, raw_hm_follow = self._req(
            "GET",
            f"/api/overview?preset=today&heatmap_scope=follow&tz_offset=-480&now_ts={self.now_ts}",
        )
        self.assertEqual(st_hm_follow, 200)
        ov_hm_f = json.loads(raw_hm_follow.decode("utf-8"))
        self.assertEqual(ov_hm_f["heatmap"]["scope"], "follow")
        self.assertEqual(ov_hm_f["heatmap"]["total"], ov_hm_f["kpi"]["total"])
        self.assertTrue(ov_hm_f["heatmap"]["is_single_day"])

        st_def_ps, _, raw_def_ps = self._req("GET", "/api/conversations?preset=all&tz_offset=-480")
        self.assertEqual(st_def_ps, 200)
        self.assertEqual(json.loads(raw_def_ps.decode("utf-8"))["page_size"], 10)

        self.payload["generated_at"] = "2026-11-27T16:00:00+08:00"
        time.sleep(0.02)
        new_ver = build_dashboard_sqlite(self.db_path, self.payload)
        self.assertNotEqual(new_ver, self.data_version)
        st_new, hdrs_new, raw_new = self._req("GET", "/api/meta", headers={"If-None-Match": etag_meta or ""})
        self.assertEqual(st_new, 200)
        self.assertNotEqual(hdrs_new.get("etag"), etag_meta)
        self.assertEqual(json.loads(raw_new.decode("utf-8"))["data_version"], new_ver)

    def test_error_codes_and_security_boundaries(self) -> None:
        many_models = ",".join(str(i) for i in range(300))
        many_ws = "&".join(f"workspace=w{i}" for i in range(300))
        for bad_url in (
            "/api/overview?preset=bogus",
            "/api/overview?heatmap_scope=bogus",
            "/api/overview?start=notanint",
            "/api/overview?start=2000&end=1000",
            "/api/overview?start=2000&end=2000",
            "/api/overview?now_ts=999999999999999",
            "/api/overview?start=999999999999999",
            "/api/overview?end=999999999999999",
            "/api/overview?tz=Mars/Olympus",
            "/api/overview?tz=../etc/passwd",
            "/api/overview?tz_offset=9999",
            "/api/overview?models=0,abc",
            "/api/overview?models=999999999999",
            f"/api/overview?models={many_models}",
            f"/api/overview?{many_ws}",
            "/api/conversations?page=0",
            "/api/conversations?page=100001",
            "/api/conversations?page_size=0",
            "/api/conversations?page_size=101",
            "/api/conversations?sort=invalid_col",
            "/api/conversations?dir=sideways",
            "/api/conversations/conv-root-1?rollup=maybe",
            "/api/conversations/..%2Fsecret",
        ):
            st, _, raw = self._req("GET", bad_url)
            self.assertEqual(st, 400, msg=f"{bad_url} must return 400, got {st}")
            self.assertFalse(json.loads(raw.decode("utf-8"))["ok"])

        st_404, _, _ = self._req("GET", "/api/conversations/nonexistent-id-xyz")
        self.assertEqual(st_404, 404)

        endpoints = (
            "/api/meta",
            "/api/overview?preset=all",
            "/api/conversations?preset=all",
            "/api/conversations/conv-root-1?preset=all",
            "/api/export/conversations.csv?preset=all",
        )
        for ep in endpoints:
            for site in ("cross-site", "same-site"):
                st_cs, _, _ = self._req("GET", ep, headers={"Sec-Fetch-Site": site})
                self.assertEqual(st_cs, 403, msg=f"{ep} must block Sec-Fetch-Site: {site}")
            st_host, _, _ = self._req("GET", ep, headers={"Host": "evil.example.com"})
            self.assertEqual(st_host, 403, msg=f"{ep} must block evil Host")

        self.db_path.unlink()
        for ep in ("/api/meta", "/api/overview?preset=all", "/api/conversations?preset=all"):
            st_miss, _, _ = self._req("GET", ep)
            self.assertEqual(st_miss, 404, msg=f"{ep} must return 404 when sqlite missing")

    def test_run_collect_builds_sqlite_and_unchanged_fast_path_skips_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "antigravity"
            out = base / "out"
            (root / "conversations").mkdir(parents=True)
            tr_dir = root / "brain" / "conv-live-1" / ".system_generated" / "logs"
            tr_dir.mkdir(parents=True)
            (tr_dir / "transcript.jsonl").write_text(
                json.dumps(
                    {
                        "type": "PLANNER_RESPONSE",
                        "step_index": 1,
                        "created_at": "2026-11-27T10:00:00Z",
                        "model": "gemini-3.8-flash",
                        "usage": {"input_tokens": 1200, "cache_read_input_tokens": 800, "output_tokens": 150},
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(root)):
                s1 = collect.run_collect(root=root, out=out, verbose=False, use_cache=False)
                self.assertFalse(s1["unchanged"])
                db_p = out / DB_FILENAME
                self.assertTrue(db_p.is_file())
                self.assertTrue(s1.get("data_version"))
                db_mtime_1 = db_p.stat().st_mtime_ns
                self.assertFalse((out / "data.json").exists())
                self.assertFalse((out / "data.js").exists())

                s2 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertTrue(s2["unchanged"])
                self.assertEqual(db_p.stat().st_mtime_ns, db_mtime_1)

                db_p.unlink()
                s3 = collect.run_collect(root=root, out=out, verbose=False, use_cache=True)
                self.assertFalse(s3["unchanged"])
                self.assertTrue(db_p.is_file())
                self.assertTrue(is_dashboard_sqlite_fresh(db_p, s3["data_version"]))
