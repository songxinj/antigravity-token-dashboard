"""Low-level Win32 console window and process ancestor inspection via ctypes."""

from __future__ import annotations

import ctypes
import ntpath
import os
import sys
from collections.abc import Callable
from typing import Any, NamedTuple

LEGACY_CONSOLE_CLASS = "ConsoleWindowClass"
PSEUDO_CONSOLE_CLASS = "PseudoConsoleWindow"
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PROCESS_BASIC_INFORMATION = 0
_PROCESS_COMMAND_LINE_INFORMATION = 60
_MAX_CMDLINE_BUFFER_BYTES = 1 << 20
_MAX_PARENT_CHAIN_DEPTH = 4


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


class _ProcessBasicInformation(ctypes.Structure):
    _fields_ = [
        ("ExitStatus", ctypes.c_void_p),
        ("PebBaseAddress", ctypes.c_void_p),
        ("AffinityMask", ctypes.c_size_t),
        ("BasePriority", ctypes.c_void_p),
        ("UniqueProcessId", ctypes.c_size_t),
        ("InheritedFromUniqueProcessId", ctypes.c_size_t),
    ]


_CACHED_APIS: _Win32Apis | None = None


def is_exe_named(image_path: str, stem: str) -> bool:
    base = ntpath.basename(image_path).strip().lower()
    target = stem.lower()
    return base in (f"{target}.exe", target)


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
    raw_addr = ctypes.addressof(raw)
    if (
        not ustr.Buffer
        or ustr.Length == 0
        or (ustr.Length % 2) != 0
        or ustr.Buffer < raw_addr
        or (ustr.Buffer + ustr.Length) > (raw_addr + buf_size)
    ):
        return ""
    return ctypes.string_at(ustr.Buffer, ustr.Length).decode("utf-16-le", errors="replace")


def _query_parent_pid(apis: _Win32Apis, pid: int) -> int:
    if pid <= 0:
        return 0
    handle = apis.kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return 0
    try:
        pbi = _ProcessBasicInformation()
        needed = ctypes.c_ulong(0)
        status = apis.ntdll.NtQueryInformationProcess(
            handle, _PROCESS_BASIC_INFORMATION, ctypes.byref(pbi), ctypes.sizeof(pbi), ctypes.byref(needed)
        )
        return int(pbi.InheritedFromUniqueProcessId) if status == 0 else 0
    finally:
        apis.kernel32.CloseHandle(handle)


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


def _walk_parent_chain_for_cmd(
    apis: _Win32Apis,
    start_pid: int,
    skip_pid: int,
) -> tuple[int, str, str] | None:
    """Walk up parent PIDs (e.g. `python.exe -> py.exe -> cmd.exe`) to find hosting `cmd.exe`."""
    cur_pid = start_pid
    seen: set[int] = {skip_pid}
    first_result: tuple[int, str, str] | None = None
    for _ in range(_MAX_PARENT_CHAIN_DEPTH):
        if cur_pid <= 0 or cur_pid in seen:
            break
        seen.add(cur_pid)
        img, cmd = _query_process_image_and_cmdline(apis, cur_pid)
        if first_result is None:
            first_result = (cur_pid, img, cmd)
        if is_exe_named(img, "cmd"):
            return cur_pid, img, cmd
        cur_pid = _query_parent_pid(apis, cur_pid)
    return first_result


def inspect_console_window_with_loader(
    *,
    apis: Any = None,
    ppid_fn: Callable[[], int] = os.getppid,
    include_pseudo: bool = False,
    load_apis_fn: Callable[[], _Win32Apis] = _load_win32_apis,
) -> ConsoleWindowInfo | None:
    """Inspect current Win32 console window class, visibility, and root owner process."""
    try:
        if apis is None:
            if sys.platform != "win32":
                return None
            apis = load_apis_fn()
        hwnd = apis.kernel32.GetConsoleWindow()
        if not hwnd:
            return None
        hwnd_int = int(hwnd)
        visible = bool(apis.user32.IsWindowVisible(hwnd))
        cls_buf = ctypes.create_unicode_buffer(256)
        cls_len = apis.user32.GetClassNameW(hwnd, cls_buf, len(cls_buf))
        class_name = cls_buf.value if cls_len > 0 else ""

        allowed = (LEGACY_CONSOLE_CLASS, PSEUDO_CONSOLE_CLASS) if include_pseudo else (LEGACY_CONSOLE_CLASS,)
        if not visible or class_name not in allowed:
            return ConsoleWindowInfo(hwnd_int, visible, class_name, 0, "", "")

        owner_dw = ctypes.c_ulong(0)
        apis.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner_dw))
        target_pid = int(owner_dw.value) or ppid_fn()
        image, cmdline = _query_process_image_and_cmdline(apis, target_pid)
        if class_name == LEGACY_CONSOLE_CLASS and is_exe_named(image, "conhost"):
            ancestor = _walk_parent_chain_for_cmd(apis, ppid_fn(), target_pid)
            if ancestor is not None:
                target_pid, image, cmdline = ancestor
        return ConsoleWindowInfo(hwnd_int, visible, class_name, target_pid, image, cmdline)
    except (OSError, AttributeError, ValueError):
        return None


def set_window_visibility_with_loader(
    hwnd: int,
    cmd_show: int,
    *,
    apis: Any = None,
    load_apis_fn: Callable[[], _Win32Apis] = _load_win32_apis,
) -> bool:
    if not hwnd:
        return False
    try:
        if apis is None:
            if sys.platform != "win32":
                return False
            apis = load_apis_fn()
        return bool(apis.user32.ShowWindow(hwnd, cmd_show))
    except (OSError, AttributeError, ValueError):
        return False
