"""Chunked-parallel `brain/` discovery for transcripts and cached Swarm titles."""

from __future__ import annotations

import functools
import json
import os
import stat
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, NamedTuple

from collector.core.records import log_stderr
from collector.ingest.uris import iter_source_roots

_MEMBERS_CACHE_LOCK = threading.Lock()
_MEMBERS_TITLE_CACHE: dict[str, tuple[int, int, str]] = {}
_MAX_MEMBERS_CACHE_ENTRIES = 4096
_PARALLEL_STAT_THRESHOLD, _PARALLEL_STAT_WORKERS = 64, 4
_SWARM_RECENT_WINDOW_NS = 3600 * 1_000_000_000


class BrainArtifacts(NamedTuple):
    transcript_by_root_and_id: dict[tuple[str, str], Path]
    transcript_map: dict[str, Path]
    transcript_stats: dict[str, tuple[int, int]]
    swarm_titles: dict[str, str]
    members_fp: list[list[Any]]
    swarm_read_failed: bool = False


def _stat_entry_safe(
    path: str, *, allow_transient_skip: bool = False,
    stat_fn: Callable[..., os.stat_result] = os.stat, sleep_fn: Callable[[float], None] = time.sleep,
) -> os.stat_result | None:
    """Live os.stat() with short retry for Windows DELETE_PENDING/lock races on active files."""
    delay = 0.02
    for attempt in range(3):
        try:
            return stat_fn(path)
        except (FileNotFoundError, NotADirectoryError):
            return None
        except OSError as exc:
            if not (isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 32, 33)):
                raise
            if attempt < 2:
                sleep_fn(delay)
                delay *= 2
                continue
            if allow_transient_skip:
                return None
            raise
    return None


@functools.lru_cache(maxsize=256)
def _norm_root_key_str(path_str: str) -> str:
    try:
        return os.path.normcase(os.path.realpath(path_str))
    except OSError:
        return os.path.normcase(path_str)


@functools.lru_cache(maxsize=256)
def _norm_root_key(path: Path) -> str:
    return _norm_root_key_str(str(path))


def _should_skip_not_a_dir(dir_rank: int, is_default_root: bool, root_dir: Path) -> bool:
    """Skip ENOTDIR on sibling roots or when default root itself is a file; raise if root is a dir."""
    return True if dir_rank > 0 else (bool(is_default_root) and not root_dir.is_dir())


def _store_members_cache(norm_key: str, mtime_ns: int, size: int, title: str) -> None:
    with _MEMBERS_CACHE_LOCK:
        if len(_MEMBERS_TITLE_CACHE) >= _MAX_MEMBERS_CACHE_ENTRIES:
            _MEMBERS_TITLE_CACHE.clear()
        _MEMBERS_TITLE_CACHE[norm_key] = (mtime_ns, size, title)


def _read_swarm_title_cached(
    mem_str: str, mtime_ns: int, size: int, prev_swarm_cache: dict[str, list[Any]] | None = None
) -> tuple[bool, str]:
    """Read Swarm title from members.json only when (mtime_ns, size) changed."""
    norm_key = os.path.normcase(mem_str)
    if prev_swarm_cache is not None:
        prev = prev_swarm_cache.get(norm_key)
        if isinstance(prev, (list, tuple)) and len(prev) >= 3 and prev[0] == mtime_ns and prev[1] == size and isinstance(prev[2], str):
            _store_members_cache(norm_key, mtime_ns, size, prev[2])
            return True, prev[2]

    with _MEMBERS_CACHE_LOCK:
        cached = _MEMBERS_TITLE_CACHE.get(norm_key)
        if cached is not None and cached[0] == mtime_ns and cached[1] == size:
            return True, cached[2]

    cleaned = ""
    try:
        parsed = json.loads(Path(mem_str).read_text(encoding="utf-8", errors="replace"))
        if isinstance(parsed, dict) and isinstance(parsed.get("title"), str):
            cleaned = " ".join(parsed["title"].split())
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        log_stderr(f"[警告] 读取 Swarm members.json 失败 ({mem_str}: {exc})，跳过缓存")
        return False, ""
    _store_members_cache(norm_key, mtime_ns, size, cleaned)
    return True, cleaned


def _is_entry_dir_safe(entry: Any) -> bool:
    try:
        return bool(entry.is_dir(follow_symlinks=False))
    except OSError:
        return False


def _collect_brain_targets(root_dir: Path, is_default_root: bool, scandir_fn: Callable[..., Any]) -> list[tuple[str, str, str]]:
    targets: list[tuple[str, str, str]] = []
    for dir_rank, src_root in enumerate(iter_source_roots(root_dir, is_default_root)):
        bdir = src_root / "brain"
        root_key = _norm_root_key(src_root)
        try:
            entries = scandir_fn(bdir)
        except FileNotFoundError:
            continue
        except NotADirectoryError:
            if _should_skip_not_a_dir(dir_rank, is_default_root, root_dir):
                continue
            raise
        except OSError as exc:
            if dir_rank == 0:
                raise
            log_stderr(f"[警告] 扫描兄弟 brain 目录失败 ({bdir}: {exc})，已跳过")
            continue
        with entries:
            conv_dirs = sorted((e for e in entries if _is_entry_dir_safe(e)), key=lambda e: e.name)
        targets.extend((root_key, e.name, e.path) for e in conv_dirs)
    return targets


def _stat_reg_or_log(
    path_str: str,
    warn_prefix: str,
    *,
    stat_fn: Callable[..., os.stat_result],
    sleep_fn: Callable[[float], None],
) -> tuple[tuple[int, int] | None, bool]:
    try:
        st = _stat_entry_safe(path_str, stat_fn=stat_fn, sleep_fn=sleep_fn)
    except OSError as exc:
        log_stderr(f"{warn_prefix} ({path_str}: {exc})")
        return None, True
    if st is not None and stat.S_ISREG(st.st_mode):
        return (int(st.st_mtime_ns), int(st.st_size)), False
    return None, False


def _stat_brain_chunk(
    chunk: list[tuple[str, str, str]], *, stat_fn: Callable[..., os.stat_result],
    sleep_fn: Callable[[float], None], prev_known_ids: set[str] | None,
    active_ids: set[str] | None, known_swarm_keys: set[str], recent_cutoff_ns: int,
) -> list[tuple[str, str, str, tuple[int, int] | None, str, tuple[int, int] | None, bool]]:
    out: list[tuple[str, str, str, tuple[int, int] | None, str, tuple[int, int] | None, bool]] = []
    for root_key, conv_id, base in chunk:
        tr_str = os.path.join(base, ".system_generated", "logs", "transcript.jsonl")
        tr_rank, _ = _stat_reg_or_log(tr_str, "[警告] 读取 transcript 状态失败，跳过该文件", stat_fn=stat_fn, sleep_fn=sleep_fn)
        mem_str = os.path.join(base, ".system_generated", "swarm", "members.json")
        # S-Smart: skip ENOENT swarm probes on archived known-no-swarm dirs unless active/recent/known.
        need_swarm = (
            prev_known_ids is None or conv_id not in prev_known_ids or os.path.normcase(mem_str) in known_swarm_keys
            or (active_ids is not None and conv_id in active_ids) or (tr_rank is not None and tr_rank[0] >= recent_cutoff_ns)
        )
        mem_rank, mem_failed = (
            _stat_reg_or_log(mem_str, "[警告] 读取 Swarm members.json 状态失败，跳过缓存", stat_fn=stat_fn, sleep_fn=sleep_fn)
            if need_swarm else (None, False)
        )
        out.append((root_key, conv_id, tr_str, tr_rank, mem_str, mem_rank, mem_failed))
    return out


def _merge_brain_scan_rows(
    rows: list[Any], prev_swarm_cache: dict[str, list[Any]] | None, swarm_cache_out: dict[str, list[Any]] | None
) -> BrainArtifacts:
    tr_by_root: dict[tuple[str, str], Path] = {}
    tr_map: dict[str, Path] = {}
    tr_best: dict[str, tuple[int, int]] = {}
    tr_stats: dict[str, tuple[int, int]] = {}
    swarm_titles: dict[str, str] = {}
    swarm_rank: dict[str, tuple[int, int]] = {}
    members_fp: list[list[Any]] = []
    swarm_failed = False

    for root_key, conv_id, tr_str, tr_rank, mem_str, mem_rank, mem_failed in rows:
        if mem_failed:
            swarm_failed = True
        if tr_rank is not None:
            tr_path = Path(tr_str)
            tr_by_root[(root_key, conv_id)] = tr_path
            tr_stats[os.path.normcase(tr_str)] = tr_rank
            if conv_id not in tr_best or tr_rank > tr_best[conv_id]:
                tr_best[conv_id], tr_map[conv_id] = tr_rank, tr_path
        if mem_rank is None:
            continue
        m_mtime, m_size = mem_rank
        members_fp.append([conv_id, mem_str, m_mtime, m_size])
        read_ok, cleaned = _read_swarm_title_cached(mem_str, m_mtime, m_size, prev_swarm_cache)
        if not read_ok:
            swarm_failed = True
        elif swarm_cache_out is not None:
            swarm_cache_out[os.path.normcase(mem_str)] = [m_mtime, m_size, cleaned]
        if cleaned and (conv_id not in swarm_rank or mem_rank > swarm_rank[conv_id]):
            swarm_rank[conv_id], swarm_titles[conv_id] = mem_rank, cleaned

    members_fp.sort(key=lambda item: (item[0], item[1]))
    return BrainArtifacts(tr_by_root, tr_map, tr_stats, swarm_titles, members_fp, swarm_failed)


def discover_brain_artifacts(
    root_dir: Path, is_default_root: bool = True, *,
    prev_swarm_cache: dict[str, list[Any]] | None = None,
    swarm_cache_out: dict[str, list[Any]] | None = None,
    scandir_fn: Callable[..., Any] = os.scandir,
    stat_fn: Callable[..., os.stat_result] = os.stat,
    sleep_fn: Callable[[float], None] = time.sleep,
    prev_known_ids: set[str] | None = None, active_ids: set[str] | None = None,
) -> BrainArtifacts:
    """Discover transcripts, stats, and Swarm titles across brain/ dirs using chunked parallel stat."""
    targets = _collect_brain_targets(root_dir, is_default_root, scandir_fn)
    known_swarm_keys = {os.path.normcase(k) for k in prev_swarm_cache.keys()} if prev_swarm_cache else set()
    recent_cutoff_ns = time.time_ns() - _SWARM_RECENT_WINDOW_NS

    def _run(sub: list[tuple[str, str, str]]) -> list[Any]:
        return _stat_brain_chunk(
            sub, stat_fn=stat_fn, sleep_fn=sleep_fn, prev_known_ids=prev_known_ids,
            active_ids=active_ids, known_swarm_keys=known_swarm_keys, recent_cutoff_ns=recent_cutoff_ns,
        )

    if len(targets) >= _PARALLEL_STAT_THRESHOLD and stat_fn is os.stat:
        step = (len(targets) + _PARALLEL_STAT_WORKERS - 1) // _PARALLEL_STAT_WORKERS
        chunks = [targets[i : i + step] for i in range(0, len(targets), step)]
        with ThreadPoolExecutor(max_workers=len(chunks)) as pool:
            rows = [item for part in pool.map(_run, chunks) for item in part]
    else:
        rows = _run(targets)
    return _merge_brain_scan_rows(rows, prev_swarm_cache, swarm_cache_out)


def _collect_extra_swarm_candidates(
    brain_artifacts: BrainArtifacts, wanted: set[str], root_dir: Path | None, is_default_root: bool
) -> list[tuple[str, str]]:
    if root_dir is not None:
        return [
            (cid, str(src_root / "brain" / cid / ".system_generated" / "swarm" / "members.json"))
            for src_root in iter_source_roots(root_dir, is_default_root)
            for cid in wanted
        ]
    return [
        (cid, os.path.join(os.path.dirname(os.path.dirname(str(tr_path))), "swarm", "members.json"))
        for (_rk, cid), tr_path in brain_artifacts.transcript_by_root_and_id.items()
        if cid in wanted
    ]


def _initial_swarm_ranks(brain_artifacts: BrainArtifacts) -> dict[str, tuple[int, int]]:
    ranks: dict[str, tuple[int, int]] = {}
    for item in brain_artifacts.members_fp:
        cid, rank = str(item[0]), (int(item[2]), int(item[3]))
        if cid in brain_artifacts.swarm_titles and (cid not in ranks or rank > ranks[cid]):
            ranks[cid] = rank
    return ranks


def probe_missing_swarm_titles(
    brain_artifacts: BrainArtifacts, extra_ids: Iterable[str], *,
    root_dir: Path | None = None, is_default_root: bool = True,
    prev_swarm_cache: dict[str, list[Any]] | None = None, swarm_cache_out: dict[str, list[Any]] | None = None,
    stat_fn: Callable[..., os.stat_result] = os.stat, sleep_fn: Callable[[float], None] = time.sleep,
) -> BrainArtifacts:
    """Follow-up probe for Swarm members.json on newly active DB IDs skipped during parallel brain scan."""
    wanted = {cid for cid in extra_ids if cid}
    if not wanted:
        return brain_artifacts
    seen_mem = {os.path.normcase(str(item[1])) for item in brain_artifacts.members_fp}
    added_fp: list[list[Any]] = []
    new_titles, swarm_rank, swarm_failed = dict(brain_artifacts.swarm_titles), _initial_swarm_ranks(brain_artifacts), brain_artifacts.swarm_read_failed

    for cid, mem_str in _collect_extra_swarm_candidates(brain_artifacts, wanted, root_dir, is_default_root):
        norm = os.path.normcase(mem_str)
        if norm in seen_mem:
            continue
        seen_mem.add(norm)
        try:
            mst = _stat_entry_safe(mem_str, stat_fn=stat_fn, sleep_fn=sleep_fn)
        except OSError as exc:
            swarm_failed = True
            log_stderr(f"[警告] 读取 Swarm members.json 状态失败 ({mem_str}: {exc})，跳过缓存")
            continue
        if mst is None or not stat.S_ISREG(mst.st_mode):
            continue
        m_mtime, m_size = int(mst.st_mtime_ns), int(mst.st_size)
        added_fp.append([cid, mem_str, m_mtime, m_size])
        read_ok, cleaned = _read_swarm_title_cached(mem_str, m_mtime, m_size, prev_swarm_cache)
        if not read_ok:
            swarm_failed = True
        elif swarm_cache_out is not None:
            swarm_cache_out[norm] = [m_mtime, m_size, cleaned]
        if cleaned and (cid not in swarm_rank or (m_mtime, m_size) > swarm_rank[cid]):
            swarm_rank[cid], new_titles[cid] = (m_mtime, m_size), cleaned

    if not added_fp and swarm_failed == brain_artifacts.swarm_read_failed:
        return brain_artifacts
    merged_fp = sorted([*brain_artifacts.members_fp, *added_fp], key=lambda item: (item[0], item[1]))
    return BrainArtifacts(brain_artifacts.transcript_by_root_and_id, brain_artifacts.transcript_map, brain_artifacts.transcript_stats, new_titles, merged_fp, swarm_failed)


def discover_brain_transcripts(
    root_dir: Path, is_default_root: bool = True, *, scandir_fn: Callable[..., Any] = os.scandir,
    stat_fn: Callable[..., os.stat_result] = os.stat, sleep_fn: Callable[[float], None] = time.sleep,
) -> list[tuple[str, Path]]:
    return list(discover_brain_artifacts(root_dir, is_default_root, scandir_fn=scandir_fn, stat_fn=stat_fn, sleep_fn=sleep_fn).transcript_map.items())
