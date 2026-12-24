"""Compatibility facade for snapshot publication and summary stats."""

from __future__ import annotations

import shutil
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from collector.cache import _replace_with_retry
from collector.core.records import ExtractedConversation
from collector.discovery import BrainArtifacts
from collector.sources import _extract_single_conversation
from collector.storage.assembler import extract_all_conversations as _impl_extract_all
from collector.storage.serializer import (
    align_subagent_workspaces_with_roots,
    compute_summary_stats,
    finalize_payload_dict,
    percentile_linear,
    print_summary,
)
from collector.storage.snapshot import (
    _PENDING_SNAPSHOT,
    _SCRATCH_PREFIX,
    _SNAPSHOT_FILES,
    _cleanup_stale_scratch_dirs as _impl_cleanup_stale,
    _is_transient_win_lock,
    _link_or_copy,
    _remove_tree_best_effort as _impl_remove_tree,
    _rollback_snapshot as _impl_rollback,
    managed_scratch_dir as _impl_managed_scratch,
    publish_snapshot as _impl_publish,
    recover_interrupted_snapshot as _impl_recover,
)


def _remove_tree_best_effort(path: Path, *, max_attempts: int = 5) -> None:
    _impl_remove_tree(path, max_attempts=max_attempts, rmtree_fn=shutil.rmtree, sleep_fn=time.sleep)


@contextmanager
def managed_scratch_dir(out_dir: Path) -> Iterator[Path]:
    with _impl_managed_scratch(out_dir, rmtree_fn=shutil.rmtree, sleep_fn=time.sleep) as scratch:
        yield scratch


def _cleanup_stale_scratch_dirs(out_dir: Path) -> None:
    _impl_cleanup_stale(out_dir, rmtree_fn=shutil.rmtree, sleep_fn=time.sleep)


def _rollback_snapshot(
    out_dir: Path,
    scratch_dir: Path,
    snapshot_files: tuple[str, ...] = _SNAPSHOT_FILES,
    *,
    explicit_files: bool = False,
) -> None:
    _impl_rollback(
        out_dir,
        scratch_dir,
        snapshot_files,
        explicit_files=explicit_files,
        replace_fn=_replace_with_retry,
    )


def recover_interrupted_snapshot(out_dir: Path) -> None:
    _impl_recover(
        out_dir,
        rollback_fn=_rollback_snapshot,
        rmtree_fn=shutil.rmtree,
        sleep_fn=time.sleep,
        replace_fn=_replace_with_retry,
    )


def publish_snapshot(
    out_dir: Path,
    incoming: Path,
    *,
    snapshot_files: tuple[str, ...] = _SNAPSHOT_FILES,
) -> None:
    def _do_rollback(od: Path, sd: Path, files: tuple[str, ...]) -> None:
        if _rollback_snapshot is _orig_rollback_snapshot:
            _impl_rollback(od, sd, files, explicit_files=True, replace_fn=_replace_with_retry)
        else:
            _rollback_snapshot(od, sd, files)

    _impl_publish(
        out_dir,
        incoming,
        snapshot_files=snapshot_files,
        replace_fn=_replace_with_retry,
        rollback_fn=_do_rollback,
    )


_orig_rollback_snapshot = _rollback_snapshot


def extract_all_conversations(
    root_dir: Path,
    *,
    db_candidates_map: dict[str, list[tuple[Path, int, int, int, int]]],
    brain_artifacts: BrainArtifacts,
    metadata: dict[str, dict[str, Any]],
    existing_cache: dict[str, dict[str, Any]],
    use_cache: bool,
    valid_upper: int,
) -> tuple[dict[str, ExtractedConversation], dict[str, dict[str, Any]], int, int]:
    return _impl_extract_all(
        root_dir,
        db_candidates_map=db_candidates_map,
        brain_artifacts=brain_artifacts,
        metadata=metadata,
        existing_cache=existing_cache,
        use_cache=use_cache,
        valid_upper=valid_upper,
        extract_conv_fn=_extract_single_conversation,
    )


__all__ = [
    "_PENDING_SNAPSHOT",
    "_SCRATCH_PREFIX",
    "_SNAPSHOT_FILES",
    "_cleanup_stale_scratch_dirs",
    "_is_transient_win_lock",
    "_link_or_copy",
    "_remove_tree_best_effort",
    "_replace_with_retry",
    "_rollback_snapshot",
    "align_subagent_workspaces_with_roots",
    "compute_summary_stats",
    "extract_all_conversations",
    "finalize_payload_dict",
    "managed_scratch_dir",
    "percentile_linear",
    "print_summary",
    "publish_snapshot",
    "recover_interrupted_snapshot",
]
