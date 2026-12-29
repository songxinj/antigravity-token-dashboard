"""Atomic snapshot staging, fsynced manifest publication, and crash-recovery state machine."""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from collector.core.constants import DB_FILENAME
from collector.core.records import log_stderr
from collector.core.sqlite_io import fsync_file, replace_file_with_retry
from collector.storage.sqlite_schema import cleanup_sqlite_sidecars

_SNAPSHOT_FILES = (DB_FILENAME,)
_PENDING_SNAPSHOT = ".collect-publish"
_SCRATCH_PREFIX = ".collect-"


def _is_transient_win_lock(exc: OSError) -> bool:
    return isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 32, 33)


def _remove_tree_best_effort(
    path: Path,
    *,
    max_attempts: int = 5,
    rmtree_fn: Any = None,
    sleep_fn: Any = None,
) -> None:
    """Remove a scratch directory with short Windows lock retries without failing a committed sync."""
    if not path.exists():
        return
    do_rmtree = rmtree_fn or shutil.rmtree
    do_sleep = sleep_fn or time.sleep
    delay = 0.04
    last_exc: OSError | None = None
    for attempt in range(max_attempts):
        try:
            do_rmtree(path)
            return
        except FileNotFoundError:
            return
        except OSError as exc:
            last_exc = exc
            if not _is_transient_win_lock(exc) or attempt >= max_attempts - 1:
                break
            do_sleep(delay)
            delay = min(delay * 1.5, 0.3)
    if last_exc is not None:
        log_stderr(f"[警告] 清理临时快照目录失败 ({path.name}: {last_exc})，将在下次同步时重试清理")


@contextmanager
def managed_scratch_dir(
    out_dir: Path,
    *,
    rmtree_fn: Any = None,
    sleep_fn: Any = None,
) -> Iterator[Path]:
    """Create a `.collect-*` scratch dir and clean it up safely without failing committed writes."""
    scratch = Path(tempfile.mkdtemp(prefix=_SCRATCH_PREFIX, dir=out_dir))
    try:
        yield scratch
    finally:
        _remove_tree_best_effort(scratch, rmtree_fn=rmtree_fn, sleep_fn=sleep_fn)


def _cleanup_stale_scratch_dirs(
    out_dir: Path,
    *,
    rmtree_fn: Any = None,
    sleep_fn: Any = None,
) -> None:
    """Reap orphaned `.collect-*` temp dirs left by earlier crashed/locked cleanups."""
    try:
        entries = list(os.scandir(out_dir))
    except OSError:
        return
    for entry in entries:
        name = entry.name
        if not name.startswith(_SCRATCH_PREFIX) or name == _PENDING_SNAPSHOT:
            continue
        _remove_tree_best_effort(Path(entry.path), rmtree_fn=rmtree_fn, sleep_fn=sleep_fn)


def _link_or_copy(src: Path, dst: Path) -> None:
    try:
        os.link(src, dst)
    except FileNotFoundError:
        raise
    except OSError:
        shutil.copy2(src, dst)


def _read_rollback_manifest(
    pending: Path,
    snapshot_files: tuple[str, ...],
    *,
    explicit_files: bool,
) -> set[str]:
    """Resolve which uncommitted target files belong to this pending publication."""
    manifest_path = pending / ".manifest"
    if not manifest_path.is_file():
        return set(snapshot_files) if explicit_files else set()
    try:
        return {
            line.strip()
            for line in manifest_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
    except OSError:
        return set(snapshot_files) if explicit_files else set()


def _rollback_single_file(
    name: str,
    out_dir: Path,
    pending: Path,
    scratch_dir: Path,
    manifest: set[str],
    do_replace: Any,
) -> None:
    incoming = pending / "incoming" / name
    if incoming.exists():
        return
    previous = pending / "previous" / name
    target = out_dir / name
    if previous.exists():
        restore = scratch_dir / name
        _link_or_copy(previous, restore)
        if name.endswith(".sqlite"):
            cleanup_sqlite_sidecars(target)
        do_replace(restore, target)
        if name.endswith(".sqlite"):
            cleanup_sqlite_sidecars(target)
        return
    if name not in manifest:
        return
    try:
        do_replace(target, incoming)
    except FileNotFoundError:
        pass


def _rollback_snapshot(
    out_dir: Path,
    scratch_dir: Path,
    snapshot_files: tuple[str, ...] = _SNAPSHOT_FILES,
    *,
    explicit_files: bool = False,
    replace_fn: Any = None,
) -> None:
    """Restore previous snapshot files and quarantine uncommitted incoming artifacts."""
    do_replace = replace_fn or replace_file_with_retry
    pending = out_dir / _PENDING_SNAPSHOT
    manifest = _read_rollback_manifest(pending, snapshot_files, explicit_files=explicit_files)
    for name in reversed(snapshot_files):
        _rollback_single_file(name, out_dir, pending, scratch_dir, manifest, do_replace)
    do_replace(pending, scratch_dir / "retired")


def recover_interrupted_snapshot(
    out_dir: Path,
    *,
    rollback_fn: Any = None,
    rmtree_fn: Any = None,
    sleep_fn: Any = None,
    replace_fn: Any = None,
) -> None:
    """Restore the last complete snapshot if a writer exited during publication, then reap scratch dirs."""
    if (out_dir / _PENDING_SNAPSHOT).exists():
        with managed_scratch_dir(out_dir, rmtree_fn=rmtree_fn, sleep_fn=sleep_fn) as scratch:
            if rollback_fn is not None:
                rollback_fn(out_dir, scratch)
            else:
                _rollback_snapshot(
                    out_dir, scratch, explicit_files=False, replace_fn=replace_fn
                )
    _cleanup_stale_scratch_dirs(out_dir, rmtree_fn=rmtree_fn, sleep_fn=sleep_fn)


def publish_snapshot(
    out_dir: Path,
    incoming: Path,
    *,
    snapshot_files: tuple[str, ...] = _SNAPSHOT_FILES,
    replace_fn: Any = None,
    rollback_fn: Any = None,
) -> None:
    """Publish prepared files with fsynced manifest and rollback on failure."""
    do_replace = replace_fn or replace_file_with_retry
    snapshot = incoming.parent
    scratch_dir = snapshot.parent
    previous = snapshot / "previous"
    previous.mkdir()

    manifest_path = snapshot / ".manifest"
    manifest_path.write_text("\n".join(snapshot_files) + "\n", encoding="utf-8")
    fsync_file(manifest_path)

    for name in snapshot_files:
        try:
            _link_or_copy(out_dir / name, previous / name)
        except FileNotFoundError:
            continue

    # The pending directory is the recovery marker. Leave it in place if rollback also fails.
    pending = out_dir / _PENDING_SNAPSHOT
    do_replace(snapshot, pending)
    try:
        for name in snapshot_files:
            target = out_dir / name
            if name.endswith(".sqlite"):
                cleanup_sqlite_sidecars(target)
            do_replace(pending / "incoming" / name, target)
            if name.endswith(".sqlite"):
                cleanup_sqlite_sidecars(target)
        do_replace(pending, scratch_dir / "retired")
    except BaseException:
        if rollback_fn is not None:
            rollback_fn(out_dir, scratch_dir, snapshot_files)
        else:
            _rollback_snapshot(
                out_dir,
                scratch_dir,
                snapshot_files,
                explicit_files=True,
                replace_fn=do_replace,
            )
        raise
