"""Executable discovery, JSON normalization, and atomic disk cache I/O for `server_core.quota`."""

from __future__ import annotations

import json
import math
import os
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from server_core.atomic_io import (
    replace_atomic as _replace_atomic,
    unlink_quietly as _unlink_quietly,
    write_text_atomic,
)
from server_core.cache import read_file_bytes_with_retry

QUOTA_CACHE_FILENAME = "quota_cache.json"
QUOTA_CMD_TIMEOUT_SEC = 20.0
_AGY_BIN_CACHE_TTL_SEC = 30.0
_WINDOW_ORDER = {"5h": 0, "weekly": 1}
_AGY_SUBPROCESS_LOCK = threading.Lock()
_AGY_BIN_CACHE_LOCK = threading.Lock()
_AGY_BIN_CACHE: tuple[float, str | None] | None = None


def clear_agy_executable_cache() -> None:
    """Clear the cached `agy` CLI executable lookup (used in unit tests)."""
    global _AGY_BIN_CACHE
    with _AGY_BIN_CACHE_LOCK:
        _AGY_BIN_CACHE = None


def _resolve_agy_executable(which_fn: Callable[[str], str | None]) -> str | None:
    found = which_fn("agy")
    if found:
        return found
    try:
        home = Path.home()
    except RuntimeError:
        return None
    exe_name = "agy.exe" if os.name == "nt" else "agy"
    for cand in (home / ".gemini" / "antigravity" / "bin" / exe_name, home / ".gemini" / "bin" / exe_name):
        if cand.is_file():
            return str(cand)
    return None


class AgyCommandError(RuntimeError):
    """Raised when `agy usage --json` exits with a non-zero status code."""

    def __init__(self, returncode: int, stderr_summary: str = "") -> None:
        self.returncode = int(returncode)
        self.stderr_summary = stderr_summary
        detail = f": {stderr_summary}" if stderr_summary else ""
        super().__init__(f"agy usage 退出码 {self.returncode}{detail}")


def find_agy_executable(*, which_fn: Callable[[str], str | None] = shutil.which) -> str | None:
    """Locate the local `agy` CLI executable via PATH or standard `~/.gemini` bin paths."""
    global _AGY_BIN_CACHE
    if which_fn is not shutil.which:
        return _resolve_agy_executable(which_fn)
    now = time.monotonic()
    with _AGY_BIN_CACHE_LOCK:
        cached = _AGY_BIN_CACHE
    if cached is not None and (now - cached[0]) < _AGY_BIN_CACHE_TTL_SEC:
        if cached[1] is None or os.path.isfile(cached[1]):
            return cached[1]
    resolved = _resolve_agy_executable(which_fn)
    with _AGY_BIN_CACHE_LOCK:
        _AGY_BIN_CACHE = (now, resolved)
    return resolved


def _normalize_fraction(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    num = float(val)
    if not math.isfinite(num):
        return None
    return max(0.0, min(1.0, num))


def normalize_bucket(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    frac = _normalize_fraction(raw.get("remaining_fraction"))
    if frac is None:
        return None
    return {
        "id": str(raw.get("id") or "").strip(),
        "name": str(raw.get("name") or "").strip(),
        "description": str(raw.get("description") or "").strip(),
        "window": str(raw.get("window") or "").strip().lower(),
        "remaining_fraction": frac,
        "reset_time": str(raw.get("reset_time") or "").strip(),
    }


def normalize_group(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()
    if not name:
        return None
    raw_buckets = raw.get("buckets")
    indexed: list[tuple[int, dict[str, Any]]] = []
    if isinstance(raw_buckets, list):
        for idx, item in enumerate(raw_buckets):
            norm = normalize_bucket(item)
            if norm is not None:
                indexed.append((idx, norm))
    indexed.sort(key=lambda pair: (_WINDOW_ORDER.get(pair[1]["window"], 2), pair[0]))
    return {
        "name": name,
        "description": str(raw.get("description") or "").strip(),
        "buckets": [pair[1] for pair in indexed],
    }


def parse_agy_usage_output(stdout_bytes: bytes) -> tuple[str, list[dict[str, Any]]]:
    parsed = json.loads(stdout_bytes.decode("utf-8-sig"))
    if not isinstance(parsed, dict):
        raise ValueError("agy usage 输出不是 JSON 对象")
    status = str(parsed.get("status") or "").strip().upper()
    if status and status != "SUCCESS":
        raise ValueError(f"agy usage 返回状态异常: {status}")
    cmd = parsed.get("command")
    data = cmd.get("data") if isinstance(cmd, dict) else None
    if not isinstance(data, dict):
        raise ValueError("agy usage 缺少 command.data")
    description = str(data.get("description") or "").strip()
    raw_groups = data.get("groups")
    groups = [normalize_group(g) for g in raw_groups] if isinstance(raw_groups, list) else []
    return description, [g for g in groups if g is not None]


def _close_pipes_quietly(proc: Any) -> None:
    for stream in (getattr(proc, "stdin", None), getattr(proc, "stdout", None), getattr(proc, "stderr", None)):
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass


def _terminate_process_tree(proc: Any) -> None:
    pid = getattr(proc, "pid", None)
    if os.name == "nt":
        if pid is not None:
            try:
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(pid)],
                    shell=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5.0,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except (OSError, subprocess.SubprocessError):
                pass
    elif pid is not None:
        killpg = getattr(os, "killpg", None)
        if callable(killpg):
            try:
                killpg(pid, getattr(signal, "SIGKILL", 9))
            except (ProcessLookupError, PermissionError, OSError):
                pass
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass


def _run_command_with_process_group(cmd: list[str], timeout: float) -> subprocess.CompletedProcess[bytes]:
    popen_kwargs: dict[str, Any] = {
        "shell": False,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    else:
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(cmd, **popen_kwargs)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        return subprocess.CompletedProcess(cmd, proc.returncode, stdout=stdout, stderr=stderr)
    except subprocess.TimeoutExpired:
        _terminate_process_tree(proc)
        try:
            proc.communicate(timeout=1.0)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            pass
        finally:
            _close_pipes_quietly(proc)
            try:
                proc.wait(timeout=1.0)
            except (subprocess.TimeoutExpired, OSError):
                pass
        raise
    except BaseException:
        if proc.poll() is None:
            _terminate_process_tree(proc)
        _close_pipes_quietly(proc)
        try:
            proc.wait(timeout=1.0)
        except (subprocess.TimeoutExpired, OSError):
            pass
        raise
    finally:
        _close_pipes_quietly(proc)


def _summarize_stderr(stderr_raw: Any, max_chars: int = 200) -> str:
    if not stderr_raw:
        return ""
    if isinstance(stderr_raw, bytes):
        text = stderr_raw.decode("utf-8", errors="replace")
    else:
        text = str(stderr_raw)
    compact = " ".join(text.split()).strip()
    if len(compact) <= max_chars:
        return compact
    return compact[: max_chars - 1] + "…"


def run_agy_usage(
    agy_bin: str,
    *,
    runner: Callable[..., Any] = subprocess.run,
    timeout: float = QUOTA_CMD_TIMEOUT_SEC,
) -> tuple[str, list[dict[str, Any]]]:
    cmd = [agy_bin, "usage", "--json"]
    if runner is subprocess.run:
        # `agy` spawns an embedded language server + OAuth keyring check; overlapping spawns can deadlock.
        with _AGY_SUBPROCESS_LOCK:
            proc = _run_command_with_process_group(cmd, float(timeout))
    else:
        kwargs: dict[str, Any] = {"shell": False, "capture_output": True, "timeout": float(timeout)}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = runner(cmd, **kwargs)
    returncode = int(getattr(proc, "returncode", 1))
    if returncode != 0:
        raise AgyCommandError(returncode, _summarize_stderr(getattr(proc, "stderr", b"")))
    stdout_raw = getattr(proc, "stdout", b"")
    stdout_bytes = stdout_raw.encode("utf-8") if isinstance(stdout_raw, str) else bytes(stdout_raw or b"")
    return parse_agy_usage_output(stdout_bytes)


def write_disk_cache(cache_path: Path, snapshot: dict[str, Any]) -> None:
    encoded = json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n"
    write_text_atomic(cache_path, encoded, replace_fn=_replace_atomic)


def read_disk_cache(cache_path: Path) -> dict[str, Any] | None:
    try:
        raw = read_file_bytes_with_retry(cache_path).decode("utf-8-sig")
        loaded = json.loads(raw)
    except (FileNotFoundError, OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(loaded, dict):
        return None
    fetched_at = loaded.get("fetched_at")
    if (
        isinstance(fetched_at, bool)
        or not isinstance(fetched_at, (int, float))
        or not math.isfinite(fetched_at)
        or fetched_at <= 0
    ):
        return None
    raw_groups = loaded.get("groups")
    groups = [normalize_group(g) for g in raw_groups] if isinstance(raw_groups, list) else []
    return {
        "fetched_at": int(fetched_at),
        "description": str(loaded.get("description") or "").strip(),
        "groups": [g for g in groups if g is not None],
    }
