"""Bootstrap helper to upgrade double-clicked legacy CMD console windows to Windows Terminal.

When Explorer double-clicks `refresh.bat` while only an elevated `WindowsTerminal.exe` is running,
Windows DCOM `ITerminalHandoff*` fails with `E_NOINTERFACE` across integrity levels and falls back
to a classic `conhost.exe` (`ConsoleWindowClass`) window running `cmd.exe /c "..."`. This module
detects that fallback condition via Win32 APIs, hides the legacy console window, and spawns a
normal-integrity `wt.exe` session (`--wt-child`).
"""

from __future__ import annotations

import ctypes
import ntpath
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any, NamedTuple

LEGACY_CONSOLE_CLASS = "ConsoleWindowClass"
PSEUDO_CONSOLE_CLASS = "PseudoConsoleWindow"
DEFAULT_TITLE = "Antigravity Token Dashboard"
DEFAULT_SCRIPT_NAME = "refresh.bat"
WT_CHILD_FLAG = "--wt-child"
PAUSE_IF_TRANSIENT_FLAG = "--pause-if-transient"
DEFAULT_TRANSIENT_PAUSE_SEC = 1.5
SW_HIDE = 0
SW_SHOW = 5

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PROCESS_COMMAND_LINE_INFORMATION = 60
_MAX_CMDLINE_BUFFER_BYTES = 1 << 20
_FALSY_ENV_VALUES = frozenset({"", "0", "false", "no", "off"})
_FORBIDDEN_SCRIPT_CHARS = frozenset('\x00\r\n"')
_UNSAFE_WT_SCRIPT_CHARS = frozenset("&|^<>()%!")
_CMD_ATTACHED_SWITCH_RE = re.compile(r"^(.*?(?:^|[\\/])cmd(?:\.exe)?)(/.*)$", re.IGNORECASE)
_CMD_SWITCH_TOKEN_RE = re.compile(r"^/([A-Za-z]+(?::[A-Za-z0-9_+-]+)?)")


class ConsoleWindowInfo(NamedTuple):
    hwnd: int
    visible: bool
    class_name: str
    owner_pid: int
    host_image: str
    host_cmdline: str


class _Win32Apis(NamedTuple):
    kernel32: Any
    user32: Any
    ntdll: Any


class _UnicodeString(ctypes.Structure):
    _fields_ = [("Length", ctypes.c_ushort), ("MaximumLength", ctypes.c_ushort), ("Buffer", ctypes.c_void_p)]


_CACHED_APIS: _Win32Apis | None = None


def _is_truthy_env(value: str | None) -> bool:
    return value is not None and value.strip().lower() not in _FALSY_ENV_VALUES


def _is_exe_named(image_path: str, stem: str) -> bool:
    base = ntpath.basename(image_path).strip().lower()
    target = stem.lower()
    return base in (f"{target}.exe", target)


def _escape_wt_arg(value: str) -> str:
    return value.replace(";", r"\;")


def _normalize_cmd_script_arg(clean_script: str) -> str:
    return clean_script if ("\\" in clean_script or "/" in clean_script) else rf".\{clean_script}"


def _is_safe_script_arg(clean_script: str, *, require_wt_safe: bool = False) -> bool:
    if not clean_script or any(ch in _FORBIDDEN_SCRIPT_CHARS for ch in clean_script):
        return False
    if require_wt_safe and any(ch in _UNSAFE_WT_SCRIPT_CHARS for ch in clean_script):
        return False
    return True


def _is_unc_or_mapped_unc_workdir(work_dir: str, *, check_realpath: bool) -> bool:
    if not work_dir or work_dir.startswith("\\\\"):
        return True
    if not check_realpath:
        return False
    try:
        resolved = os.path.realpath(work_dir)
    except OSError:
        return False
    return resolved.startswith("\\\\")


def _cmdline_mentions_script(cmdline: str, script_name: str) -> bool:
    base = ntpath.basename(script_name).strip().lower()
    stem, _ = ntpath.splitext(base)
    target = stem or base
    return bool(target) and target in cmdline.lower()


def _strip_cmd_executable(cmdline: str) -> str:
    text = cmdline.lstrip()
    if not text:
        return ""
    if text.startswith('"'):
        end_quote = text.find('"', 1)
        return text[end_quote + 1 :] if end_quote > 0 else ""
    tok0 = text.split(None, 1)[0]
    rest = text[len(tok0) :]
    attached = _CMD_ATTACHED_SWITCH_RE.match(tok0)
    return (attached.group(2) + rest) if attached else rest


def has_cmd_c_switch(cmdline: str) -> bool:
    """Return True iff `cmdline` invokes `cmd.exe` in transient `/c` mode (and not `/k`)."""
    rest = _strip_cmd_executable(cmdline)
    while True:
        rest = rest.lstrip()
        if not rest or not rest.startswith("/"):
            return False
        match = _CMD_SWITCH_TOKEN_RE.match(rest)
        if not match:
            return False
        switch_name = match.group(1).lower()
        after = rest[match.end() :]
        if after and after[0] not in ' \t\r\n/"':
            return False
        if switch_name == "k":
            return False
        if switch_name == "c":
            return bool(after.strip())
        rest = after


def _load_win32_apis() -> _Win32Apis:
    global _CACHED_APIS
    if _CACHED_APIS is not None:
        return _CACHED_APIS
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll")

    k32.GetConsoleWindow.argtypes, k32.GetConsoleWindow.restype = [], wintypes.HWND
    k32.OpenProcess.argtypes, k32.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE
    k32.CloseHandle.argtypes, k32.CloseHandle.restype = [wintypes.HANDLE], wintypes.BOOL
    k32.QueryFullProcessImageNameW.argtypes, k32.QueryFullProcessImageNameW.restype = (
        [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL,
    )
    u32.IsWindowVisible.argtypes, u32.IsWindowVisible.restype = [wintypes.HWND], wintypes.BOOL
    u32.GetClassNameW.argtypes, u32.GetClassNameW.restype = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int
    u32.ShowWindow.argtypes, u32.ShowWindow.restype = [wintypes.HWND, ctypes.c_int], wintypes.BOOL
    u32.GetWindowThreadProcessId.argtypes, u32.GetWindowThreadProcessId.restype = (
        [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD,
    )
    ntdll.NtQueryInformationProcess.argtypes, ntdll.NtQueryInformationProcess.restype = (
        [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)], ctypes.c_long,
    )
    _CACHED_APIS = _Win32Apis(k32, u32, ntdll)
    return _CACHED_APIS


def _read_nt_process_cmdline(ntdll: Any, handle: Any) -> str:
    needed = ctypes.c_ulong(0)
    ntdll.NtQueryInformationProcess(handle, _PROCESS_COMMAND_LINE_INFORMATION, None, 0, ctypes.byref(needed))
    buf_size = int(needed.value)
    if buf_size < ctypes.sizeof(_UnicodeString) or buf_size > _MAX_CMDLINE_BUFFER_BYTES:
        return ""
    raw = ctypes.create_string_buffer(buf_size)
    if ntdll.NtQueryInformationProcess(handle, _PROCESS_COMMAND_LINE_INFORMATION, raw, buf_size, ctypes.byref(needed)) != 0:
        return ""
    ustr = _UnicodeString.from_buffer(raw)
    if not ustr.Buffer or ustr.Length == 0 or ustr.Length > buf_size:
        return ""
    return ctypes.wstring_at(ustr.Buffer, ustr.Length // 2)


def _query_process_image_and_cmdline(apis: _Win32Apis, pid: int) -> tuple[str, str]:
    if pid <= 0:
        return "", ""
    handle = apis.kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return "", ""
    try:
        img_buf = ctypes.create_unicode_buffer(2048)
        img_len = ctypes.c_ulong(len(img_buf))
        image = img_buf.value if apis.kernel32.QueryFullProcessImageNameW(handle, 0, img_buf, ctypes.byref(img_len)) else ""
        return image, _read_nt_process_cmdline(apis.ntdll, handle)
    finally:
        apis.kernel32.CloseHandle(handle)


def inspect_console_window(
    *, apis: Any = None, ppid_fn: Callable[[], int] = os.getppid, include_pseudo: bool = False,
) -> ConsoleWindowInfo | None:
    """Inspect current Win32 console window class, visibility, and root owner process."""
    try:
        if apis is None:
            if sys.platform != "win32":
                return None
            apis = _load_win32_apis()

        hwnd = apis.kernel32.GetConsoleWindow()
        if not hwnd:
            return None
        hwnd_int = int(hwnd)
        visible = bool(apis.user32.IsWindowVisible(hwnd))
        cls_buf = ctypes.create_unicode_buffer(256)
        cls_len = apis.user32.GetClassNameW(hwnd, cls_buf, len(cls_buf))
        class_name = cls_buf.value if cls_len > 0 else ""

        allowed_classes = (LEGACY_CONSOLE_CLASS, PSEUDO_CONSOLE_CLASS) if include_pseudo else (LEGACY_CONSOLE_CLASS,)
        if not visible or class_name not in allowed_classes:
            return ConsoleWindowInfo(hwnd_int, visible, class_name, 0, "", "")

        owner_dw = ctypes.c_ulong(0)
        apis.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner_dw))
        target_pid = int(owner_dw.value) or ppid_fn()
        image, cmdline = _query_process_image_and_cmdline(apis, target_pid)
        if class_name == LEGACY_CONSOLE_CLASS and _is_exe_named(image, "conhost"):
            fallback_pid = ppid_fn()
            if fallback_pid > 0 and fallback_pid != target_pid:
                target_pid = fallback_pid
                image, cmdline = _query_process_image_and_cmdline(apis, target_pid)
        return ConsoleWindowInfo(hwnd_int, visible, class_name, target_pid, image, cmdline)
    except (OSError, AttributeError, ValueError):
        return None


def set_window_visibility(hwnd: int, cmd_show: int, *, apis: Any = None) -> bool:
    if not hwnd:
        return False
    try:
        if apis is None:
            if sys.platform != "win32":
                return False
            apis = _load_win32_apis()
        return bool(apis.user32.ShowWindow(hwnd, cmd_show))
    except (OSError, AttributeError, ValueError):
        return False


def _env_blocks_wt(env: Mapping[str, str]) -> bool:
    if env.get("WT_SESSION", "").strip():
        return True
    return any(_is_truthy_env(env.get(key)) for key in ("CI", "NO_WT", "AGY_WT_CHILD"))


def _is_transient_cmd_owner(info: ConsoleWindowInfo | None, script_name: str, *, allow_pseudo: bool) -> bool:
    if info is None or not info.hwnd or not info.visible:
        return False
    allowed = (LEGACY_CONSOLE_CLASS, PSEUDO_CONSOLE_CLASS) if allow_pseudo else (LEGACY_CONSOLE_CLASS,)
    if info.class_name not in allowed:
        return False
    return (
        _is_exe_named(info.host_image, "cmd")
        and has_cmd_c_switch(info.host_cmdline)
        and _cmdline_mentions_script(info.host_cmdline, script_name)
    )


def should_pause_before_exit(
    script_name: str = DEFAULT_SCRIPT_NAME, *, argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None, platform_name: str | None = None,
    inspect_fn: Callable[[], ConsoleWindowInfo | None] | None = None,
) -> bool:
    """Return True when a hot-sync console window would close immediately on `exit /b 0`."""
    cur_env = os.environ if env is None else env
    if _is_truthy_env(cur_env.get("CI")):
        return False
    if (sys.platform if platform_name is None else platform_name) != "win32":
        return False
    if (argv is not None and WT_CHILD_FLAG in argv) or _is_truthy_env(cur_env.get("AGY_WT_CHILD")):
        return True
    clean_script = script_name.strip()
    if not _is_safe_script_arg(clean_script):
        return False
    info = inspect_fn() if inspect_fn is not None else inspect_console_window(include_pseudo=True)
    return _is_transient_cmd_owner(info, clean_script, allow_pseudo=True)


def maybe_relaunch_in_wt(
    script_name: str = DEFAULT_SCRIPT_NAME, *, argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None, cwd: str | None = None, platform_name: str | None = None,
    which_fn: Callable[[str], str | None] = shutil.which,
    inspect_fn: Callable[[], ConsoleWindowInfo | None] | None = None,
    show_window_fn: Callable[[int, int], bool] | None = None,
    popen_fn: Callable[..., Any] = subprocess.Popen, title: str = DEFAULT_TITLE,
) -> int:
    """Return 0 if relaunched into `wt.exe`, or 1 when current terminal should continue."""
    if argv is not None and WT_CHILD_FLAG in argv:
        return 1
    clean_script = script_name.strip()
    if not _is_safe_script_arg(clean_script, require_wt_safe=True):
        return 1
    if (sys.platform if platform_name is None else platform_name) != "win32":
        return 1
    if _env_blocks_wt(os.environ if env is None else env):
        return 1

    info = (inspect_fn or inspect_console_window)()
    if not _is_transient_cmd_owner(info, clean_script, allow_pseudo=False):
        return 1
    assert info is not None
    wt_exe = which_fn("wt.exe")
    if not wt_exe:
        return 1

    work_dir = os.getcwd() if cwd is None else cwd
    if _is_unc_or_mapped_unc_workdir(work_dir, check_realpath=(cwd is None)):
        return 1
    do_show = show_window_fn or set_window_visibility
    script_target = _normalize_cmd_script_arg(clean_script)
    wt_cmd = [
        wt_exe, "-d", _escape_wt_arg(work_dir), "--title", _escape_wt_arg(title),
        "cmd.exe", "/c", "call", _escape_wt_arg(script_target), WT_CHILD_FLAG,
    ]
    hidden = False
    try:
        do_show(info.hwnd, SW_HIDE)
        hidden = True
        popen_fn(wt_cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    except Exception:
        if hidden:
            try:
                do_show(info.hwnd, SW_SHOW)
            except Exception:
                pass
        return 1
    return 0


def main(argv: Sequence[str] | None = None, *, sleep_fn: Callable[[float], None] = time.sleep) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    script_arg = next(
        (arg.strip() for arg in raw_args if arg.strip() and not arg.lstrip().startswith("-")),
        DEFAULT_SCRIPT_NAME,
    )
    if PAUSE_IF_TRANSIENT_FLAG in raw_args:
        if should_pause_before_exit(script_arg, argv=raw_args):
            sleep_fn(DEFAULT_TRANSIENT_PAUSE_SEC)
        return 0
    if WT_CHILD_FLAG in raw_args:
        return 1
    return maybe_relaunch_in_wt(script_arg, argv=raw_args)


if __name__ == "__main__":
    raise SystemExit(main())
