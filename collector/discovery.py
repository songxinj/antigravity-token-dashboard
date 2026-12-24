"""Compatibility facade for conversation DB, transcript, and Swarm title discovery."""

from __future__ import annotations

import os
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from collector.ingest.discovery import (
    BrainArtifacts,
    _db_candidate_sort_key,
    _resolve_transcript_for_conv,
    _stat_file_pair as _impl_stat_file_pair,
    build_all_conv_fingerprints,
    discover_brain_artifacts as _impl_discover_brain,
    discover_brain_transcripts,
    discover_conversation_db_candidates as _impl_discover_dbs,
    discover_conversation_dbs,
    probe_missing_swarm_titles as _impl_probe_swarm,
)


def _stat_file_pair(path: Path) -> tuple[int, int]:
    return _impl_stat_file_pair(path)


def discover_conversation_db_candidates(
    root_dir: Path,
    is_default_root: bool = True,
    *,
    prev_wal_active_ids: set[str] | None = None,
) -> dict[str, list[tuple[Path, int, int, int, int]]]:
    return _impl_discover_dbs(
        root_dir,
        is_default_root=is_default_root,
        scandir_fn=os.scandir,
        stat_fn=os.stat,
        sleep_fn=time.sleep,
        prev_wal_active_ids=prev_wal_active_ids,
    )


def discover_brain_artifacts(
    root_dir: Path,
    is_default_root: bool = True,
    *,
    prev_swarm_cache: dict[str, list[Any]] | None = None,
    swarm_cache_out: dict[str, list[Any]] | None = None,
    prev_known_ids: set[str] | None = None,
    active_ids: set[str] | None = None,
) -> BrainArtifacts:
    return _impl_discover_brain(
        root_dir,
        is_default_root=is_default_root,
        prev_swarm_cache=prev_swarm_cache,
        swarm_cache_out=swarm_cache_out,
        scandir_fn=os.scandir,
        stat_fn=os.stat,
        sleep_fn=time.sleep,
        prev_known_ids=prev_known_ids,
        active_ids=active_ids,
    )


def probe_missing_swarm_titles(
    brain_artifacts: BrainArtifacts,
    extra_ids: Iterable[str],
    *,
    root_dir: Path | None = None,
    is_default_root: bool = True,
    prev_swarm_cache: dict[str, list[Any]] | None = None,
    swarm_cache_out: dict[str, list[Any]] | None = None,
) -> BrainArtifacts:
    return _impl_probe_swarm(
        brain_artifacts,
        extra_ids,
        root_dir=root_dir,
        is_default_root=is_default_root,
        prev_swarm_cache=prev_swarm_cache,
        swarm_cache_out=swarm_cache_out,
        stat_fn=os.stat,
        sleep_fn=time.sleep,
    )


__all__ = [
    "BrainArtifacts",
    "_db_candidate_sort_key",
    "_resolve_transcript_for_conv",
    "_stat_file_pair",
    "build_all_conv_fingerprints",
    "discover_brain_artifacts",
    "discover_brain_transcripts",
    "discover_conversation_db_candidates",
    "discover_conversation_dbs",
    "probe_missing_swarm_titles",
]
