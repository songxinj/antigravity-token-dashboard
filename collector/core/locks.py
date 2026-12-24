"""Thread-level and cross-process advisory file locking."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl

_PROCESS_LOCKS_GUARD = threading.Lock()
_PROCESS_LOCKS: dict[str, threading.Lock] = {}
_MAX_PROCESS_LOCK_KEYS = 256


def _get_thread_lock(lock_key: str) -> threading.Lock:
    with _PROCESS_LOCKS_GUARD:
        lock = _PROCESS_LOCKS.get(lock_key)
        if lock is not None:
            return lock
        if len(_PROCESS_LOCKS) >= _MAX_PROCESS_LOCK_KEYS:
            idle_keys = [k for k, lk in _PROCESS_LOCKS.items() if not lk.locked()]
            for k in idle_keys[: len(_PROCESS_LOCKS) // 2]:
                _PROCESS_LOCKS.pop(k, None)
        lock = threading.Lock()
        _PROCESS_LOCKS[lock_key] = lock
        return lock


def _prepare_lock_fd(lock_path: Path) -> int:
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o666)
    if os.name == "nt":
        try:
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"\x00")
        except OSError:
            pass
    return fd


def _acquire_os_lock(fd: int, lock_path: Path, deadline: float) -> None:
    delay = 0.02
    while True:
        try:
            if os.name == "nt":
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except (BlockingIOError, PermissionError, OSError) as exc:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"获取跨进程输出锁超时: {lock_path}") from exc
            time.sleep(delay)
            delay = min(delay * 1.5, 0.2)


def _release_os_lock_and_close(fd: int | None, locked_os: bool) -> None:
    if fd is None:
        return
    if locked_os:
        try:
            if os.name == "nt":
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
    try:
        os.close(fd)
    except OSError:
        pass


@contextmanager
def interprocess_file_lock(lock_path: Path, *, timeout_sec: float = 30.0) -> Iterator[None]:
    """Acquire an exclusive thread + cross-process advisory lock on `lock_path`."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        lock_key = os.path.normcase(str(lock_path.resolve()))
    except OSError:
        lock_key = os.path.normcase(str(lock_path))

    eff_timeout = max(0.1, float(timeout_sec))
    thread_lock = _get_thread_lock(lock_key)
    deadline = time.monotonic() + eff_timeout
    if not thread_lock.acquire(timeout=eff_timeout):
        raise TimeoutError(f"获取线程输出锁超时: {lock_path}")

    fd: int | None = None
    locked_os = False
    try:
        fd = _prepare_lock_fd(lock_path)
        _acquire_os_lock(fd, lock_path, deadline)
        locked_os = True
        yield
    finally:
        _release_os_lock_and_close(fd, locked_os)
        thread_lock.release()
