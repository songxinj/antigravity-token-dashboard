"""Fast hybrid os.scandir() discovery for conversation DBs, WAL sidecars, and conv fingerprints."""

from __future__ import annotations

import os
import stat
import time
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from collector.core.records import log_stderr
from collector.ingest.brain_discovery import (  # noqa: F401
    _MEMBERS_CACHE_LOCK, _MEMBERS_TITLE_CACHE, _PARALLEL_STAT_THRESHOLD, _PARALLEL_STAT_WORKERS,
    BrainArtifacts, _norm_root_key, _norm_root_key_str, _read_swarm_title_cached,
    _should_skip_not_a_dir, _stat_entry_safe, discover_brain_artifacts,
    discover_brain_transcripts, probe_missing_swarm_titles,
)
from collector.ingest.uris import iter_source_roots

_ACTIVE_DB_RECENT_WINDOW_NS = 600 * 1_000_000_000  # 10 min window for live os.stat() refresh


def _stat_file_pair(path: Path) -> tuple[int, int]:
    """Return (mtime_ns, size) for a file using live os.stat(), or (0, 0) if missing/unreadable."""
    try:
        st = os.stat(path)
        return int(st.st_mtime_ns), int(st.st_size)
    except OSError:
        return 0, 0


def _db_candidate_sort_key(item: tuple[int, Path, int, int, int, int]) -> tuple[int, int, int, str]:
    """Order cross-dir DB candidates: fresher eff_mtime -> larger eff_size -> dir priority."""
    dir_rank, path, db_mtime, db_size, wal_mtime, wal_size = item
    eff_mtime = max(db_mtime, wal_mtime if wal_size > 0 else 0)
    eff_size = db_size + wal_size
    return (-eff_mtime, -eff_size, dir_rank, str(path))


def _stat_entry_from_direntry(entry: Any) -> os.stat_result | None:
    try:
        return entry.stat(follow_symlinks=True)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError:
        return None


def _live_stat_batch_detailed(
    items: list[tuple[str, str]],
    *,
    allow_transient_skip: bool,
    stat_fn: Callable[..., os.stat_result],
    sleep_fn: Callable[[float], None],
) -> tuple[dict[str, tuple[int, int]], set[str]]:
    """Live-stat items returning `(stats_by_cid, missing_cids)`; transient locks degrade per file."""
    def _run_chunk(sub: list[tuple[str, str]]) -> list[tuple[str, int, int, bool]]:
        res: list[tuple[str, int, int, bool]] = []
        for cid, path_str in sub:
            try:
                st = _stat_entry_safe(
                    path_str, allow_transient_skip=allow_transient_skip, stat_fn=stat_fn, sleep_fn=sleep_fn
                )
            except OSError as exc:
                log_stderr(f"[警告] 读取会话文件状态失败 ({path_str}: {exc})，保留旧状态/跳过")
                continue
            if st is None:
                res.append((cid, 0, 0, True))
            elif stat.S_ISREG(st.st_mode):
                res.append((cid, int(st.st_mtime_ns), int(st.st_size), False))
            else:
                res.append((cid, 0, 0, True))
        return res

    if len(items) >= _PARALLEL_STAT_THRESHOLD and stat_fn is os.stat:
        step = (len(items) + _PARALLEL_STAT_WORKERS - 1) // _PARALLEL_STAT_WORKERS
        chunks = [items[i : i + step] for i in range(0, len(items), step)]
        with ThreadPoolExecutor(max_workers=len(chunks)) as pool:
            rows = [row for part in pool.map(_run_chunk, chunks) for row in part]
    else:
        rows = _run_chunk(items)
    stats = {cid: (mt, sz) for cid, mt, sz, is_missing in rows if not is_missing}
    missing = {cid for cid, _mt, _sz, is_missing in rows if is_missing}
    return stats, missing


def _live_stat_batch(
    items: list[tuple[str, str]],
    *,
    allow_transient_skip: bool,
    stat_fn: Callable[..., os.stat_result],
    sleep_fn: Callable[[float], None],
) -> dict[str, tuple[int, int]]:
    stats, _missing = _live_stat_batch_detailed(
        items, allow_transient_skip=allow_transient_skip, stat_fn=stat_fn, sleep_fn=sleep_fn
    )
    return stats


def _stat_db_entry(
    entry: Any,
    *,
    use_direntry: bool,
    stat_fn: Callable[..., os.stat_result],
    sleep_fn: Callable[[float], None],
) -> tuple[Path, int, int] | None:
    # Windows FindNextFileW DirEntry.stat() is exact for closed archived DBs (12-22x faster).
    st = _stat_entry_from_direntry(entry) if (use_direntry and hasattr(entry, "stat")) else None
    if st is None:
        try:
            st = _stat_entry_safe(entry.path, allow_transient_skip=False, stat_fn=stat_fn, sleep_fn=sleep_fn)
        except OSError as exc:
            log_stderr(f"[警告] 读取会话库状态失败 ({entry.path}: {exc})，已跳过")
            return None
    if st is None or not stat.S_ISREG(st.st_mode):
        return None
    return Path(entry.path), int(st.st_mtime_ns), int(st.st_size)


def _record_conv_dir_entry(
    entry: Any,
    *,
    use_direntry: bool,
    stat_fn: Callable[..., os.stat_result],
    sleep_fn: Callable[[float], None],
    db_files: dict[str, tuple[Path, int, int]],
    wal_targets: list[tuple[str, str]],
    shm_ids: set[str],
) -> None:
    name = entry.name
    if name.endswith(".db-wal") and len(name) > 7:
        wal_targets.append((name[:-7], entry.path))
        return
    if name.endswith(".db-shm") and len(name) > 7:
        shm_ids.add(name[:-7])
        return
    if name.endswith(".db") and name != "conversation_summaries.db" and len(name) > 3:
        info = _stat_db_entry(entry, use_direntry=use_direntry, stat_fn=stat_fn, sleep_fn=sleep_fn)
        if info is not None:
            db_files[name[:-3]] = info


def _scan_conversations_entries(
    entries: Any,
    *,
    stat_fn: Callable[..., os.stat_result],
    sleep_fn: Callable[[float], None],
    prev_wal_active_ids: set[str] | None = None,
) -> tuple[dict[str, tuple[Path, int, int]], dict[str, tuple[int, int]]]:
    use_direntry = stat_fn is os.stat
    db_files: dict[str, tuple[Path, int, int]] = {}
    wal_targets: list[tuple[str, str]] = []
    shm_ids: set[str] = set()

    with entries:
        for entry in entries:
            _record_conv_dir_entry(
                entry, use_direntry=use_direntry, stat_fn=stat_fn, sleep_fn=sleep_fn,
                db_files=db_files, wal_targets=wal_targets, shm_ids=shm_ids,
            )

    # Open SQLite WAL files under synchronous=NORMAL can lag in NTFS directory entries; always live stat.
    wal_files = _live_stat_batch(wal_targets, allow_transient_skip=True, stat_fn=stat_fn, sleep_fn=sleep_fn)
    if use_direntry:
        _refresh_active_db_stats(db_files, wal_files, shm_ids, prev_wal_active_ids, stat_fn, sleep_fn)
    return db_files, wal_files


def _refresh_active_db_stats(
    db_files: dict[str, tuple[Path, int, int]],
    wal_files: dict[str, tuple[int, int]],
    shm_ids: set[str],
    prev_wal_active_ids: set[str] | None,
    stat_fn: Callable[..., os.stat_result],
    sleep_fn: Callable[[float], None],
) -> None:
    """Live-stat only DBs that may have open writers or recent WAL checkpoints."""
    cutoff_ns = time.time_ns() - _ACTIVE_DB_RECENT_WINDOW_NS
    refresh_targets: list[tuple[str, str]] = []
    for cid, (db_path, db_mtime, _db_size) in db_files.items():
        wal_mt, wal_sz = wal_files.get(cid, (0, 0))
        is_hot = (
            wal_sz > 0
            or wal_mt >= cutoff_ns
            or db_mtime >= cutoff_ns
            or (prev_wal_active_ids is not None and cid in prev_wal_active_ids)
            or (cid in shm_ids and cid not in wal_files)
        )
        if is_hot:
            refresh_targets.append((cid, str(db_path)))
    if not refresh_targets:
        return
    refreshed, missing = _live_stat_batch_detailed(
        refresh_targets, allow_transient_skip=False, stat_fn=stat_fn, sleep_fn=sleep_fn
    )
    for cid in missing:
        db_files.pop(cid, None)
    for cid, (mt, sz) in refreshed.items():
        db_files[cid] = (db_files[cid][0], mt, sz)


def discover_conversation_db_candidates(
    root_dir: Path,
    is_default_root: bool = True,
    *,
    scandir_fn: Callable[..., Any] = os.scandir,
    stat_fn: Callable[..., os.stat_result] = os.stat,
    sleep_fn: Callable[[float], None] = time.sleep,
    prev_wal_active_ids: set[str] | None = None,
) -> dict[str, list[tuple[Path, int, int, int, int]]]:
    """Discover all candidate .db files per conv_id via hybrid os.scandir() + live WAL stat()."""
    grouped: dict[str, list[tuple[int, Path, int, int, int, int]]] = defaultdict(list)
    for dir_rank, src_root in enumerate(iter_source_roots(root_dir, is_default_root)):
        cdir = src_root / "conversations"
        try:
            entries = scandir_fn(cdir)
        except FileNotFoundError:
            continue
        except NotADirectoryError:
            if _should_skip_not_a_dir(dir_rank, is_default_root, root_dir):
                continue
            raise
        except OSError as exc:
            if dir_rank == 0:
                raise
            log_stderr(f"[警告] 扫描兄弟会话目录失败 ({cdir}: {exc})，已跳过")
            continue

        db_files, wal_files = _scan_conversations_entries(
            entries, stat_fn=stat_fn, sleep_fn=sleep_fn, prev_wal_active_ids=prev_wal_active_ids
        )
        for conv_id in sorted(db_files.keys()):
            db_path, db_mtime, db_size = db_files[conv_id]
            wal_mtime, wal_size = wal_files.get(conv_id, (0, 0))
            grouped[conv_id].append((dir_rank, db_path, db_mtime, db_size, wal_mtime, wal_size))

    result: dict[str, list[tuple[Path, int, int, int, int]]] = {}
    for conv_id, items in grouped.items():
        items.sort(key=_db_candidate_sort_key)
        result[conv_id] = [(p, dm, ds, wm, ws) for (_rank, p, dm, ds, wm, ws) in items]
    return result


def discover_conversation_dbs(
    root_dir: Path,
    is_default_root: bool = True,
    *,
    scandir_fn: Callable[..., Any] = os.scandir,
    stat_fn: Callable[..., os.stat_result] = os.stat,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[tuple[str, Path]]:
    """Discover primary native conversation .db file per conv_id."""
    candidates = discover_conversation_db_candidates(
        root_dir, is_default_root, scandir_fn=scandir_fn, stat_fn=stat_fn, sleep_fn=sleep_fn
    )
    return [(cid, candidates[cid][0][0]) for cid in sorted(candidates.keys())]


def _root_key_for_db_path(db_path: Path) -> str:
    return _norm_root_key_str(os.path.dirname(os.path.dirname(str(db_path))))


def _resolve_transcript_for_conv(
    conv_id: str,
    db_candidates: list[tuple[Path, int, int, int, int]],
    transcript_map: dict[str, Path],
    root_dir: Path,
    *,
    brain_artifacts: BrainArtifacts | None = None,
) -> Path | None:
    """Prefer co-located transcript next to winning DB, else newest discovered transcript."""
    if brain_artifacts is not None:
        by_root = brain_artifacts.transcript_by_root_and_id
        for db_path, *_ in db_candidates:
            cand = by_root.get((_root_key_for_db_path(db_path), conv_id))
            if cand is not None:
                return cand
        return brain_artifacts.transcript_map.get(conv_id)

    for db_path, *_ in db_candidates:
        colocated = db_path.parent.parent / "brain" / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
        if colocated.is_file():
            return colocated
    mapped = transcript_map.get(conv_id)
    if mapped is not None and mapped.is_file():
        return mapped
    root_tr = root_dir / "brain" / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
    return root_tr if root_tr.is_file() else mapped


def build_all_conv_fingerprints(
    root_dir: Path,
    db_candidates_map: dict[str, list[tuple[Path, int, int, int, int]]],
    brain_artifacts: BrainArtifacts,
) -> dict[str, tuple[Path | None, list[Any]]]:
    """Compute (transcript_path, fingerprint) once per conv_id for reuse across fast-path and extract."""
    by_root = brain_artifacts.transcript_by_root_and_id
    tr_map = brain_artifacts.transcript_map
    tr_stats = brain_artifacts.transcript_stats
    all_ids = set(db_candidates_map.keys()) | set(tr_map.keys())
    out: dict[str, tuple[Path | None, list[Any]]] = {}

    for conv_id in all_ids:
        db_cands = db_candidates_map.get(conv_id, [])
        tr_path: Path | None = None
        for db_path, *_ in db_cands:
            cand = by_root.get((_root_key_for_db_path(db_path), conv_id))
            if cand is not None:
                tr_path = cand
                break
        if tr_path is None:
            tr_path = tr_map.get(conv_id)

        db_fp = [
            [str(p), dm, ds, (wm if ws > 0 else 0), ws]
            for (p, dm, ds, wm, ws) in db_cands
        ]
        if tr_path is None:
            out[conv_id] = (None, [db_fp, None])
            continue
        tr_str = str(tr_path)
        cached_st = tr_stats.get(os.path.normcase(tr_str))
        tr_mt, tr_sz = cached_st if cached_st is not None else _stat_file_pair(tr_path)
        out[conv_id] = (tr_path, [db_fp, [tr_str, tr_mt, tr_sz]])
    return out
