"""Fast single-pass os.scandir() discovery for conversation DBs, transcripts, and Swarm titles."""

from __future__ import annotations

import functools
import json
import os
import stat
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, NamedTuple

from collector.metadata import iter_source_roots
from collector.models import log_stderr

_MEMBERS_CACHE_LOCK = threading.Lock()
# Maps normcase(path) -> (mtime_ns, size, cleaned_title)
_MEMBERS_TITLE_CACHE: dict[str, tuple[int, int, str]] = {}
_MAX_MEMBERS_CACHE_ENTRIES = 4096


class BrainArtifacts(NamedTuple):
    transcript_by_root_and_id: dict[tuple[str, str], Path]
    transcript_map: dict[str, Path]
    transcript_stats: dict[str, tuple[int, int]]
    swarm_titles: dict[str, str]
    members_fp: list[list[Any]]
    swarm_read_failed: bool = False


def _stat_file_pair(path: Path) -> tuple[int, int]:
    """Return (mtime_ns, size) for a file using live os.stat(), or (0, 0) if missing/unreadable."""
    try:
        st = os.stat(path)
        return int(st.st_mtime_ns), int(st.st_size)
    except OSError:
        return 0, 0


def _stat_entry_safe(path: str, *, allow_transient_skip: bool = False) -> os.stat_result | None:
    """Live os.stat() with short retry for Windows DELETE_PENDING/lock races on active SQLite files."""
    delay = 0.02
    for attempt in range(3):
        try:
            return os.stat(path)
        except (FileNotFoundError, NotADirectoryError):
            return None
        except OSError as exc:
            is_transient = isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 32, 33)
            if not is_transient:
                raise
            if attempt < 2:
                time.sleep(delay)
                delay *= 2
                continue
            if allow_transient_skip:
                return None
            raise
    return None


@functools.lru_cache(maxsize=256)
def _norm_root_key(path: Path) -> str:
    """Cached canonical root directory key avoiding repeated Path.resolve() syscalls."""
    try:
        return os.path.normcase(str(path.resolve()))
    except OSError:
        return os.path.normcase(str(path))


def _db_candidate_sort_key(item: tuple[int, Path, int, int, int, int]) -> tuple[int, int, int, str]:
    """Order cross-dir DB candidates: fresher eff_mtime -> larger eff_size -> dir priority."""
    dir_rank, path, db_mtime, db_size, wal_mtime, wal_size = item
    eff_mtime = max(db_mtime, wal_mtime if wal_size > 0 else 0)
    eff_size = db_size + wal_size
    return (-eff_mtime, -eff_size, dir_rank, str(path))


def _read_swarm_title_cached(
    mem_str: str,
    mtime_ns: int,
    size: int,
    prev_swarm_cache: dict[str, list[Any]] | None = None,
) -> tuple[bool, str]:
    """Read Swarm title from members.json only when (mtime_ns, size) changed.

    Returns `(ok, cleaned_title)`. Never caches transient read/parse failures so a
    temporary file lock or mid-write partial JSON cannot permanently lose a Swarm title.
    """
    norm_key = os.path.normcase(mem_str)

    if prev_swarm_cache is not None:
        prev = prev_swarm_cache.get(norm_key)
        if (
            isinstance(prev, (list, tuple))
            and len(prev) >= 3
            and prev[0] == mtime_ns
            and prev[1] == size
            and isinstance(prev[2], str)
        ):
            with _MEMBERS_CACHE_LOCK:
                if len(_MEMBERS_TITLE_CACHE) >= _MAX_MEMBERS_CACHE_ENTRIES:
                    _MEMBERS_TITLE_CACHE.clear()
                _MEMBERS_TITLE_CACHE[norm_key] = (mtime_ns, size, prev[2])
            return True, prev[2]

    with _MEMBERS_CACHE_LOCK:
        cached = _MEMBERS_TITLE_CACHE.get(norm_key)
        if cached is not None and cached[0] == mtime_ns and cached[1] == size:
            return True, cached[2]

    cleaned = ""
    try:
        raw_text = Path(mem_str).read_text(encoding="utf-8", errors="replace")
        parsed = json.loads(raw_text)
        if isinstance(parsed, dict):
            t = parsed.get("title")
            if isinstance(t, str):
                cleaned = " ".join(t.split())
    except Exception as exc:
        log_stderr(f"[警告] 读取 Swarm members.json 失败 ({mem_str}: {exc})，跳过缓存")
        return False, ""

    with _MEMBERS_CACHE_LOCK:
        if len(_MEMBERS_TITLE_CACHE) >= _MAX_MEMBERS_CACHE_ENTRIES:
            _MEMBERS_TITLE_CACHE.clear()
        _MEMBERS_TITLE_CACHE[norm_key] = (mtime_ns, size, cleaned)
    return True, cleaned


def discover_conversation_db_candidates(
    root_dir: Path,
    is_default_root: bool,
) -> dict[str, list[tuple[Path, int, int, int, int]]]:
    """Discover all candidate .db files per conv_id via single-pass os.scandir().

    Uses live `os.stat()` for BOTH `.db` and `.db-wal` files so Windows NTFS
    `FindNextFileW` cached directory metadata never hides WAL checkpoints/truncates.
    """
    grouped: dict[str, list[tuple[int, Path, int, int, int, int]]] = defaultdict(list)
    for dir_rank, src_root in enumerate(iter_source_roots(root_dir, is_default_root)):
        cdir = src_root / "conversations"
        try:
            entries = os.scandir(cdir)
        except FileNotFoundError:
            continue
        except OSError as exc:
            # Primary root scan failures must abort to protect the existing snapshot; skip optional siblings only.
            if dir_rank == 0:
                raise
            log_stderr(f"[警告] 扫描兄弟会话目录失败 ({cdir}: {exc})，已跳过")
            continue

        db_files: dict[str, tuple[Path, int, int]] = {}
        wal_files: dict[str, tuple[int, int]] = {}
        with entries:
            for entry in entries:
                name = entry.name
                is_db = name.endswith(".db") and name != "conversation_summaries.db"
                is_wal = name.endswith(".db-wal")
                if not (is_db or is_wal):
                    continue
                conv_id = name[:-3] if is_db else name[:-7]
                if not conv_id:
                    continue
                # Live stat avoids stale NTFS metadata on open SQLite handles; tolerate transient -wal delete locks.
                st = _stat_entry_safe(entry.path, allow_transient_skip=is_wal)
                if st is None or not stat.S_ISREG(st.st_mode):
                    continue
                if is_db:
                    db_files[conv_id] = (Path(entry.path), st.st_mtime_ns, st.st_size)
                else:
                    wal_files[conv_id] = (st.st_mtime_ns, st.st_size)

        for conv_id in sorted(db_files.keys()):
            db_path, db_mtime, db_size = db_files[conv_id]
            wal_mtime, wal_size = wal_files.get(conv_id, (0, 0))
            grouped[conv_id].append((dir_rank, db_path, db_mtime, db_size, wal_mtime, wal_size))

    result: dict[str, list[tuple[Path, int, int, int, int]]] = {}
    for conv_id, items in grouped.items():
        items.sort(key=_db_candidate_sort_key)
        result[conv_id] = [
            (p, dm, ds, wm, ws) for (_rank, p, dm, ds, wm, ws) in items
        ]
    return result


def discover_conversation_dbs(root_dir: Path, is_default_root: bool) -> list[tuple[str, Path]]:
    """Discover primary native conversation .db file per conv_id (compatibility helper)."""
    candidates = discover_conversation_db_candidates(root_dir, is_default_root)
    return [(cid, candidates[cid][0][0]) for cid in sorted(candidates.keys())]


def discover_brain_artifacts(
    root_dir: Path,
    is_default_root: bool,
    *,
    prev_swarm_cache: dict[str, list[Any]] | None = None,
    swarm_cache_out: dict[str, list[Any]] | None = None,
) -> BrainArtifacts:
    """Single-pass os.scandir() across brain/ dirs for transcripts, stats, and Swarm titles.

    Picks the newest `transcript.jsonl` across roots (by `(mtime_ns, size)`) and uses
    stat-cached `(mtime_ns, size)` fingerprints for `members.json` to avoid re-reading
    or SHA-256ing unchanged files on every sync.
    """
    transcript_by_root_and_id: dict[tuple[str, str], Path] = {}
    transcript_map: dict[str, Path] = {}
    transcript_best_rank: dict[str, tuple[int, int]] = {}
    transcript_stats: dict[str, tuple[int, int]] = {}
    swarm_titles: dict[str, str] = {}
    swarm_title_rank: dict[str, tuple[int, int]] = {}
    members_fp: list[list[Any]] = []
    swarm_read_failed = False

    for dir_rank, src_root in enumerate(iter_source_roots(root_dir, is_default_root)):
        bdir = src_root / "brain"
        root_key = _norm_root_key(src_root)
        try:
            entries = os.scandir(bdir)
        except FileNotFoundError:
            continue
        except OSError as exc:
            if dir_rank == 0:
                raise
            log_stderr(f"[警告] 扫描兄弟 brain 目录失败 ({bdir}: {exc})，已跳过")
            continue
        conv_dirs = []
        with entries:
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        conv_dirs.append(entry)
                except (FileNotFoundError, NotADirectoryError):
                    continue
        conv_dirs.sort(key=lambda e: e.name)

        for entry in conv_dirs:
            conv_id = entry.name
            base = entry.path

            tr_str = os.path.join(base, ".system_generated", "logs", "transcript.jsonl")
            st = _stat_entry_safe(tr_str)
            if st is not None and stat.S_ISREG(st.st_mode):
                tr_path = Path(tr_str)
                tr_mtime_ns = int(st.st_mtime_ns)
                tr_size = int(st.st_size)
                transcript_by_root_and_id[(root_key, conv_id)] = tr_path
                transcript_stats[os.path.normcase(tr_str)] = (tr_mtime_ns, tr_size)
                cand_rank = (tr_mtime_ns, tr_size)
                prev_rank = transcript_best_rank.get(conv_id)
                if prev_rank is None or cand_rank > prev_rank:
                    transcript_best_rank[conv_id] = cand_rank
                    transcript_map[conv_id] = tr_path

            mem_str = os.path.join(base, ".system_generated", "swarm", "members.json")
            mst = _stat_entry_safe(mem_str)
            if mst is not None and stat.S_ISREG(mst.st_mode):
                mem_mtime_ns = int(mst.st_mtime_ns)
                mem_size = int(mst.st_size)
                members_fp.append([conv_id, mem_str, mem_mtime_ns, mem_size])
                read_ok, cleaned = _read_swarm_title_cached(
                    mem_str, mem_mtime_ns, mem_size, prev_swarm_cache=prev_swarm_cache
                )
                if not read_ok:
                    swarm_read_failed = True
                elif swarm_cache_out is not None:
                    swarm_cache_out[os.path.normcase(mem_str)] = [mem_mtime_ns, mem_size, cleaned]
                if cleaned:
                    mem_rank = (mem_mtime_ns, mem_size)
                    prev_mrank = swarm_title_rank.get(conv_id)
                    if prev_mrank is None or mem_rank > prev_mrank:
                        swarm_title_rank[conv_id] = mem_rank
                        swarm_titles[conv_id] = cleaned

    members_fp.sort(key=lambda item: (item[0], item[1]))
    return BrainArtifacts(
        transcript_by_root_and_id=transcript_by_root_and_id,
        transcript_map=transcript_map,
        transcript_stats=transcript_stats,
        swarm_titles=swarm_titles,
        members_fp=members_fp,
        swarm_read_failed=swarm_read_failed,
    )


def discover_brain_transcripts(root_dir: Path, is_default_root: bool) -> list[tuple[str, Path]]:
    """Discover transcript.jsonl files across root and sibling brain directories."""
    artifacts = discover_brain_artifacts(root_dir, is_default_root)
    return list(artifacts.transcript_map.items())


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
            cand = by_root.get((_norm_root_key(db_path.parent.parent), conv_id))
            if cand is not None:
                return cand
        return brain_artifacts.transcript_map.get(conv_id)

    for db_path, *_ in db_candidates:
        colocated = (
            db_path.parent.parent
            / "brain"
            / conv_id
            / ".system_generated"
            / "logs"
            / "transcript.jsonl"
        )
        if colocated.is_file():
            return colocated
    mapped = transcript_map.get(conv_id)
    if mapped is not None and mapped.is_file():
        return mapped
    root_tr = root_dir / "brain" / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
    if root_tr.is_file():
        return root_tr
    return mapped
