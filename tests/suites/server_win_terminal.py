"""Unit tests for Windows Terminal bootstrap (`server_core.win_terminal`), `refresh.bat`, and `collect.main`."""

from __future__ import annotations

import ctypes
import io
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

import tests.helpers  # noqa: F401
import collect
from server_core import win_terminal as wt
from tests.helpers import ROOT_DIR


def _legacy_cmd_info(
    *,
    hwnd: int = 0x903DC,
    visible: bool = True,
    class_name: str = "ConsoleWindowClass",
    owner_pid: int = 11340,
    host_image: str = r"C:\WINDOWS\system32\cmd.exe",
    host_cmdline: str = r'C:\WINDOWS\system32\cmd.exe /c ""D:\repo\refresh.bat" "',
) -> wt.ConsoleWindowInfo:
    return wt.ConsoleWindowInfo(hwnd, visible, class_name, owner_pid, host_image, host_cmdline)


class WinTerminalBootstrapTests(unittest.TestCase):
    def test_legacy_cmd_c_console_hides_and_launches_wt_in_order(self) -> None:
        events: list[tuple[str, object]] = []
        info = _legacy_cmd_info()
        wt_path = r"C:\Users\demo\AppData\Local\Microsoft\WindowsApps\wt.exe"

        rc = wt.maybe_relaunch_in_wt(
            "refresh.bat",
            env={},
            cwd=r"D:\repo",
            platform_name="win32",
            which_fn=lambda name: wt_path if name == "wt.exe" else None,
            inspect_fn=lambda: info,
            show_window_fn=lambda hwnd, cmd_show: (events.append(("show", (hwnd, cmd_show))), True)[1],
            popen_fn=lambda cmd, **kwargs: (events.append(("popen", (cmd, kwargs))), object())[1],
        )
        self.assertEqual(rc, 0)
        self.assertEqual(events[0], ("show", (0x903DC, wt.SW_HIDE)))
        cmd_called, kw_called = events[1][1]  # type: ignore[misc]
        self.assertEqual(
            cmd_called,
            [wt_path, "-d", r"D:\repo", "--title", "Antigravity Token Dashboard", "cmd.exe", "/c", "call", r".\refresh.bat", "--wt-child"],
        )
        self.assertIs(kw_called["stdin"], subprocess.DEVNULL)
        self.assertIs(kw_called["stdout"], subprocess.DEVNULL)
        self.assertIs(kw_called["stderr"], subprocess.DEVNULL)
        self.assertTrue(kw_called["close_fds"])

        # Semicolons in cwd/title/script are escaped as `\;` (with preceding `\` doubled so `\;` stays literal).
        semi_events: list[list[str]] = []
        semi_info = _legacy_cmd_info(host_cmdline=r'C:\WINDOWS\system32\cmd.exe /c ""D:\;work;26\my;refresh.bat" "')
        self.assertEqual(
            wt.maybe_relaunch_in_wt(
                "my;refresh.bat", env={}, cwd=r"D:\;work;26", title="Dash;Title", platform_name="win32",
                which_fn=lambda _: wt_path, inspect_fn=lambda: semi_info,
                show_window_fn=lambda *_: True, popen_fn=lambda c, **_k: (semi_events.append(c), object())[1],
            ),
            0,
        )
        self.assertEqual(
            semi_events[0],
            [wt_path, "-d", r"D:\\\;work\;26", "--title", r"Dash\;Title", "cmd.exe", "/c", "call", r".\my\;refresh.bat", "--wt-child"],
        )

        # Calling `refresh.bat` from a parent batch script (`cmd /c deploy.bat`) must NOT hide `deploy.bat`'s window.
        parent_bat_info = _legacy_cmd_info(host_cmdline=r'C:\WINDOWS\system32\cmd.exe /c ""D:\ops\deploy_all.bat" "')
        show_mock, popen_mock = mock.MagicMock(), mock.MagicMock()
        self.assertEqual(
            wt.maybe_relaunch_in_wt(
                "refresh.bat", env={}, cwd=r"D:\repo", platform_name="win32",
                which_fn=lambda _: wt_path, inspect_fn=lambda: parent_bat_info,
                show_window_fn=show_mock, popen_fn=popen_mock,
            ),
            1,
        )
        show_mock.assert_not_called()
        popen_mock.assert_not_called()

    def test_popen_failure_restores_window_visibility_and_falls_back(self) -> None:
        calls: list[tuple[int, int]] = []
        info = _legacy_cmd_info(hwnd=0x12345)

        def broken_popen(*_args: object, **_kwargs: object) -> object:
            raise OSError(1920, "The file cannot be accessed by the system")

        rc = wt.maybe_relaunch_in_wt(
            "refresh.bat",
            env={},
            cwd=r"D:\repo",
            platform_name="win32",
            which_fn=lambda _: r"C:\wt.exe",
            inspect_fn=lambda: info,
            show_window_fn=lambda h, f: (calls.append((h, f)), True)[1],
            popen_fn=broken_popen,
        )
        self.assertEqual(rc, 1)
        self.assertEqual(calls, [(0x12345, wt.SW_HIDE), (0x12345, wt.SW_SHOW)])

        def flaky_show(_hwnd: int, flag: int) -> bool:
            if flag == wt.SW_SHOW:
                raise RuntimeError("window destroyed")
            return True

        self.assertEqual(
            wt.maybe_relaunch_in_wt(
                "refresh.bat", env={}, cwd=r"D:\repo", platform_name="win32",
                which_fn=lambda _: r"C:\wt.exe", inspect_fn=lambda: info,
                show_window_fn=flaky_show, popen_fn=broken_popen,
            ),
            1,
        )

    def test_window_visibility_and_class_guards(self) -> None:
        for info in (
            None,
            _legacy_cmd_info(hwnd=0),
            _legacy_cmd_info(visible=False),
            _legacy_cmd_info(class_name="PseudoConsoleWindow"),
            _legacy_cmd_info(class_name="CASCADIA_HOSTING_WINDOW_CLASS"),
            _legacy_cmd_info(class_name=""),
        ):
            show_mock, popen_mock = mock.MagicMock(), mock.MagicMock()
            rc = wt.maybe_relaunch_in_wt(
                "refresh.bat", env={}, platform_name="win32", which_fn=lambda _: r"C:\wt.exe",
                inspect_fn=lambda i=info: i, show_window_fn=show_mock, popen_fn=popen_mock,
            )
            self.assertEqual(rc, 1, msg=repr(info))
            show_mock.assert_not_called()
            popen_mock.assert_not_called()

    def test_cmd_switch_parser_and_host_image_guards(self) -> None:
        for valid_cmd in (
            r'C:\WINDOWS\system32\cmd.exe /c ""D:\workspace\refresh.bat" "',
            r'"C:\Windows\System32\cmd.exe" /d /s /C "refresh.bat"',
            r'cmd/d/c"refresh.bat"',
            r"cmd.exe /e:on /v:off /c call refresh.bat",
        ):
            self.assertTrue(wt.has_cmd_c_switch(valid_cmd), msg=valid_cmd)

        for non_transient_cmd in (
            "", "   ", r"C:\WINDOWS\system32\cmd.exe", r"C:\WINDOWS\system32\cmd.exe /q /d",
            r'C:\WINDOWS\system32\cmd.exe /k "C:/code/VsDevCmd.bat"', r"cmd /K echo /c",
            r"cmd.exe /c   ", r"cmd.exe /color:0a", r"cmd.exe /c123 foo",
            r'"C:\Windows\System32\cmd.exe /c refresh.bat',
        ):
            self.assertFalse(wt.has_cmd_c_switch(non_transient_cmd), msg=non_transient_cmd)

        ps_info = _legacy_cmd_info(
            host_image=r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
            host_cmdline=r"powershell.exe /c .\refresh.bat",
        )
        self.assertEqual(
            wt.maybe_relaunch_in_wt(
                "refresh.bat", env={}, platform_name="win32", which_fn=lambda _: r"C:\wt.exe",
                inspect_fn=lambda: ps_info, show_window_fn=mock.MagicMock(), popen_fn=mock.MagicMock(),
            ),
            1,
        )

    def test_env_platform_wt_missing_and_cli_arg_guards(self) -> None:
        info = _legacy_cmd_info()
        for blocked_env in (
            {"WT_SESSION": "352a9f44-0000-4000-8000-000000000001"},
            {"CI": "true"}, {"CI": "1"}, {"NO_WT": "1"}, {"NO_WT": "true"}, {"AGY_WT_CHILD": "1"},
        ):
            self.assertEqual(
                wt.maybe_relaunch_in_wt(
                    "refresh.bat", env=blocked_env, platform_name="win32", which_fn=lambda _: r"C:\wt.exe",
                    inspect_fn=lambda: info, show_window_fn=mock.MagicMock(), popen_fn=mock.MagicMock(),
                ),
                1, msg=repr(blocked_env),
            )

        self.assertEqual(
            wt.maybe_relaunch_in_wt(
                "refresh.bat", env={"CI": "false", "NO_WT": "0", "WT_SESSION": "  "},
                platform_name="win32", which_fn=lambda _: r"C:\wt.exe", inspect_fn=lambda: info,
                show_window_fn=lambda *_: True, popen_fn=lambda *_a, **_kw: object(),
            ),
            0,
        )
        self.assertEqual(wt.maybe_relaunch_in_wt("refresh.bat", env={}, platform_name="linux"), 1)
        self.assertEqual(wt.maybe_relaunch_in_wt("refresh.bat", env={}, platform_name="win32", which_fn=lambda _: None, inspect_fn=lambda: info), 1)
        self.assertEqual(wt.maybe_relaunch_in_wt("", env={}, platform_name="win32"), 1)
        self.assertEqual(wt.maybe_relaunch_in_wt("bad\x00.bat", env={}, platform_name="win32"), 1)
        self.assertEqual(wt.main(["refresh.bat", "--wt-child"]), 1)

    def test_should_pause_before_exit_covers_wt_child_and_defterm_pseudo_console(self) -> None:
        defterm_info = _legacy_cmd_info(class_name="PseudoConsoleWindow")
        pwsh_root_info = _legacy_cmd_info(
            class_name="PseudoConsoleWindow",
            host_image=r"C:\Program Files\PowerShell\7\pwsh.exe",
            host_cmdline=r'"C:\Program Files\PowerShell\7\pwsh.exe"',
        )
        interactive_cmd_info = _legacy_cmd_info(
            class_name="PseudoConsoleWindow",
            host_cmdline=r"C:\WINDOWS\system32\cmd.exe",
        )
        self.assertTrue(wt.should_pause_before_exit("refresh.bat", argv=["--wt-child"], env={}, platform_name="win32"))
        self.assertFalse(wt.should_pause_before_exit("refresh.bat", argv=["--wt-child"], env={"CI": "1"}, platform_name="win32"))
        self.assertTrue(wt.should_pause_before_exit("refresh.bat", env={}, platform_name="win32", inspect_fn=lambda: defterm_info))
        self.assertFalse(wt.should_pause_before_exit("refresh.bat", env={}, platform_name="win32", inspect_fn=lambda: pwsh_root_info))
        self.assertFalse(wt.should_pause_before_exit("refresh.bat", env={}, platform_name="win32", inspect_fn=lambda: interactive_cmd_info))
        self.assertFalse(wt.should_pause_before_exit("refresh.bat", env={}, platform_name="win32", inspect_fn=lambda: _legacy_cmd_info(visible=False)))
        self.assertFalse(wt.should_pause_before_exit("refresh.bat", env={}, platform_name="linux", inspect_fn=lambda: defterm_info))

        slept: list[float] = []
        with mock.patch.dict(os.environ, {"CI": "0"}, clear=False):
            if sys.platform == "win32":
                self.assertEqual(wt.main(["--pause-if-transient", "refresh.bat", "--wt-child"], sleep_fn=slept.append), 0)
                self.assertEqual(slept, [wt.DEFAULT_TRANSIENT_PAUSE_SEC])
        slept_ci: list[float] = []
        with mock.patch.dict(os.environ, {"CI": "1"}, clear=False):
            self.assertEqual(wt.main(["--pause-if-transient", "refresh.bat", "--wt-child"], sleep_fn=slept_ci.append), 0)
            self.assertEqual(slept_ci, [])

    def test_inspect_console_window_win32_ctypes_and_conhost_fallback(self) -> None:
        hwnd_64 = 0x00000001800903DC
        closed_handles: list[int] = []
        cmdline_str = r'C:\WINDOWS\system32\cmd.exe /c ""D:\repo\refresh.bat" "'
        utf16_buf = ctypes.create_unicode_buffer(cmdline_str)

        class FakeK32:
            GetConsoleWindow = staticmethod(lambda: hwnd_64)
            OpenProcess = staticmethod(lambda _a, _i, pid: pid + 1000)
            CloseHandle = staticmethod(lambda h: (closed_handles.append(h), 1)[1])

            @staticmethod
            def QueryFullProcessImageNameW(handle: int, _f: int, buf: ctypes.Array[ctypes.c_wchar], _s: object) -> int:
                buf.value = r"C:\WINDOWS\system32\conhost.exe" if handle == 2324 else r"C:\WINDOWS\system32\cmd.exe"
                return 1

        class FakeU32:
            IsWindowVisible = staticmethod(lambda _h: 1)

            @staticmethod
            def GetClassNameW(_h: int, buf: ctypes.Array[ctypes.c_wchar], _m: int) -> int:
                buf.value = "ConsoleWindowClass"
                return len(buf.value)

            @staticmethod
            def GetWindowThreadProcessId(_h: int, pid_ptr: object) -> int:
                ctypes.cast(pid_ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = 1324
                return 1

        class FakeNtdll:
            @staticmethod
            def NtQueryInformationProcess(_h: int, info_class: int, out_buf: object, buf_len: int, ret_ptr: object) -> int:
                if info_class == wt._PROCESS_BASIC_INFORMATION:
                    pbi = wt._ProcessBasicInformation.from_address(ctypes.addressof(out_buf._obj))  # type: ignore[attr-defined]
                    pbi.InheritedFromUniqueProcessId = 11340 if _h == 2000 else 0
                    return 0
                raw_utf16 = cmdline_str.encode("utf-16-le")
                byte_len = len(raw_utf16)
                hdr_sz = ctypes.sizeof(wt._UnicodeString)
                total_sz = hdr_sz + byte_len + 2
                ctypes.cast(ret_ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = total_sz
                if out_buf is None or buf_len < total_sz:
                    return -1073741820
                ctypes.memmove(ctypes.addressof(out_buf) + hdr_sz, raw_utf16, byte_len)
                us = wt._UnicodeString.from_buffer(out_buf)  # type: ignore[arg-type]
                us.Length, us.MaximumLength = byte_len, byte_len + 2
                us.Buffer = ctypes.addressof(out_buf) + hdr_sz
                return 0

        res = wt.inspect_console_window(apis=wt._Win32Apis(FakeK32(), FakeU32(), FakeNtdll()), ppid_fn=lambda: 11340)
        assert res is not None
        self.assertEqual((res.hwnd, res.owner_pid, res.host_cmdline), (hwnd_64, 11340, cmdline_str))
        self.assertEqual(closed_handles, [2324, 12340])

        # Verify out-of-bounds ustr.Buffer pointer is rejected safely
        class OobNtdll:
            @staticmethod
            def NtQueryInformationProcess(_h: int, _c: int, out_buf: object, buf_len: int, ret_ptr: object) -> int:
                byte_len = len(cmdline_str) * 2
                total_sz = ctypes.sizeof(wt._UnicodeString) + byte_len + 2
                ctypes.cast(ret_ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = total_sz
                if out_buf is None or buf_len < total_sz:
                    return -1073741820
                us = wt._UnicodeString.from_buffer(out_buf)  # type: ignore[arg-type]
                us.Length, us.MaximumLength, us.Buffer = byte_len, byte_len + 2, ctypes.addressof(utf16_buf)
                return 0

        self.assertEqual(wt._read_nt_process_cmdline(OobNtdll(), 1234), "")

        # Verify conhost -> py.exe -> cmd.exe parent chain resolution
        class PyLauncherK32(FakeK32):
            @staticmethod
            def QueryFullProcessImageNameW(handle: int, _f: int, buf: ctypes.Array[ctypes.c_wchar], _s: object) -> int:
                if handle == 2324:
                    buf.value = r"C:\WINDOWS\system32\conhost.exe"
                elif handle == 2000:
                    buf.value = r"C:\WINDOWS\py.exe"
                else:
                    buf.value = r"C:\WINDOWS\system32\cmd.exe"
                return 1

        res_py = wt.inspect_console_window(
            apis=wt._Win32Apis(PyLauncherK32(), FakeU32(), FakeNtdll()),
            ppid_fn=lambda: 1000,
        )
        assert res_py is not None
        self.assertEqual((res_py.owner_pid, res_py.host_image), (11340, r"C:\WINDOWS\system32\cmd.exe"))

        if sys.platform == "win32":
            live = wt.inspect_console_window()
            self.assertTrue(live is None or isinstance(live, wt.ConsoleWindowInfo))

    def test_read_nt_process_cmdline_utf16le_valid_truncated_odd_and_invalid_surrogates(self) -> None:
        def _make_fake_ntdll(raw_bytes: bytes, *, reported_len: int | None = None) -> object:
            byte_len = len(raw_bytes) if reported_len is None else reported_len

            class _BufNtdll:
                @staticmethod
                def NtQueryInformationProcess(
                    _h: int, _c: int, out_buf: object, buf_len: int, ret_ptr: object
                ) -> int:
                    hdr_sz = ctypes.sizeof(wt._UnicodeString)
                    total_sz = hdr_sz + max(len(raw_bytes), byte_len) + 2
                    ctypes.cast(ret_ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = total_sz
                    if out_buf is None or buf_len < total_sz:
                        return -1073741820
                    if raw_bytes:
                        ctypes.memmove(ctypes.addressof(out_buf) + hdr_sz, raw_bytes, len(raw_bytes))
                    us = wt._UnicodeString.from_buffer(out_buf)  # type: ignore[arg-type]
                    us.Length = byte_len
                    us.MaximumLength = max(len(raw_bytes), byte_len) + 2
                    us.Buffer = ctypes.addressof(out_buf) + hdr_sz
                    return 0

            return _BufNtdll()

        # 1. Valid UTF-16-LE with ASCII, CJK, and emoji surrogate pair
        valid_str = r'C:\测试\🚀\cmd.exe /c "refresh.bat"'
        got_valid = wt._read_nt_process_cmdline(_make_fake_ntdll(valid_str.encode("utf-16-le")), 1)
        self.assertEqual(got_valid, valid_str)

        # 2. Odd-byte truncated UNICODE_STRING.Length returns "" safely without decode errors
        got_odd = wt._read_nt_process_cmdline(_make_fake_ntdll(b"a\x00b\x00\x63", reported_len=5), 1)
        self.assertEqual(got_odd, "")

        # 3. Truncated high surrogate & unpaired low surrogate decode cleanly with replacement char
        trunc_hi = "cmd ".encode("utf-16-le") + b"\x3d\xd8"
        got_hi = wt._read_nt_process_cmdline(_make_fake_ntdll(trunc_hi), 1)
        self.assertEqual(got_hi, "cmd \ufffd")
        self.assertIsInstance(got_hi.encode("utf-8"), bytes)

        unpaired_lo = b"a\x00\x00\xdcb\x00"
        got_lo = wt._read_nt_process_cmdline(_make_fake_ntdll(unpaired_lo), 1)
        self.assertEqual(got_lo, "a\ufffdb")
        self.assertIsInstance(got_lo.encode("utf-8"), bytes)

    def test_refresh_bat_execution_and_collect_cli_immediate_progress(self) -> None:
        bat_path = ROOT_DIR / "refresh.bat"
        bat_bytes = bat_path.read_bytes()
        bat_text = bat_bytes.decode("ascii")
        for expected in ("title Antigravity Token Dashboard", "--wt-child", "shift /1", "-B -m server_core.win_terminal"):
            self.assertIn(expected, bat_text)
        self.assertNotIn("where python", bat_text)
        self.assertNotIn("where py", bat_text)
        self.assertNotIn(b"\n", bat_bytes.replace(b"\r\n", b""))

        proc = subprocess.run(
            [sys.executable, "-Wa", "-B", "-m", "server_core.win_terminal", "refresh.bat"],
            cwd=str(ROOT_DIR), env=dict(os.environ, NO_WT="1"), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=10,
        )
        self.assertEqual((proc.returncode, proc.stderr), (1, ""))

        if sys.platform == "win32":
            cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            for bad_port in ("99999", "0", "08765", "+8765", "87_65", " 8765 ", 'foo"&echo PWNED_PORT'):
                bad_port_proc = subprocess.run(
                    ["cmd.exe", "/c", str(bat_path), "--wt-child"],
                    cwd=str(ROOT_DIR), env=dict(os.environ, NO_WT="1", PORT=bad_port),
                    input="\r\n", capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=10, creationflags=cflags,
                )
                self.assertEqual(bad_port_proc.returncode, 1, msg=bad_port)
                self.assertIn("[ERROR] Invalid PORT value", bad_port_proc.stdout)
                self.assertNotIn("PWNED_PORT\n", bad_port_proc.stdout)

            # Verify special path chars (`!`, `;`, `&`, `(1)`, spaces) + `cmd /v:on` + `NoDefaultCurrentDirectoryInExePath=1`.
            with tempfile.TemporaryDirectory() as tmp:
                special_dir = pathlib.Path(tmp) / "combo (1) & semi;bang! dir"
                special_dir.mkdir()
                special_bat = special_dir / "refresh.bat"
                special_bat.write_bytes(bat_bytes)
                nd_proc = subprocess.run(
                    ["cmd.exe", "/v:on", "/c", "call", r".\refresh.bat", "--wt-child"],
                    cwd=str(special_dir),
                    env=dict(os.environ, NO_WT="1", NoDefaultCurrentDirectoryInExePath="1", PORT="99999"),
                    input="\r\n", capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=10, creationflags=cflags,
                )
                self.assertEqual((nd_proc.returncode, nd_proc.stderr), (1, ""))
                self.assertIn('[ERROR] Invalid PORT value: "99999"', nd_proc.stdout)

            # Verify both 127.0.0.1 and wildcard 0.0.0.0 foreign listeners (HTTP 404 & raw TCP close) trigger port_in_use.
            for bind_host in ("127.0.0.1", "0.0.0.0"):
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occ:
                    occ.bind((bind_host, 0))
                    occ.listen(2)
                    occ_port = str(occ.getsockname()[1])

                    def _reply_foreign(srv_sock: socket.socket = occ) -> None:
                        try:
                            conn, _ = srv_sock.accept()
                        except OSError:
                            return
                        with conn:
                            try:
                                conn.recv(512)
                                conn.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                            except OSError:
                                pass

                    worker = threading.Thread(target=_reply_foreign, daemon=True)
                    worker.start()
                    in_use_proc = subprocess.run(
                        ["cmd.exe", "/c", str(bat_path), "--wt-child"],
                        cwd=str(ROOT_DIR), env=dict(os.environ, NO_WT="1", PORT=occ_port),
                        input="\r\n", capture_output=True, text=True, encoding="utf-8", errors="replace",
                        timeout=10, creationflags=cflags,
                    )
                    worker.join(timeout=2)
                self.assertEqual(in_use_proc.returncode, 1, msg=bind_host)
                self.assertIn("[INFO] Checking local dashboard status", in_use_proc.stdout)
                self.assertIn("is already in use by another process", in_use_proc.stdout)

        # Also execute shared `server_core.launcher_probe` (used by both `refresh.sh` and `refresh.bat`)
        sh_text = (ROOT_DIR / "refresh.sh").read_text("ascii")
        self.assertIn("-B -m server_core.launcher_probe", sh_text)
        for bad_sh_port in ("99999", "0", "08765", "+8765", "87_65", " 8765 "):
            rc_bad = subprocess.run(
                [sys.executable, "-B", "-m", "server_core.launcher_probe", bad_sh_port],
                cwd=str(ROOT_DIR), timeout=5,
            ).returncode
            self.assertEqual(rc_bad, 3, msg=bad_sh_port)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as raw_occ:
            raw_occ.bind(("0.0.0.0", 0))
            raw_occ.listen(2)
            raw_port_str = str(raw_occ.getsockname()[1])

            def _close_immediately(srv_sock: socket.socket = raw_occ) -> None:
                try:
                    conn, _ = srv_sock.accept()
                    conn.close()
                except OSError:
                    pass

            t_raw = threading.Thread(target=_close_immediately, daemon=True)
            t_raw.start()
            rc_occ = subprocess.run(
                [sys.executable, "-B", "-m", "server_core.launcher_probe", raw_port_str],
                cwd=str(ROOT_DIR), timeout=5,
            ).returncode
            t_raw.join(timeout=2)
        self.assertEqual(rc_occ, 2)

        buf = io.StringIO()
        with (
            mock.patch.object(collect, "configure_stdio"),
            mock.patch.object(collect, "run_collect", side_effect=lambda **_kw: (self.assertIn("正在扫描", buf.getvalue()), {})[1]),
            mock.patch("sys.stdout", buf),
        ):
            self.assertEqual(collect.main(["--root", "D:/r", "--out", "D:/o"]), 0)
        with mock.patch.object(collect, "configure_stdio"), mock.patch.object(collect, "run_collect", return_value={}), mock.patch("sys.stdout", None):
            self.assertEqual(collect.main(["--full"]), 0)
