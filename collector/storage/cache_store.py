"""SQLite-backed incremental cache store (`.collect_cache.sqlite`) with legacy JSON migration."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, NamedTuple

from collector.core.constants import CACHE_DB_FILENAME, CACHE_DB_SCHEMA_VERSION, CACHE_FILENAME, CACHE_SCHEMA_VERSION
from collector.core.records import log_stderr
from collector.core.sqlite_io import close_sqlite_quietly, connect_sqlite_ro_with_retry, fsync_file, replace_file_with_retry
from collector.ingest.cache_codec import LoadedCacheDoc
from collector.storage.cache_migration import load_legacy_json_as_parts
from collector.storage.sqlite_schema import (
    cleanup_sqlite_sidecars,
    rollback_sqlite_quietly,
    unlink_path_quietly,
)

_CACHE_DDL = (
    "CREATE TABLE IF NOT EXISTS cache_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
    "CREATE TABLE IF NOT EXISTS conv_index ("
    "conv_id TEXT PRIMARY KEY, fp_json TEXT NOT NULL, fallback_meta_ts INTEGER NOT NULL,"
    "used_meta_ts INTEGER NOT NULL, first_user_checked INTEGER NOT NULL,"
    "source_kind TEXT NOT NULL, summary_json TEXT NOT NULL, ckpt_json TEXT);"
    "CREATE TABLE IF NOT EXISTS conv_payloads (conv_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL);"
)


class ConvIndexRow(NamedTuple):
    conv_id: str
    fp_json: str
    fallback_meta_ts: int
    used_meta_ts: bool
    first_user_checked: bool
    source_kind: str
    summary_json: str
    ckpt_json: str | None


class CacheIndexSnapshot(NamedTuple):
    valid: bool
    rows: dict[str, ConvIndexRow]
    meta_fp: list[Any] | None
    meta_content_hash: str | None
    db_fp: list[int] | None
    content_version: str | None
    last_stats: dict[str, Any] | None
    swarm_cache: dict[str, list[Any]]
    wal_active_ids: frozenset[str]
    migrated_from_legacy: bool = False
    legacy_payloads: dict[str, str] | None = None


def empty_cache_snapshot() -> CacheIndexSnapshot:
    return CacheIndexSnapshot(False, {}, None, None, None, None, None, {}, frozenset())


def _norm_root_str(root_dir: Path) -> str:
    try:
        return os.path.normcase(str(root_dir.resolve()))
    except OSError:
        return os.path.normcase(str(root_dir))


def _decode_json_opt(raw: str | None) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return None


_RW_PRAGMAS = ("page_size = 8192", "journal_mode = DELETE", "synchronous = NORMAL", "temp_store = MEMORY", "busy_timeout = 5000")
_STAGE_PRAGMAS = ("page_size = 8192", "journal_mode = OFF", "synchronous = OFF", "temp_store = MEMORY")


def _open_cache_rw(db_path: Path, *, staged: bool = False) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), isolation_level=None, timeout=5.0)
    try:
        for pragma in (_STAGE_PRAGMAS if staged else _RW_PRAGMAS):
            conn.execute(f"PRAGMA {pragma}")
        conn.executescript(_CACHE_DDL)
        return conn
    except BaseException:
        close_sqlite_quietly(conn)
        raise


def _snapshot_from_meta_and_rows(meta: dict[str, str], rows: dict[str, ConvIndexRow]) -> CacheIndexSnapshot:
    meta_fp, db_fp = _decode_json_opt(meta.get("meta_fp")), _decode_json_opt(meta.get("db_fp"))
    last_stats, swarm_raw, wal_raw = _decode_json_opt(meta.get("last_stats")), _decode_json_opt(meta.get("swarm_cache")), _decode_json_opt(meta.get("wal_active_ids"))
    return CacheIndexSnapshot(
        valid=True, rows=rows, meta_fp=meta_fp if isinstance(meta_fp, list) else None,
        meta_content_hash=meta.get("meta_content_hash") or None, db_fp=db_fp if isinstance(db_fp, list) else None,
        content_version=meta.get("content_version") or None,
        last_stats=last_stats if isinstance(last_stats, dict) else None, swarm_cache=swarm_raw if isinstance(swarm_raw, dict) else {},
        wal_active_ids=frozenset(wal_raw) if isinstance(wal_raw, list) else frozenset(),
    )


def _try_migrate_legacy_snapshot(out_dir: Path, root_dir: Path, is_default_root: bool) -> CacheIndexSnapshot:
    legacy = out_dir / CACHE_FILENAME
    if not legacy.is_file():
        return empty_cache_snapshot()
    parts = load_legacy_json_as_parts(legacy, _norm_root_str(root_dir), is_default_root)
    if parts is None:
        return empty_cache_snapshot()
    rows = {cid: ConvIndexRow(*rt) for cid, rt in parts["rows"].items()}
    return CacheIndexSnapshot(
        True, rows, parts["meta_fp"], None, parts["db_fp"], None,
        parts["last_stats"], parts["swarm_cache"], parts["wal_ids"],
        migrated_from_legacy=True, legacy_payloads=parts["payloads"],
    )


def load_cache_index(out_dir: Path, root_dir: Path, is_default_root: bool) -> CacheIndexSnapshot:
    """Load lightweight `cache_meta` + `conv_index` (~250 KB) without reading raw record payloads."""
    db_path = out_dir / CACHE_DB_FILENAME
    if not db_path.is_file():
        return _try_migrate_legacy_snapshot(out_dir, root_dir, is_default_root)

    conn: sqlite3.Connection | None = None
    try:
        conn = connect_sqlite_ro_with_retry(db_path, timeout=2.0)
        meta = {str(k): str(v) for k, v in conn.execute("SELECT key, value FROM cache_meta").fetchall()}
        if (
            meta.get("cache_schema_version") != str(CACHE_SCHEMA_VERSION)
            or meta.get("db_schema_version") != str(CACHE_DB_SCHEMA_VERSION)
            or os.path.normcase(meta.get("root", "")) != _norm_root_str(root_dir)
            or (meta.get("is_default_root") == "1") != bool(is_default_root)
        ):
            return empty_cache_snapshot()
        raw_rows = conn.execute(
            "SELECT conv_id, fp_json, fallback_meta_ts, used_meta_ts, "
            "first_user_checked, source_kind, summary_json, ckpt_json FROM conv_index"
        ).fetchall()
    except (sqlite3.Error, OSError, ValueError) as exc:
        log_stderr(f"[警告] 读取增量缓存库失败，回退重扫 ({db_path.name}: {exc})")
        return empty_cache_snapshot()
    finally:
        close_sqlite_quietly(conn)

    rows = {
        str(r[0]): ConvIndexRow(str(r[0]), str(r[1]), int(r[2]), bool(r[3]), bool(r[4]), str(r[5]), str(r[6]), str(r[7]) if r[7] is not None else None)
        for r in raw_rows
    }
    return _snapshot_from_meta_and_rows(meta, rows)


def _rollback_quietly(conn: sqlite3.Connection | None) -> None:
    rollback_sqlite_quietly(conn)


def _read_payload_chunk(conn: sqlite3.Connection, chunk: list[str], out: dict[str, dict[str, Any]]) -> None:
    ph = ",".join("?" for _ in chunk)
    rows = conn.execute(f"SELECT conv_id, payload_json FROM conv_payloads WHERE conv_id IN ({ph})", chunk).fetchall()
    for cid, p_json in rows:
        parsed = _decode_json_opt(p_json)
        if isinstance(parsed, dict):
            out[str(cid)] = parsed


def load_cache_payloads(cache_db_path: Path, conv_ids: list[str] | set[str]) -> dict[str, dict[str, Any]]:
    """Lazily load compact entry JSONs only for requested `conv_ids` (never whole history)."""
    if not conv_ids or not cache_db_path.is_file():
        return {}
    ids = list(conv_ids)
    out: dict[str, dict[str, Any]] = {}
    conn: sqlite3.Connection | None = None
    try:
        conn = connect_sqlite_ro_with_retry(cache_db_path, timeout=2.0)
        for off in range(0, len(ids), 500):
            _read_payload_chunk(conn, ids[off : off + 500], out)
    except (sqlite3.Error, OSError) as exc:
        log_stderr(f"[警告] 读取增量缓存载荷失败，部分会话将重新提取 ({cache_db_path.name}: {exc})")
        return out
    finally:
        close_sqlite_quietly(conn)
    return out


def _delete_cache_ids(conn: sqlite3.Connection, delete_ids: list[str]) -> None:
    for off in range(0, len(delete_ids), 500):
        chunk = delete_ids[off : off + 500]
        ph = ",".join("?" for _ in chunk)
        conn.execute(f"DELETE FROM conv_index WHERE conv_id IN ({ph})", chunk)
        conn.execute(f"DELETE FROM conv_payloads WHERE conv_id IN ({ph})", chunk)


def _build_base_cache_meta(root_dir: Path, is_default_root: bool, meta_updates: dict[str, str]) -> list[tuple[str, str]]:
    try:
        resolved_root = str(root_dir.resolve())
    except OSError:
        resolved_root = str(root_dir)
    return list({
        "cache_schema_version": str(CACHE_SCHEMA_VERSION),
        "db_schema_version": str(CACHE_DB_SCHEMA_VERSION),
        "root": resolved_root,
        "is_default_root": "1" if is_default_root else "0",
        **meta_updates,
    }.items())


def _unlink_quietly(path: Path | None) -> None:
    unlink_path_quietly(path)


def _write_cache_rows(
    conn: sqlite3.Connection,
    upsert_index: list[tuple[str, str, int, int, int, str, str, str | None]],
    upsert_payloads: list[tuple[str, str]],
    meta_items: list[tuple[str, str]],
) -> None:
    if upsert_index:
        conn.executemany(
            "INSERT OR REPLACE INTO conv_index (conv_id, fp_json, fallback_meta_ts, used_meta_ts, "
            "first_user_checked, source_kind, summary_json, ckpt_json) VALUES (?,?,?,?,?,?,?,?)", upsert_index,
        )
    if upsert_payloads:
        conn.executemany("INSERT OR REPLACE INTO conv_payloads (conv_id, payload_json) VALUES (?,?)", upsert_payloads)
    conn.executemany("INSERT OR REPLACE INTO cache_meta (key, value) VALUES (?,?)", meta_items)


def apply_cache_delta(
    cache_db_path: Path, root_dir: Path, is_default_root: bool, *,
    meta_updates: dict[str, str], upsert_index: list[tuple[str, str, int, int, int, str, str, str | None]],
    upsert_payloads: list[tuple[str, str]], delete_ids: list[str], full_replace: bool = False,
) -> None:
    """Commit delta rows in-place, or atomically rebuild via temp file on `full_replace` (heals corrupt DBs)."""
    meta_items = _build_base_cache_meta(root_dir, is_default_root, meta_updates)
    tmp_path = cache_db_path.parent / f"{cache_db_path.name}.{os.getpid()}.{threading.get_ident()}.tmp" if full_replace else None
    conn: sqlite3.Connection | None = None
    try:
        _unlink_quietly(tmp_path)
        conn = _open_cache_rw(tmp_path if tmp_path is not None else cache_db_path, staged=full_replace)
        conn.execute("BEGIN" if full_replace else "BEGIN IMMEDIATE")
        if not full_replace and delete_ids:
            _delete_cache_ids(conn, delete_ids)
        _write_cache_rows(conn, upsert_index, upsert_payloads, meta_items)
        conn.execute("COMMIT")
        if tmp_path is not None:
            conn.close()
            conn = None
            fsync_file(tmp_path)
            cleanup_sqlite_sidecars(cache_db_path)
            replace_file_with_retry(tmp_path, cache_db_path)
            cleanup_sqlite_sidecars(cache_db_path)
    except BaseException:
        _rollback_quietly(conn)
        raise
    finally:
        close_sqlite_quietly(conn)
        _unlink_quietly(tmp_path)


def update_cache_meta_only(cache_db_path: Path, meta_updates: dict[str, str]) -> None:
    """Fast metadata-only refresh (e.g. `meta_fp` after semantic no-op)."""
    if not meta_updates or not cache_db_path.is_file():
        return
    conn: sqlite3.Connection | None = None
    try:
        conn = _open_cache_rw(cache_db_path)
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany("INSERT OR REPLACE INTO cache_meta (key, value) VALUES (?,?)", list(meta_updates.items()))
        conn.execute("COMMIT")
    except (sqlite3.Error, OSError) as exc:
        _rollback_quietly(conn)
        log_stderr(f"[警告] 更新增量缓存元数据失败 ({exc})，不影响本次数据输出")
    finally:
        close_sqlite_quietly(conn)


def load_sqlite_cache_as_doc(cache_db_path: Path, root_dir: Path, is_default_root: bool) -> LoadedCacheDoc:
    """Reconstruct a legacy `LoadedCacheDoc` from `.collect_cache.sqlite` for facade/test callers."""
    snap = load_cache_index(cache_db_path.parent, root_dir, is_default_root)
    if not snap.valid or snap.migrated_from_legacy:
        return LoadedCacheDoc({}, None, None, None, None, False)
    payloads = load_cache_payloads(cache_db_path, list(snap.rows.keys()))
    outputs_fp: list[int] | None = list(snap.db_fp) if snap.db_fp is not None else None
    return LoadedCacheDoc(payloads, snap.meta_fp, outputs_fp, snap.last_stats, snap.swarm_cache, True)
