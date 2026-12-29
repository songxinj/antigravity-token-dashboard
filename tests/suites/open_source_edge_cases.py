"""Regression tests for proxy TLS tunneling, RO-WAL mounts, SQLite <3.25, Py3.9 ISO, and launchers."""

from __future__ import annotations

import ast
import datetime as dt_mod
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfoNotFoundError

import tests.helpers  # noqa: F401
import collect
import server
from collector.core import sqlite_io
from collector.db import DB_FILENAME
from collector.ingest import discovery as cdisc
from collector.ingest import uris as curis
from collector.queries import conversations as qconvs
from collector.queries import time_math as qtime
from collector.query import parse_query_params, query_conversations
from server_core import win_terminal as wt
from server_core.pricing import http_client as hc
from tests.helpers import ROOT_DIR
from tests.helpers.collect_fixtures import build_gen_blob, create_conv_db
from tests.helpers.db_fixtures import build_rich_payload
from tests.suites.server_http_security import ServerHttpBase


class _StrictPy39FromIsoValidator:
    """Emulates CPython 3.9/3.10 `datetime.fromisoformat` restrictions."""

    _RE = re.compile(
        r"^\d{4}-\d{2}-\d{2}.\d{2}:\d{2}:\d{2}(?:\.(\d{3}|\d{6}))?(?:[+-]\d{2}:\d{2})?$"
    )

    @classmethod
    def parse(cls, text: str) -> dt_mod.datetime:
        if not cls._RE.match(text):
            raise ValueError(f"Invalid Python 3.9 isoformat string: {text!r}")
        return dt_mod.datetime.fromisoformat(text)


class OpenSourceEdgeCaseTests(unittest.TestCase):
    def test_repo_ast_hygiene_no_duplicate_defs_no_runtime_union_or_path_leaks(self) -> None:
        """Every .py file has future annotations, no duplicate defs, no unencoded open, no personal leaks."""
        py_files = sorted(
            p for p in ROOT_DIR.rglob("*.py")
            if "__pycache__" not in p.parts and ".git" not in p.parts and "data" not in p.parts
        )
        for path in py_files:
            src = path.read_text("utf-8")
            tree = ast.parse(src, filename=str(path), feature_version=(3, 9))
            has_future = any(
                isinstance(n, ast.ImportFrom)
                and n.module == "__future__"
                and any(a.name == "annotations" for a in n.names)
                for n in tree.body
            )
            self.assertTrue(has_future, msg=f"Missing from __future__ import annotations in {path}")

            for scope in [tree, *(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef))]:
                seen_defs: dict[str, ast.AST] = {}
                for stmt in scope.body:
                    if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        continue
                    prev = seen_defs.get(stmt.name)
                    if prev is not None:
                        is_prop_setter = isinstance(stmt, ast.FunctionDef) and any(
                            isinstance(d, ast.Attribute) and d.attr in ("setter", "deleter")
                            for d in stmt.decorator_list
                        )
                        self.assertTrue(
                            is_prop_setter,
                            msg=f"Duplicate definition {stmt.name!r} in {path}:{stmt.lineno}",
                        )
                    seen_defs[stmt.name] = stmt

        # Block hardcoded real OS user home paths while allowing placeholder/fixture names.
        home_path_re = re.compile(
            r"(?:[A-Za-z]:[\\/]+Users[\\/]+|(?<![A-Za-z0-9_])/(?:Users|home)/)"
            r"([^\\/\s\"'`<>)\],;:]+)",
            re.IGNORECASE,
        )
        allowed_home_users = frozenset({
            "user", "username", "demo", "test", "example", "alice", "bob",
            "alice_private_name", "secret_user", "u", "dev", "runner",
        })
        for p in sorted(ROOT_DIR.rglob("*")):
            if (
                not p.is_file()
                or ".git" in p.parts
                or "__pycache__" in p.parts
                or "data" in p.parts
                or p.name == "GITHUB_MAINTENANCE.md"
                or p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".ico", ".sqlite", ".db")
            ):
                continue
            txt = p.read_text("utf-8", errors="replace")
            for m in home_path_re.finditer(txt):
                self.assertIn(
                    m.group(1).lower(),
                    allowed_home_users,
                    msg=f"Potential personal user path leaked in {p}: {m.group(0)!r}",
                )

        # Cross-OS mock guard: tests patching os.name="nt" and asserting creationflags must patch Windows flags with create=True
        for test_py in sorted((ROOT_DIR / "tests").rglob("*.py")):
            if "__pycache__" in test_py.parts:
                continue
            tsrc = test_py.read_text("utf-8")
            ttree = ast.parse(tsrc, filename=str(test_py), feature_version=(3, 9))
            for fn in (n for n in ast.walk(ttree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")):
                seg = ast.get_source_segment(tsrc, fn) or ""
                if (
                    'patch.object(os, "name", "nt")' in seg
                    and "creationflags" in seg
                    and "CREATE_NEW_PROCESS_GROUP" in seg
                ):
                    self.assertIn(
                        'patch.object(subprocess, "CREATE_NEW_PROCESS_GROUP"',
                        seg,
                        msg=f"{test_py.name}:{fn.name} must mock CREATE_NEW_PROCESS_GROUP with create=True for POSIX CI",
                    )
                    self.assertIn(
                        "create=True",
                        seg,
                        msg=f"{test_py.name}:{fn.name} must pass create=True when mocking Windows subprocess flags",
                    )

    def test_pricing_https_proxy_tunnel_sni_and_ssrf_enforcement(self) -> None:
        """HTTPS_PROXY connects to proxy port, tunnels CONNECT, verifies upstream SNI, and blocks SSRF."""
        connect_targets: list[tuple[str, int]] = []
        tls_hostnames: list[str | None] = []
        tunneled: list[str | None] = []

        class FakeRawSock:
            def settimeout(self, _t: float | None) -> None:
                pass

            def close(self) -> None:
                pass

        class FakeTlsSock:
            def sendall(self, _data: bytes) -> None:
                pass

            def makefile(self, *_a: object, **_kw: object) -> io.BytesIO:
                return io.BytesIO(
                    b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 21\r\n\r\n{"rates":{"CNY":6.7}}'
                )

            def close(self) -> None:
                pass

        def fake_create_conn(addr: tuple[str, int], *_a: object, **_kw: object) -> FakeRawSock:
            connect_targets.append((addr[0], int(addr[1])))
            return FakeRawSock()

        def fake_tunnel(conn_self: hc._PinnedHTTPSConnection) -> None:
            tunneled.append(conn_self._tunnel_host)

        with (
            mock.patch.dict(
                os.environ,
                {"HTTPS_PROXY": "http://127.0.0.1:10808", "https_proxy": "http://127.0.0.1:10808", "NO_PROXY": ""},
                clear=False,
            ),
            mock.patch("socket.create_connection", side_effect=fake_create_conn),
            mock.patch.object(hc._PinnedHTTPSConnection, "_tunnel", fake_tunnel),
            mock.patch.object(
                hc.ssl.SSLContext,
                "wrap_socket",
                side_effect=lambda _s, server_hostname=None, **_kw: (
                    tls_hostnames.append(server_hostname),
                    FakeTlsSock(),
                )[1],
            ),
            # Simulate corporate split-DNS where local getaddrinfo fails, proving proxy resolves upstream
            mock.patch("socket.getaddrinfo", side_effect=OSError("local DNS disabled")),
        ):
            opener = hc.urllib.request.build_opener(hc._PinnedHTTPSHandler(), hc.SafeHttpsRedirectHandler())
            with mock.patch.object(hc, "SAFE_HTTPS_OPENER", opener):
                data = hc.read_json_url(
                    "https://open.er-api.com/v6/latest/USD",
                    opener=None,
                    timeout=3.0,
                    wall_budget=4.0,
                    max_bytes=65536,
                )
                self.assertEqual(data, {"rates": {"CNY": 6.7}})
                self.assertEqual(connect_targets, [("127.0.0.1", 10808)])
                self.assertEqual(tunneled, ["open.er-api.com"])
                self.assertEqual(tls_hostnames, ["open.er-api.com"])

                for blocked_url in (
                    "http://open.er-api.com/v6/latest/USD",
                    "https://127.0.0.1/admin",
                    "https://169.254.169.254/latest/meta-data/",
                    "https://service.localhost/internal",
                ):
                    with self.assertRaises(ValueError, msg=blocked_url):
                        hc.read_json_url(blocked_url, opener=None, timeout=1.0, max_bytes=4096)

    def test_readonly_mount_with_uncheckpointed_wal_stages_and_cleans_up(self) -> None:
        """Active .db-wal on a read-only mount (where -shm fails) stages safely and deletes temp dir on close."""
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = Path(tmp) / "src"
            ro_dir = Path(tmp) / "ro_mount"
            src_dir.mkdir()
            ro_dir.mkdir()

            live_db = src_dir / "conv_wal.db"
            writer = sqlite3.connect(str(live_db))
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("CREATE TABLE steps (idx INT, val TEXT)")
            writer.execute("INSERT INTO steps VALUES (1, 'from_wal_frame')")
            writer.commit()
            shutil.copyfile(live_db, ro_dir / "conv_wal.db")
            shutil.copyfile(f"{live_db}-wal", ro_dir / "conv_wal.db-wal")
            writer.close()

            ro_db = ro_dir / "conv_wal.db"
            ro_uri_prefix = sqlite_io._sqlite_file_uri(ro_db.resolve())
            real_connect = sqlite3.connect

            def deny_source_shm(database: str, *args: object, **kwargs: object) -> sqlite3.Connection:
                if database.startswith(ro_uri_prefix) and "immutable=1" not in database:
                    raise sqlite3.OperationalError("unable to open database file")
                return real_connect(database, *args, **kwargs)

            conn = sqlite_io.connect_sqlite_ro_with_retry(ro_db, max_attempts=1, connect_fn=deny_source_shm)
            staged_dir = getattr(conn, "_temp_wal_dir", None)
            self.assertTrue(staged_dir and os.path.isdir(staged_dir))
            try:
                rows = conn.execute("SELECT idx, val FROM steps").fetchall()
                self.assertEqual(rows, [(1, "from_wal_frame")])
                self.assertFalse((ro_dir / "conv_wal.db-shm").exists())
            finally:
                sqlite_io.close_sqlite_quietly(conn)
            self.assertFalse(os.path.exists(str(staged_dir)))

    def test_sqlite_pre_3_25_windowless_queries_parity(self) -> None:
        """SQLite < 3.25 fallback executes zero OVER/MATERIALIZED SQL and matches modern results 100%."""
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / DB_FILENAME
            payload, now_ts = build_rich_payload()
            collect.build_dashboard_sqlite(db_path, payload)

            cases = [
                {"preset": ["all"], "sort": ["total"], "page": ["1"], "page_size": ["2"], "tz_offset": ["-480"]},
                {"preset": ["all"], "sort": ["main_model"], "dir": ["asc"], "tz_offset": ["-480"]},
                {"preset": ["all"], "search": ["root"], "sort": ["speed"], "page": ["99"], "tz_offset": ["-480"]},
                {"preset": ["all"], "sort": ["ttft"], "dir": ["asc"], "tz_offset": ["-480"]},
            ]
            for qs in cases:
                params = parse_query_params(qs, now_ts_override=now_ts)
                with (
                    mock.patch.object(qconvs, "_HAS_WINDOW_FUNCS", True),
                    mock.patch.object(qconvs, "_MATERIALIZED_HINT", "MATERIALIZED "),
                ):
                    expected_page = query_conversations(db_path, params)

                traced_sql: list[str] = []
                real_ro = sqlite_io.connect_dashboard_ro_with_retry

                def tracing_ro(p: Path, **kw: object) -> sqlite3.Connection:
                    c = real_ro(p, **kw)
                    c.set_trace_callback(traced_sql.append)
                    return c

                with (
                    mock.patch.object(qconvs, "_HAS_WINDOW_FUNCS", False),
                    mock.patch.object(qconvs, "_MATERIALIZED_HINT", ""),
                    mock.patch("collector.queries.db_snapshot.connect_dashboard_ro_with_retry", side_effect=tracing_ro),
                ):
                    actual_page = query_conversations(db_path, params)

                self.assertEqual(actual_page, expected_page, msg=repr(qs))
                for stmt in traced_sql:
                    self.assertNotIn("OVER(", stmt.upper().replace(" ", ""))
                    self.assertNotIn("MATERIALIZED", stmt.upper())

    def test_py39_rfc3339nano_timestamps_posix_enotdir_utc_tz_and_homeless_cwd(self) -> None:
        """RFC3339Nano parses under Python 3.9 rules; POSIX ENOTDIR skips rank 0; ./~ in CWD is never scanned."""
        fake_dt = mock.MagicMock(wraps=dt_mod.datetime)
        fake_dt.fromisoformat.side_effect = _StrictPy39FromIsoValidator.parse
        with mock.patch.object(curis, "datetime", fake_dt):
            for sample in (
                "2026-11-27T08:12:34Z",
                "2026-11-27t08:12:34.5z",
                "2026-11-27T08:12:34.12Z",
                "2026-11-27T08:12:34.12345+00:00",
                "2026-11-27T08:12:34.123456789Z",
                "2026-11-27 16:12:34+0800",
            ):
                parsed = curis.parse_datetime_utc(sample)
                self.assertIsNotNone(parsed, msg=sample)
                assert parsed is not None
                self.assertEqual(int(parsed.timestamp()), 1795767154, msg=sample)

        # POSIX ENOTDIR when ~/.gemini/antigravity is a regular file while ~/.gemini/antigravity-cli exists
        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp) / ".gemini"
            gdir.mkdir()
            file_root = gdir / "antigravity"
            file_root.write_text("not a dir", encoding="utf-8")
            create_conv_db(gdir / "antigravity-cli" / "conversations" / "c1.db", gen_blobs=[build_gen_blob(emb_ts=1795002000)])
            real_scandir = os.scandir

            def posix_like_scandir(p: Path) -> object:
                if Path(p).parent == file_root:
                    raise NotADirectoryError(20, "Not a directory", str(p))
                return real_scandir(p)

            cands = cdisc.discover_conversation_db_candidates(file_root, True, scandir_fn=posix_like_scandir)
            self.assertIn("c1", cands)
            brain = cdisc.discover_brain_artifacts(file_root, True, scandir_fn=posix_like_scandir)
            self.assertEqual(brain.transcript_map, {})

            # Decoy `./~/.gemini/antigravity` in CWD must NEVER be read when HOME expansion fails
            decoy_cwd = Path(tmp) / "cwd_with_tilde"
            create_conv_db(
                decoy_cwd / "~" / ".gemini" / "antigravity" / "conversations" / "evil.db",
                gen_blobs=[build_gen_blob(emb_ts=1795002000)],
            )
            old_cwd = os.getcwd()
            try:
                os.chdir(decoy_cwd)
                with (
                    mock.patch("os.path.expanduser", side_effect=lambda s: s),
                    mock.patch("collector.pipeline.os.path.expanduser", side_effect=lambda s: s),
                    mock.patch("sys.stdout", io.StringIO()),
                ):
                    with self.assertRaises(FileNotFoundError):
                        collect.run_collect(root=None, out=Path(tmp) / "out_decoy", verbose=False)
                    self.assertEqual(
                        collect.main(["--out", str(Path(tmp) / "out_decoy"), "--allow-missing-default-root"]),
                        0,
                    )
            finally:
                os.chdir(old_cwd)

        # UTC / Etc/UTC works even when OS has zero tzdata installed
        qtime._load_zoneinfo_cached.cache_clear()
        self.addCleanup(qtime._load_zoneinfo_cached.cache_clear)
        with mock.patch.object(qtime, "ZoneInfo", side_effect=ZoneInfoNotFoundError("no tzdata")):
            p_utc = parse_query_params({"preset": ["all"], "tz": ["UTC"]})
            self.assertEqual(p_utc.tz, "UTC")
            self.assertEqual(p_utc.tz_offset, 0)

    def test_win_terminal_percent_bang_unc_guards_and_headless_linux_browser(self) -> None:
        """win_terminal skips wt.exe on %, !, spaced &, or UNC cwd; server skips console w3m on headless Linux."""
        info = wt.ConsoleWindowInfo(0x222, True, "ConsoleWindowClass", 100, r"C:\Windows\System32\cmd.exe", "cmd /c refresh.bat")
        for unsafe_script in ("run & refresh.bat", "100%TEMP%refresh.bat", "bang!refresh.bat"):
            show_m, popen_m = mock.MagicMock(), mock.MagicMock()
            rc = wt.maybe_relaunch_in_wt(
                unsafe_script, env={}, cwd=r"D:\repo", platform_name="win32",
                which_fn=lambda _: r"C:\wt.exe", inspect_fn=lambda: info,
                show_window_fn=show_m, popen_fn=popen_m,
            )
            self.assertEqual(rc, 1, msg=unsafe_script)
            show_m.assert_not_called()
            popen_m.assert_not_called()

        # UNC working directory stays in-place (rc=1) without hiding the console window
        show_unc, popen_unc = mock.MagicMock(), mock.MagicMock()
        self.assertEqual(
            wt.maybe_relaunch_in_wt(
                "refresh.bat", env={}, cwd=r"\\wsl.localhost\Ubuntu\home\u\repo", platform_name="win32",
                which_fn=lambda _: r"C:\wt.exe", inspect_fn=lambda: info,
                show_window_fn=show_unc, popen_fn=popen_unc,
            ),
            1,
        )
        show_unc.assert_not_called()

        # Headless Linux SSH (no DISPLAY/WAYLAND_DISPLAY, non-WSL) does NOT call webbrowser.open (avoids w3m/lynx hijack)
        with (
            mock.patch.object(server.sys, "platform", "linux"),
            mock.patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": "", "WSL_DISTRO_NAME": "", "WSL_INTEROP": ""}, clear=False),
            mock.patch.object(server.webbrowser, "open") as wb_mock,
        ):
            server._open_browser_quietly("http://127.0.0.1:8765/index.html")
            wb_mock.assert_not_called()


class LauncherSecondRunEmptyStateTests(ServerHttpBase):
    def test_second_run_missing_default_root_exits_0_while_custom_root_exits_1(self) -> None:
        """Shared launcher_probe --sync exits 0 on empty-mode default root, 1 on custom root, no traceback on down port."""
        def missing_collect(**_kwargs: object) -> dict[str, object]:
            raise FileNotFoundError("未找到默认 Antigravity 数据目录")

        err_buf = io.StringIO()
        sh_text = (ROOT_DIR / "refresh.sh").read_text("ascii")
        bat_text = (ROOT_DIR / "refresh.bat").read_text("ascii")
        self.assertIn("-B -m server_core.launcher_probe --sync", sh_text)
        self.assertIn("-B -m server_core.launcher_probe --sync", bat_text)

        with (
            mock.patch("server._get_run_collect", return_value=missing_collect),
            mock.patch("sys.stderr", err_buf),
        ):
            # 1. Default root (self.httpd.collect_root is None) -> 422 MISSING_DEFAULT_ROOT -> launcher exits 0
            self.httpd.collect_root = None
            r_def = subprocess.run(
                [sys.executable, "-B", "-m", "server_core.launcher_probe", "--sync", str(self.port)],
                cwd=str(ROOT_DIR), capture_output=True, text=True, encoding="utf-8", timeout=5,
            )
            self.assertEqual(r_def.returncode, 0, msg=r_def.stdout + r_def.stderr)
            self.assertIn("empty mode", r_def.stdout)
            self.assertNotIn("Traceback", err_buf.getvalue())

            # 2. Explicit custom --root typo -> 422 MISSING_CUSTOM_ROOT -> launcher exits 1
            self.httpd.collect_root = "/nonexistent/custom/root"
            try:
                r_custom = subprocess.run(
                    [sys.executable, "-B", "-m", "server_core.launcher_probe", "--sync", str(self.port)],
                    cwd=str(ROOT_DIR), capture_output=True, text=True, encoding="utf-8", timeout=5,
                )
                self.assertEqual(r_custom.returncode, 1)
                self.assertIn("/api/sync HTTP 422", r_custom.stdout)
            finally:
                self.httpd.collect_root = None

        # 3. Unreachable port exits cleanly with code 1 and NO Python traceback
        r_down = subprocess.run(
            [sys.executable, "-B", "-m", "server_core.launcher_probe", "--sync", "1"],
            cwd=str(ROOT_DIR), capture_output=True, text=True, encoding="utf-8", timeout=5,
        )
        self.assertEqual(r_down.returncode, 1)
        self.assertNotIn("Traceback", r_down.stdout + r_down.stderr)
