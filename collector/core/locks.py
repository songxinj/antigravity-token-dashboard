"""Thread-level and cross-process advisory file locking."""

from __future__ import annotations

import errno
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

_WIN_LOCK_CONTENTION_ERRORS = frozenset((5, 32, 33))
_WIN_LOCK_ERRNOS = frozenset((errno.EACCES, errno.EDEADLK))
_POSIX_LOCK_ERRNOS = frozenset((errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES))


class _RefCountedLock:
    """Thread lock paired with an active reference count to prevent eviction TOCTOU."""

    __slots__ = ("lock", "refs")

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.refs = 0


_PROCESS_LOCKS_GUARD = threading.Lock()
_PROCESS_LOCKS: dict[str, _RefCountedLock] = {}
_MAX_PROCESS_LOCK_KEYS = 256


def _evict_idle_thread_locks() -> None:
    if len(_PROCESS_LOCKS) < _MAX_PROCESS_LOCK_KEYS:
        return
    idle_keys = [
        k for k, s in _PROCESS_LOCKS.items()
        if s.refs == 0 and not s.lock.locked()
    ]
    for k in idle_keys[: max(1, len(_PROCESS_LOCKS) // 2)]:
        _PROCESS_LOCKS.pop(k, None)


def _checkout_thread_lock(lock_key: str) -> _RefCountedLock:
    with _PROCESS_LOCKS_GUARD:
        slot = _PROCESS_LOCKS.get(lock_key)
        if slot is None:
            _evict_idle_thread_locks()
            slot = _RefCountedLock()
            _PROCESS_LOCKS[lock_key] = slot
        slot.refs += 1
        return slot


def _checkin_thread_lock(lock_key: str, slot: _RefCountedLock) -> None:
    with _PROCESS_LOCKS_GUARD:
        slot.refs = max(0, slot.refs - 1)
        if slot.refs == 0 and len(_PROCESS_LOCKS) > _MAX_PROCESS_LOCK_KEYS and _PROCESS_LOCKS.get(lock_key) is slot:
            _PROCESS_LOCKS.pop(lock_key, None)


def _is_lock_contention_error(exc: OSError) -> bool:
    """Return True iff `exc` indicates lock contention rather than a permanent OS/FS failure."""
    if os.name == "nt":
        return (
            isinstance(exc, PermissionError)
            or getattr(exc, "winerror", None) in _WIN_LOCK_CONTENTION_ERRORS
            or exc.errno in _WIN_LOCK_ERRNOS
        )
    return isinstance(exc, BlockingIOError) or exc.errno in _POSIX_LOCK_ERRNOS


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
        except OSError as exc:
            if not _is_lock_contention_error(exc):
                raise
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
    deadline = time.monotonic() + eff_timeout
    slot = _checkout_thread_lock(lock_key)
    acquired_thread = False
    fd: int | None = None
    locked_os = False
    try:
        if not slot.lock.acquire(timeout=eff_timeout):
            raise TimeoutError(f"获取线程输出锁超时: {lock_path}")
        acquired_thread = True
        fd = _prepare_lock_fd(lock_path)
        _acquire_os_lock(fd, lock_path, deadline)
        locked_os = True
        yield
    finally:
        _release_os_lock_and_close(fd, locked_os)
        if acquired_thread:
            slot.lock.release()
        _checkin_thread_lock(lock_key, slot)
