"""Incremental cache fingerprints, atomic cache persistence, and unchanged fast-path."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from collector.core.constants import CACHE_DB_FILENAME, CACHE_SCHEMA_VERSION, DB_FILENAME
from collector.core.records import log_stderr
from collector.core.sqlite_io import is_dashboard_sqlite_fresh, replace_file_with_retry
from collector.ingest.cache_codec import LoadedCacheDoc
from collector.ingest.discovery import (
    BrainArtifacts,
    _resolve_transcript_for_conv,
    _stat_file_pair,
)
from collector.ingest.uris import iter_source_roots


def _replace_with_retry(src: Path, dst: Path, max_attempts: int = 8) -> None:
    """Atomically replace dst with src, retrying short Windows file-lock conflicts."""
    replace_file_with_retry(src, dst, max_attempts=max_attempts)


def _build_conv_fingerprint(
    db_candidates: list[tuple[Path, int, int, int, int]],
    transcript_path: Path | None,
    *,
    transcript_stats: dict[str, tuple[int, int]] | None = None,
) -> list[Any]:
    """Build deterministic JSON-serializable source fingerprint for a conversation."""
    db_fp = [
        [str(db_path), db_mtime, db_size, (wal_mtime if wal_size > 0 else 0), wal_size]
        for (db_path, db_mtime, db_size, wal_mtime, wal_size) in db_candidates
    ]
    if transcript_path is None:
        return [db_fp, None]

    tr_str = str(transcript_path)
    cached_stat = (
        transcript_stats.get(os.path.normcase(tr_str)) if transcript_stats is not None else None
    )
    tr_mtime, tr_size = cached_stat if cached_stat is not None else _stat_file_pair(transcript_path)
    return [db_fp, [tr_str, tr_mtime, tr_size]]


def _build_metadata_fingerprint(
    root_dir: Path,
    is_default_root: bool,
    members_fp: list[list[Any]],
) -> list[Any]:
    """Build deterministic fingerprint covering all conversation_summaries.db & Swarm members.json."""
    summaries_fp: list[list[Any]] = []
    for src_root in iter_source_roots(root_dir, is_default_root):
        db_path = src_root / "conversation_summaries.db"
        db_mtime, db_size = _stat_file_pair(db_path)
        if db_size > 0 or db_mtime > 0:
            wal_mtime, wal_size = _stat_file_pair(Path(f"{db_path}-wal"))
            summaries_fp.append(
                [str(db_path), db_mtime, db_size, (wal_mtime if wal_size > 0 else 0), wal_size]
            )
    return [summaries_fp, members_fp]


def _build_outputs_fingerprint(out_dir: Path) -> list[int] | None:
    """Return output SQLite file `[mtime_ns, size]` fingerprint, or None if missing/empty."""
    dm, ds = _stat_file_pair(out_dir / DB_FILENAME)
    return [dm, ds] if ds > 0 else None


def load_collect_cache_doc(
    cache_path: Path,
    root_dir: Path,
    is_default_root: bool,
    *,
    sqlite_loader: Callable[[Path, Path, bool], LoadedCacheDoc] | None = None,
) -> LoadedCacheDoc:
    """Load full versioned incremental cache document from SQLite store or legacy JSON."""
    empty = LoadedCacheDoc({}, None, None, None, None, False)
    sqlite_target = cache_path if cache_path.suffix == ".sqlite" else (cache_path.parent / CACHE_DB_FILENAME)
    if sqlite_loader is not None and (cache_path.suffix == ".sqlite" or sqlite_target.is_file()):
        return sqlite_loader(sqlite_target, root_dir, is_default_root)
    if cache_path.suffix == ".sqlite" or not cache_path.is_file():
        return empty
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        log_stderr(f"[警告] 读取增量缓存失败，回退重扫 ({cache_path.name}: {exc})")
        return empty
    if not isinstance(raw, dict) or raw.get("schema_version") != CACHE_SCHEMA_VERSION:
        return empty
    try:
        expected_root = os.path.normcase(str(root_dir.resolve()))
    except OSError:
        expected_root = os.path.normcase(str(root_dir))
    if os.path.normcase(str(raw.get("root") or "")) != expected_root:
        return empty
    if bool(raw.get("is_default_root")) != bool(is_default_root):
        return empty

    entries = raw.get("entries")
    if not isinstance(entries, dict):
        return empty
    meta_fp = raw.get("meta_fp") if isinstance(raw.get("meta_fp"), list) else None
    outputs_fp = raw.get("outputs_fp") if isinstance(raw.get("outputs_fp"), list) else None
    last_stats = raw.get("last_stats") if isinstance(raw.get("last_stats"), dict) else None
    raw_swarm = raw.get("swarm_cache")
    swarm_cache = raw_swarm if isinstance(raw_swarm, dict) else {}
    return LoadedCacheDoc(entries, meta_fp, outputs_fp, last_stats, swarm_cache, True)


def load_collect_cache(
    cache_path: Path,
    root_dir: Path,
    is_default_root: bool,
    *,
    sqlite_loader: Callable[[Path, Path, bool], LoadedCacheDoc] | None = None,
) -> dict[str, dict[str, Any]]:
    """Load versioned incremental cache entries if valid for current root & schema."""
    return load_collect_cache_doc(
        cache_path, root_dir, is_default_root, sqlite_loader=sqlite_loader
    ).entries


def save_collect_cache(
    cache_path: Path,
    root_dir: Path,
    is_default_root: bool,
    entries: dict[str, dict[str, Any]],
    *,
    meta_fp: list[Any] | None = None,
    outputs_fp: list[int] | None = None,
    last_stats: dict[str, Any] | None = None,
    swarm_cache: dict[str, list[Any]] | None = None,
) -> None:
    """Atomically persist incremental cache file with fsync before replace."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        resolved_root = str(root_dir.resolve())
    except OSError:
        resolved_root = str(root_dir)
    doc: dict[str, Any] = {
        "schema_version": CACHE_SCHEMA_VERSION,
        "root": resolved_root,
        "is_default_root": bool(is_default_root),
        "meta_fp": meta_fp,
        "outputs_fp": outputs_fp,
        "last_stats": last_stats,
        "swarm_cache": swarm_cache or {},
        "entries": entries,
    }
    encoded = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    tmp_path = cache_path.parent / f"{cache_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(encoded)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        _replace_with_retry(tmp_path, cache_path)
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass


def _outputs_fp_matches(
    saved_fp: list[int] | None,
    current_fp: list[int] | None,
) -> bool:
    if saved_fp is None or current_fp is None:
        return False
    if saved_fp == current_fp:
        return True
    if len(saved_fp) == 6 and len(current_fp) == 2:
        return saved_fp[-2:] == current_fp
    return False


def try_unchanged_fast_path(
    *,
    loaded_doc: LoadedCacheDoc,
    root_dir: Path,
    out_dir: Path,
    db_candidates_map: dict[str, list[tuple[Path, int, int, int, int]]],
    brain_artifacts: BrainArtifacts,
    current_meta_fp: list[Any],
    conv_fp_map: dict[str, tuple[Path | None, list[Any]]] | None = None,
) -> dict[str, Any] | None:
    """Return cached stats dict (with unchanged=True) if ALL sources & outputs are identical."""
    entries = loaded_doc.entries
    if not (entries and loaded_doc.meta_fp is not None and loaded_doc.outputs_fp is not None):
        return None
    if not isinstance(loaded_doc.last_stats, dict) or current_meta_fp != loaded_doc.meta_fp:
        return None
    cur_out_fp = _build_outputs_fingerprint(out_dir)
    if not _outputs_fp_matches(loaded_doc.outputs_fp, cur_out_fp):
        return None
    exp_ver = str(loaded_doc.last_stats.get("data_version") or "") or None
    if not is_dashboard_sqlite_fresh(out_dir / DB_FILENAME, expected_data_version=exp_ver):
        return None
    all_conv_ids = set(conv_fp_map) if conv_fp_map is not None else (set(db_candidates_map) | set(brain_artifacts.transcript_map))
    if all_conv_ids != set(entries):
        return None
    for cid in all_conv_ids:
        cached = entries.get(cid)
        if not isinstance(cached, dict):
            return None
        fp = conv_fp_map[cid][1] if conv_fp_map is not None else _build_conv_fingerprint(
            db_candidates_map.get(cid, []),
            _resolve_transcript_for_conv(cid, db_candidates_map.get(cid, []), brain_artifacts.transcript_map, root_dir, brain_artifacts=brain_artifacts),
            transcript_stats=brain_artifacts.transcript_stats,
        )
        if cached.get("fp") != fp:
            return None
    stats = dict(loaded_doc.last_stats)
    stats.update({"cache_hits": len(all_conv_ids), "cache_misses": 0, "unchanged": True})
    return stats
