"""Open-source portability, Python 3.9 compatibility, and multi-OS user scenario tests."""

from __future__ import annotations

import ast
import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfoNotFoundError

import tests.helpers  # noqa: F401
import collect
import server
from collector.core import sqlite_io
from collector.db import DB_FILENAME
from collector.queries import conversations as qconvs
from collector.queries import params as qparams
from collector.queries import time_math as qtime
from collector.query import export_conversations_csv, parse_query_params, query_conversations, query_overview
from server_core import request_guards as rguards
from server_core import win_terminal as wt
from server_core.pricing import fetchers as pfetchers
from tests.helpers import ROOT_DIR
from tests.helpers.collect_fixtures import build_gen_blob, create_conv_db
from tests.helpers.db_fixtures import build_rich_payload
from tests.suites.server_http_security import ServerHttpBase


class OpenSourcePortabilityTests(unittest.TestCase):
    def test_python39_syntax_future_annotations_and_line_endings_across_repo(self) -> None:
        """All .py files parse under Python 3.9 grammar, avoid 3.10+ traps, and obey EOL/BOM rules."""
        py310_forbidden_attrs = frozenset({"UTC", "StrEnum", "Self", "TypeAlias", "Never", "pairwise", "batched", "bit_count"})
        py310_forbidden_mods = frozenset({"tomllib", "graphlib"})

        py_files = sorted(
            p for p in ROOT_DIR.rglob("*.py")
            if "__pycache__" not in p.parts and ".git" not in p.parts and "data" not in p.parts
        )
        self.assertGreaterEqual(len(py_files), 80)

        for path in py_files:
            raw = path.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), msg=f"UTF-8 BOM forbidden in {path}")
            self.assertNotIn(b"\r\n", raw, msg=f"CRLF forbidden in {path}")
            src = raw.decode("utf-8")
            tree = ast.parse(src, filename=str(path), feature_version=(3, 9))

            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    for kw in node.keywords:
                        self.assertNotIn(
                            kw.arg,
                            ("slots", "kw_only", "strict", "autocommit"),
                            msg=f"Python 3.10+ kwarg {kw.arg!r} in {path}:{node.lineno}",
                        )
                elif isinstance(node, ast.Attribute):
                    self.assertNotIn(
                        node.attr,
                        py310_forbidden_attrs,
                        msg=f"Python 3.10+/3.11+ attr {node.attr!r} in {path}:{node.lineno}",
                    )
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name, py310_forbidden_mods, msg=f"{path}:{node.lineno}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertNotIn(node.module, py310_forbidden_mods, msg=f"{path}:{node.lineno}")

        bat_bytes = (ROOT_DIR / "refresh.bat").read_bytes()
        sh_bytes = (ROOT_DIR / "refresh.sh").read_bytes()
        bat_bytes.decode("ascii")
        sh_bytes.decode("ascii")
        self.assertIn(b"\r\n", bat_bytes)
        self.assertNotIn(b"\n", bat_bytes.replace(b"\r\n", b""))
        self.assertNotIn(b"\r\n", sh_bytes)

    def test_cli_only_or_ide_only_user_without_default_antigravity_dir(self) -> None:
        """Users with only ~/.gemini/antigravity-cli or antigravity-ide succeed without ~/.gemini/antigravity."""
        with tempfile.TemporaryDirectory() as tmp:
            gemini_home = Path(tmp) / ".gemini"
            missing_default = gemini_home / "antigravity"
            cli_only = gemini_home / "antigravity-cli"
            out_dir = Path(tmp) / "out"

            create_conv_db(
                cli_only / "conversations" / "conv-cli-only.db",
                gen_blobs=[
                    build_gen_blob(
                        model_enum=1527,
                        mid="gemini-4-hydrogen",
                        lbl="Gemini 4 Hydrogen (Low)",
                        emb_ts=1795000900,
                        inp=1500,
                        out=300,
                    )
                ],
            )
            self.assertFalse(missing_default.exists())

            with mock.patch("collector.pipeline.os.path.expanduser", return_value=str(missing_default)):
                stats1 = collect.run_collect(root=None, out=out_dir, verbose=False, use_cache=True)
                self.assertEqual(stats1["conversations"], 1)
                self.assertEqual(stats1["records"], 1)
                self.assertFalse(stats1["unchanged"])
                self.assertTrue((out_dir / DB_FILENAME).is_file())

                stats2 = collect.run_collect(root=None, out=out_dir, verbose=False, use_cache=True)
                self.assertTrue(stats2["unchanged"])
                self.assertEqual(stats2["cache_hits"], 1)

    def test_brand_new_user_missing_all_default_roots_cli_and_launcher_flags(self) -> None:
        """--allow-missing-default-root exits 0 without clobbering existing data, while explicit --root still fails."""
        with tempfile.TemporaryDirectory() as tmp:
            empty_home = Path(tmp) / ".gemini" / "antigravity"
            out_dir = Path(tmp) / "out"
            out_dir.mkdir(parents=True)
            sentinel_db = out_dir / DB_FILENAME
            sentinel_db.write_bytes(b"existing-snapshot-preserved")

            stdout_buf = io.StringIO()
            stderr_buf = io.StringIO()
            with (
                mock.patch("os.path.expanduser", return_value=str(empty_home)),
                mock.patch("collector.pipeline.os.path.expanduser", return_value=str(empty_home)),
                mock.patch("sys.stdout", stdout_buf),
                mock.patch("sys.stderr", stderr_buf),
            ):
                # Default CLI without launcher flag returns 1
                self.assertEqual(collect.main(["--out", str(out_dir)]), 1)
                # Launcher cold-start flag returns 0 and leaves any existing snapshot untouched
                self.assertEqual(collect.main(["--out", str(out_dir), "--allow-missing-default-root"]), 0)
                self.assertEqual(sentinel_db.read_bytes(), b"existing-snapshot-preserved")
                # Explicit custom --root typo still fails with 1 even when launcher flag is present
                custom_missing = Path(tmp) / "custom-nonexistent-root"
                self.assertEqual(
                    collect.main(["--root", str(custom_missing), "--out", str(out_dir), "--allow-missing-default-root"]),
                    1,
                )

    def test_sqlite_pre_3_35_non_materialized_cte_parity(self) -> None:
        """Search, main_model sort, and CSV export work identically when SQLite < 3.35 lacks MATERIALIZED."""
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / DB_FILENAME
            payload, now_ts = build_rich_payload()
            collect.build_dashboard_sqlite(db_path, payload)
            params = parse_query_params(
                {"preset": ["all"], "search": ["root"], "sort": ["main_model"], "tz_offset": ["-480"]},
                now_ts_override=now_ts,
            )
            with mock.patch.object(qconvs, "_MATERIALIZED_HINT", ""):
                res_legacy = query_conversations(db_path, params)
                csv_legacy, _ = export_conversations_csv(db_path, params)
            with mock.patch.object(qconvs, "_MATERIALIZED_HINT", "MATERIALIZED "):
                res_modern = query_conversations(db_path, params)
                csv_modern, _ = export_conversations_csv(db_path, params)

            self.assertGreater(res_legacy["total"], 0)
            self.assertEqual(res_legacy, res_modern)
            self.assertEqual(csv_legacy, csv_modern)

    def test_iana_timezone_alias_and_partial_os_tzdb_browser_fallback(self) -> None:
        """Modern browser IANA names (e.g. Europe/Kyiv or newer zones) never 400 when tz_offset is supplied."""
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / DB_FILENAME
            payload, now_ts = build_rich_payload()
            collect.build_dashboard_sqlite(db_path, payload)

            # 1. OS has UTC + America/New_York (_has_iana_timezone_data == True), browser sends newer zone + tz_offset
            qparams._has_iana_timezone_data.cache_clear()
            p_unknown_with_off = parse_query_params(
                {"preset": ["all"], "tz": ["America/New_Future_Zone"], "tz_offset": ["420"]},
                now_ts_override=now_ts,
            )
            self.assertEqual(p_unknown_with_off.tz, "")
            self.assertEqual(p_unknown_with_off.tz_offset, 420)
            ov = query_overview(db_path, p_unknown_with_off)
            self.assertTrue(ov["ok"])

            # 2. Without tz_offset, unknown zone still raises QueryParamError
            with self.assertRaisesRegex(ValueError, "无效的 tz 参数"):
                parse_query_params({"preset": ["all"], "tz": ["America/New_Future_Zone"]})

            # 3. Alias fallback: Europe/Kyiv resolves via Europe/Kiev when primary raises ZoneInfoNotFoundError
            sentinel_tz = object()
            qtime._load_zoneinfo_cached.cache_clear()
            self.addCleanup(qtime._load_zoneinfo_cached.cache_clear)

            def fake_zi(name: str) -> object:
                if name == "Europe/Kyiv":
                    raise ZoneInfoNotFoundError(name)
                if name == "Europe/Kiev":
                    return sentinel_tz
                raise ZoneInfoNotFoundError(name)

            with mock.patch.object(qtime, "ZoneInfo", side_effect=fake_zi):
                self.assertIs(qtime._load_zoneinfo_cached("Europe/Kyiv"), sentinel_tz)

    def test_windows_extended_paths_unc_sqlite_uri_and_py39_socket_timeouts(self) -> None:
        """_sqlite_file_uri supports \\\\?\\ and 4-slash UNC paths; Python 3.9 socket.timeout maps to 408 / timeout."""
        with mock.patch.object(sqlite_io.os, "name", "nt"):
            with mock.patch.object(sqlite_io, "Path", Path) if os.name == "nt" else mock.MagicMock():
                if os.name == "nt":
                    self.assertEqual(
                        sqlite_io._sqlite_file_uri(Path(r"\\?\D:\corp\long path\a#1.db")),
                        "file:///D:/corp/long%20path/a%231.db",
                    )
                    self.assertEqual(
                        sqlite_io._sqlite_file_uri(Path(r"\\?\UNC\wsl.localhost\Ubuntu\home\u\a.db")),
                        "file:////wsl.localhost/Ubuntu/home/u/a.db",
                    )
                    self.assertEqual(
                        sqlite_io._sqlite_file_uri(Path(r"\\nas\team share\a#1.db")),
                        "file:////nas/team%20share/a%231.db",
                    )

        if os.name == "nt":
            with tempfile.TemporaryDirectory() as tmp:
                db_file = Path(tmp) / "ext_test.sqlite"
                c = sqlite3.connect(str(db_file))
                c.execute("CREATE TABLE t (v INT)")
                c.execute("INSERT INTO t VALUES (42)")
                c.commit()
                c.close()
                ext_path = Path("\\\\?\\" + str(db_file.resolve()))
                ro_conn = sqlite_io.connect_sqlite_ro_with_retry(ext_path, max_attempts=1)
                try:
                    self.assertEqual(ro_conn.execute("SELECT v FROM t").fetchone(), (42,))
                finally:
                    ro_conn.close()

        # Simulate Python 3.9 where socket.timeout was an OSError NOT inheriting from TimeoutError
        class LegacyPy39SocketTimeout(OSError):
            pass

        with mock.patch.object(rguards.socket, "timeout", LegacyPy39SocketTimeout):
            class TimedOutRFile:
                def read(self, _n: int) -> bytes:
                    raise LegacyPy39SocketTimeout("timed out")

            status, err_msg, data = rguards.read_bounded_request_body(
                {"Content-Length": "16"}, TimedOutRFile(), max_body_bytes=1024
            )
            self.assertEqual((status, data), (408, b""))
            self.assertTrue(err_msg.startswith("TIMEOUT:"))

        with mock.patch.object(pfetchers.socket, "timeout", LegacyPy39SocketTimeout):
            self.assertEqual(pfetchers._classify_upstream_failure(LegacyPy39SocketTimeout("timed out")), "请求超时")
            url_err = urllib.error.URLError(LegacyPy39SocketTimeout("connect timed out"))
            self.assertEqual(pfetchers._classify_upstream_failure(url_err), "请求超时")

    def test_server_invalid_port_win_terminal_metachar_guards_and_refresh_sh_syntax(self) -> None:
        """server.main rejects out-of-range ports cleanly; win_terminal guards unquoted metachars; bash -n passes."""
        err_buf = io.StringIO()
        with mock.patch("sys.stderr", err_buf):
            self.assertEqual(server.main(["--port", "99999", "--no-browser"]), 1)
            self.assertEqual(server.main(["--port", "-1", "--no-browser"]), 1)
        self.assertIn("无效端口", err_buf.getvalue())

        # Unspaced cmd.exe metacharacters or quotes in script_name fall back safely to in-place execution (rc=1)
        info = wt.ConsoleWindowInfo(0x111, True, "ConsoleWindowClass", 100, r"C:\Windows\System32\cmd.exe", "cmd /c run&refresh.bat")
        for unsafe_name in ("run&refresh.bat", "run|refresh.bat", 'bad"quote.bat', "bad\nline.bat"):
            show_mock, popen_mock = mock.MagicMock(), mock.MagicMock()
            rc = wt.maybe_relaunch_in_wt(
                unsafe_name, env={}, cwd=r"D:\repo", platform_name="win32",
                which_fn=lambda _: r"C:\wt.exe", inspect_fn=lambda: info,
                show_window_fn=show_mock, popen_fn=popen_mock,
            )
            self.assertEqual(rc, 1, msg=unsafe_name)
            show_mock.assert_not_called()
            popen_mock.assert_not_called()

        # Broken Win32 DLL environment (e.g. Wine / stripped container) degrades to None / False without raising
        with mock.patch.object(wt, "_load_win32_apis", side_effect=OSError("missing Win32 entrypoint")):
            self.assertIsNone(wt.inspect_console_window())
            self.assertFalse(wt.set_window_visibility(0x1234, wt.SW_HIDE))

        # refresh.sh probe returns distinct sentinel 10 (never 1) for valid free port so shell/TMP errors (rc=1) abort
        sh_text = (ROOT_DIR / "refresh.sh").read_text("ascii")
        probe_src = sh_text.split("<<'PY' >/dev/null 2>&1\n", 1)[1].split("\nPY\n", 1)[0]
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as tmp_sock:
            tmp_sock.bind(("127.0.0.1", 0))
            free_port_str = str(tmp_sock.getsockname()[1])
        rc_free = subprocess.run([sys.executable, "-B", "-c", probe_src, free_port_str], timeout=5).returncode
        self.assertEqual(rc_free, 10)
        self.assertIn('[ "$PROBE_ERR" -ne 10 ]', sh_text)

        # HOME-less / USERPROFILE-less service environment works cleanly when --root and --out are specified
        with tempfile.TemporaryDirectory() as tmp:
            src_root = Path(tmp) / "agy"
            out_dir = Path(tmp) / "out"
            create_conv_db(src_root / "conversations" / "c1.db", gen_blobs=[build_gen_blob(emb_ts=1795002000)])
            clean_env = {
                k: v for k, v in os.environ.items()
                if k.upper() not in ("HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH")
            }
            with mock.patch.dict(os.environ, clean_env, clear=True), mock.patch("sys.stdout", io.StringIO()):
                self.assertEqual(collect.main(["--root", str(src_root), "--out", str(out_dir)]), 0)
                self.assertTrue((out_dir / DB_FILENAME).is_file())


class SyncMissingRootHttpTests(ServerHttpBase):
    def test_sync_missing_root_returns_422_without_leaking_user_path_or_disabling_sync(self) -> None:
        secret_missing = r"C:\Users\alice_private_name\.gemini\antigravity"

        def missing_collect(**_kwargs: object) -> dict[str, object]:
            raise FileNotFoundError(f"未找到默认 Antigravity 数据目录: {secret_missing}")

        err_buf = io.StringIO()
        with (
            mock.patch("server._get_run_collect", return_value=missing_collect),
            mock.patch("sys.stderr", err_buf),
        ):
            st, _, raw = self._req("POST", "/api/sync", headers={"Sec-Fetch-Site": "same-origin"})

        self.assertEqual(st, 422)
        body = json.loads(raw.decode("utf-8"))
        self.assertFalse(body["ok"])
        self.assertIn("Antigravity", body["error"])
        self.assertNotIn("alice_private_name", raw.decode("utf-8"))
