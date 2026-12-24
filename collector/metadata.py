"""Compatibility facade for workspace URIs, title resolution, and `conversation_summaries.db`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from collector.ingest.summaries_db import (
    _read_single_summaries_db as _impl_read_single_db,
    _read_single_summaries_db_checked as _impl_read_single_checked,
    load_conversation_metadata as _impl_load_metadata,
    load_swarm_titles,
)
from collector.ingest.titles import (
    _is_low_quality_main_title,
    clean_prompt_text,
    extract_fallback_title,
    find_root_ancestor,
    is_true_subagent,
    resolve_main_title,
    resolve_subagent_workspace,
    slice_first_user_content,
)
from collector.ingest.uris import (
    _parse_iso_epoch_sec,
    disambiguate_workspace_labels,
    iter_source_roots,
    parse_datetime_utc,
    parse_workspace,
)
from collector.sqlite_utils import connect_sqlite_ro_with_retry


def _read_single_summaries_db_checked(
    summary_db: Path,
) -> tuple[bool, dict[str, dict[str, Any]], dict[str, str]]:
    return _impl_read_single_checked(summary_db, open_fn=connect_sqlite_ro_with_retry)


def _read_single_summaries_db(
    summary_db: Path,
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    return _impl_read_single_db(summary_db, open_fn=connect_sqlite_ro_with_retry)


def load_conversation_metadata(
    root_dir: Path,
    is_default_root: bool = True,
    *,
    swarm_titles: dict[str, str] | None = None,
    meta_status_out: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    return _impl_load_metadata(
        root_dir,
        is_default_root=is_default_root,
        swarm_titles=swarm_titles,
        meta_status_out=meta_status_out,
        read_db_fn=_read_single_summaries_db_checked,
    )


__all__ = [
    "_is_low_quality_main_title",
    "_parse_iso_epoch_sec",
    "_read_single_summaries_db",
    "_read_single_summaries_db_checked",
    "clean_prompt_text",
    "disambiguate_workspace_labels",
    "extract_fallback_title",
    "find_root_ancestor",
    "is_true_subagent",
    "iter_source_roots",
    "load_conversation_metadata",
    "load_swarm_titles",
    "parse_datetime_utc",
    "parse_workspace",
    "resolve_main_title",
    "resolve_subagent_workspace",
    "slice_first_user_content",
]
