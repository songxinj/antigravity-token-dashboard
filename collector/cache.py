"""Versioned incremental per-conversation cache, atomic replace + fsync, and unchanged fast-path."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, NamedTuple

from collector.metadata import clean_prompt_text, iter_source_roots
from collector.models import (
    CACHE_SCHEMA_VERSION,
    KIND_REGULAR,
    MAX_CACHED_FIRST_USER_LEN,
    ExtractedConversation,
    RawRecord,
    RawToolCall,
    safe_nonneg_int,
)
from collector.sources import (
    BrainArtifacts,
    _resolve_transcript_for_conv,
    _stat_file_pair,
)


class LoadedCacheDoc(NamedTuple):
    entries: dict[str, dict[str, Any]]
    meta_fp: list[Any] | None
    outputs_fp: list[int] | None
    last_stats: dict[str, Any] | None
    swarm_cache: dict[str, list[Any]] | None = None
    valid: bool = False


def _replace_with_retry(src: Path, dst: Path, max_attempts: int = 8) -> None:
    """Atomically replace dst with src, retrying short Windows file-lock conflicts."""
    delay = 0.04
    for attempt in range(max_attempts):
        try:
            os.replace(src, dst)
            return
        except (PermissionError, OSError) as exc:
            winerr = getattr(exc, "winerror", None)
            is_transient = isinstance(exc, PermissionError) or winerr in (5, 32, 33)
            if not is_transient or attempt >= max_attempts - 1:
                raise
            time.sleep(delay)
            delay = min(delay * 1.5, 0.5)


def _build_conv_fingerprint(
    db_candidates: list[tuple[Path, int, int, int, int]],
    transcript_path: Path | None,
    *,
    transcript_stats: dict[str, tuple[int, int]] | None = None,
) -> list[Any]:
    """Build deterministic JSON-serializable source fingerprint for a conversation.

    A 0-byte `-wal` file carries zero uncheckpointed frames, so normalize `wal_mtime`
    to 0 whenever `wal_size == 0` to prevent self-invalidation on read-only opens.
    """
    db_fp = [
        [str(db_path), db_mtime, db_size, (wal_mtime if wal_size > 0 else 0), wal_size]
        for (db_path, db_mtime, db_size, wal_mtime, wal_size) in db_candidates
    ]
    if transcript_path is not None:
        tr_str = str(transcript_path)
        cached_stat = (
            transcript_stats.get(os.path.normcase(tr_str))
            if transcript_stats is not None
            else None
        )
        tr_mtime, tr_size = cached_stat if cached_stat is not None else _stat_file_pair(transcript_path)
        tr_fp: list[Any] | None = [tr_str, tr_mtime, tr_size]
    else:
        tr_fp = None
    return [db_fp, tr_fp]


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


def _build_outputs_fingerprint(out_dir: Path, *, include_offline: bool = True) -> list[int] | None:
    """Return output file mtime/size fingerprint (6 ints with offline bundles, or 2 ints for SQLite-only)."""
    db_path = out_dir / "dashboard.sqlite"
    dm, ds = _stat_file_pair(db_path)
    if ds <= 0:
        return None
    if not include_offline:
        return [dm, ds]
    json_path = out_dir / "data.json"
    js_path = out_dir / "data.js"
    jm, js = _stat_file_pair(json_path)
    km, ks = _stat_file_pair(js_path)
    if js <= 0 or ks <= 0:
        return None
    return [jm, js, km, ks, dm, ds]


def load_collect_cache_doc(
    cache_path: Path,
    root_dir: Path,
    is_default_root: bool,
) -> LoadedCacheDoc:
    """Load full versioned incremental cache document if valid for current root & schema."""
    empty = LoadedCacheDoc({}, None, None, None, {}, False)
    if not cache_path.is_file():
        return empty
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception:
        return empty
    if not isinstance(raw, dict):
        return empty
    if raw.get("schema_version") != CACHE_SCHEMA_VERSION:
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
) -> dict[str, dict[str, Any]]:
    """Load versioned incremental cache entries if valid for current root & schema."""
    return load_collect_cache_doc(cache_path, root_dir, is_default_root).entries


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
    suffix = f".{os.getpid()}.{threading.get_ident()}.tmp"
    tmp_path = cache_path.parent / f"{cache_path.name}{suffix}"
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


def _truncate_first_user_for_cache(first_user_content: str | None) -> str | None:
    """Clean and bound first_user_content before persisting to `.collect_cache.json`."""
    if not isinstance(first_user_content, str) or not first_user_content.strip():
        return None
    cleaned = clean_prompt_text(first_user_content, max_len=None)
    if not cleaned:
        return None
    return cleaned[:MAX_CACHED_FIRST_USER_LEN]


def _cache_entry_to_extracted(conv_id: str, entry: dict[str, Any]) -> ExtractedConversation | None:
    """Hydrate a compact cache entry back into an ExtractedConversation."""
    try:
        if "step_models" in entry:
            return None
        source_kind = str(entry.get("source_kind") or "empty")
        raw_list = entry.get("raw_records")
        if not isinstance(raw_list, list):
            return None
        model_table = entry.get("models")
        if raw_list and not isinstance(model_table, list):
            return None
        models_list = [str(m) for m in model_table] if isinstance(model_table, list) else []

        raw_records: list[RawRecord] = []
        for r in raw_list:
            m_ref = r[1]
            if not isinstance(m_ref, int) or isinstance(m_ref, bool):
                return None
            if not (0 <= m_ref < len(models_list)):
                return None
            model_name = models_list[m_ref]
            raw_records.append(
                RawRecord(
                    int(r[0]),
                    model_name,
                    int(r[2]),
                    int(r[3]),
                    int(r[4]),
                    r[5],
                    int(r[6]) if len(r) >= 7 else KIND_REGULAR,
                )
            )

        raw_tools: list[RawToolCall] = []
        raw_tools_list = entry.get("raw_tools")
        tool_table = entry.get("tools")
        if isinstance(raw_tools_list, list) and raw_tools_list:
            if not isinstance(tool_table, list):
                return None
            tools_list = [str(t) for t in tool_table]
            for tc in raw_tools_list:
                m_ref = tc[1]
                t_ref = tc[2]
                if not isinstance(m_ref, int) or isinstance(m_ref, bool) or not (0 <= m_ref < len(models_list)):
                    return None
                if not isinstance(t_ref, int) or isinstance(t_ref, bool) or not (0 <= t_ref < len(tools_list)):
                    return None
                raw_tools.append(
                    RawToolCall(
                        int(tc[0]),
                        models_list[m_ref],
                        tools_list[t_ref],
                        float(tc[3]),
                        int(tc[4]),
                        int(tc[5]) if len(tc) >= 6 else 0,
                        int(tc[6]) if len(tc) >= 7 else 0,
                        int(tc[7]) if len(tc) >= 8 else 0,
                    )
                )

        user_msgs = int(entry.get("user_msgs") or 0)
        first_user = entry.get("first_user_content")
        if first_user is not None and not isinstance(first_user, str):
            first_user = None
        default_enum = int(entry.get("default_enum") or 0)
        first_user_checked = bool(entry.get("first_user_checked"))
        ctx_limit = safe_nonneg_int(entry.get("ctx_limit"))
        compactions = safe_nonneg_int(entry.get("compactions"))
        return ExtractedConversation(
            conv_id=conv_id,
            source_kind=source_kind,
            raw_records=raw_records,
            user_msgs=user_msgs,
            first_user_content=first_user,
            step_models={},
            default_enum=default_enum,
            first_user_checked=first_user_checked,
            cacheable=True,
            used_meta_ts=bool(entry.get("used_meta_ts")),
            ctx_limit=ctx_limit,
            compactions=compactions,
            raw_tools=raw_tools,
        )
    except Exception:
        return None


def _extracted_to_cache_entry(
    fp: list[Any],
    extracted: ExtractedConversation,
    *,
    fallback_meta_ts: int = 0,
) -> dict[str, Any]:
    """Serialize an ExtractedConversation into a compact cache entry.

    Omits unused `step_models`, deduplicates repeated model/tool strings via per-entry
    tables, and truncates `first_user_content` to `MAX_CACHED_FIRST_USER_LEN`.
    """
    model_table: list[str] = []
    model_idx_map: dict[str, int] = {}
    compact_records: list[list[Any]] = []

    for r in extracted.raw_records:
        m_idx = model_idx_map.get(r.model)
        if m_idx is None:
            m_idx = len(model_table)
            model_idx_map[r.model] = m_idx
            model_table.append(r.model)
        compact_records.append([r.ts, m_idx, r.inp, r.cache_read, r.out, r.dur_s, r.kind])

    tool_table: list[str] = []
    tool_idx_map: dict[str, int] = {}
    compact_tools: list[list[Any]] = []
    for tc in extracted.raw_tools:
        m_idx = model_idx_map.get(tc.model)
        if m_idx is None:
            m_idx = len(model_table)
            model_idx_map[tc.model] = m_idx
            model_table.append(tc.model)
        t_idx = tool_idx_map.get(tc.tool)
        if t_idx is None:
            t_idx = len(tool_table)
            tool_idx_map[tc.tool] = t_idx
            tool_table.append(tc.tool)
        compact_tools.append([tc.ts, m_idx, t_idx, tc.dur_s, tc.status, tc.inp, tc.cache_read, tc.out])

    return {
        "fp": fp,
        "fallback_meta_ts": fallback_meta_ts,
        "used_meta_ts": extracted.used_meta_ts,
        "source_kind": extracted.source_kind,
        "user_msgs": extracted.user_msgs,
        "first_user_content": _truncate_first_user_for_cache(extracted.first_user_content),
        "first_user_checked": extracted.first_user_checked,
        "default_enum": extracted.default_enum,
        "ctx_limit": extracted.ctx_limit,
        "compactions": extracted.compactions,
        "models": model_table,
        "raw_records": compact_records,
        "tools": tool_table,
        "raw_tools": compact_tools,
    }


def _outputs_fp_matches(
    saved_fp: list[int] | None,
    current_fp: list[int] | None,
    *,
    include_offline: bool,
) -> bool:
    if saved_fp is None or current_fp is None:
        return False
    if saved_fp == current_fp:
        return True
    # A full snapshot (6 ints: json, js, db) also satisfies a SQLite-only check (last 2 ints: db).
    if not include_offline and len(saved_fp) == 6 and len(current_fp) == 2:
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
    include_offline: bool = True,
) -> dict[str, Any] | None:
    """Return cached stats dict (with unchanged=True) if ALL sources & outputs are identical."""
    entries = loaded_doc.entries
    if not entries or loaded_doc.meta_fp is None or loaded_doc.outputs_fp is None:
        return None
    if not isinstance(loaded_doc.last_stats, dict):
        return None
    if current_meta_fp != loaded_doc.meta_fp:
        return None

    current_outputs_fp = _build_outputs_fingerprint(out_dir, include_offline=include_offline)
    if not _outputs_fp_matches(loaded_doc.outputs_fp, current_outputs_fp, include_offline=include_offline):
        return None

    from collector.db import DB_FILENAME, is_dashboard_sqlite_fresh

    expected_ver = loaded_doc.last_stats.get("data_version")
    expected_ver_str = str(expected_ver) if expected_ver else None
    if not is_dashboard_sqlite_fresh(out_dir / DB_FILENAME, expected_data_version=expected_ver_str):
        return None

    all_conv_ids = set(db_candidates_map.keys()) | set(brain_artifacts.transcript_map.keys())
    if all_conv_ids != set(entries.keys()):
        return None

    for conv_id in all_conv_ids:
        cached = entries.get(conv_id)
        if not isinstance(cached, dict):
            return None
        db_cands = db_candidates_map.get(conv_id, [])
        tr_path = _resolve_transcript_for_conv(
            conv_id,
            db_cands,
            brain_artifacts.transcript_map,
            root_dir,
            brain_artifacts=brain_artifacts,
        )
        fp = _build_conv_fingerprint(
            db_cands,
            tr_path,
            transcript_stats=brain_artifacts.transcript_stats,
        )
        if cached.get("fp") != fp:
            return None

    stats = dict(loaded_doc.last_stats)
    stats["cache_hits"] = len(all_conv_ids)
    stats["cache_misses"] = 0
    stats["unchanged"] = True
    return stats
