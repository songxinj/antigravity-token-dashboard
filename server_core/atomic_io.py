"""Shared atomic file replace and UTF-8 text write helpers for `server_core`."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

_TRANSIENT_WINERRORS = frozenset((5, 32, 33))


def replace_atomic(
    src: Path,
    dst: Path,
    max_attempts: int = 6,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    """Atomically replace `dst` with `src`, retrying transient Windows sharing/permission locks."""
    delay = 0.03
    attempts = max(1, int(max_attempts))
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            is_transient = isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in _TRANSIENT_WINERRORS
            if not is_transient or attempt >= attempts - 1:
                raise
            sleep_fn(delay)
            delay = min(delay * 1.5, 0.3)


def unlink_quietly(path: Path) -> None:
    """Remove `path` if it exists, ignoring filesystem errors."""
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def write_text_atomic(
    target: Path,
    content: str,
    *,
    replace_fn: Callable[[Path, Path], None] = replace_atomic,
) -> None:
    """Write UTF-8 text to a sibling temp file, fsync, and atomically replace `target`."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        replace_fn(tmp, target)
    finally:
        unlink_quietly(tmp)
