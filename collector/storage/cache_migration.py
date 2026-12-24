"""One-time read-only migration loader from legacy `.collect_cache.json` to `CacheIndexSnapshot`."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from collector.core.constants import CACHE_SCHEMA_VERSION
from collector.core.records import log_stderr, max_valid_epoch_sec
from collector.ingest.cache_codec import _cache_entry_to_extracted
from collector.storage.conv_summary import encode_conv_summary, summarize_extracted_conv


def extract_legacy_db_fp(raw_fp: Any) -> list[int] | None:
    if not isinstance(raw_fp, list):
        return None
    if len(raw_fp) == 6:
        return raw_fp[-2:]
    if len(raw_fp) == 2:
        return list(raw_fp)
    return None


def _convert_legacy_entry(
    cid: str,
    entry: Any,
    valid_upper: int,
) -> tuple[tuple[str, str, int, bool, bool, str, str, None], str, bool] | None:
    if not isinstance(entry, dict) or "fp" not in entry:
        return None
    ext = _cache_entry_to_extracted(cid, entry)
    if ext is None:
        return None
    fp_val = entry["fp"]
    fp_json = json.dumps(fp_val, ensure_ascii=False, separators=(",", ":"))
    has_wal = (
        isinstance(fp_val, list)
        and bool(fp_val)
        and isinstance(fp_val[0], list)
        and any(isinstance(c, list) and len(c) >= 5 and int(c[4] or 0) > 0 for c in fp_val[0])
    )
    sm_json = encode_conv_summary(summarize_extracted_conv(ext, valid_upper))
    row_tuple = (
        cid, fp_json, int(entry.get("fallback_meta_ts") or 0),
        bool(entry.get("used_meta_ts")), bool(entry.get("first_user_checked")),
        str(entry.get("source_kind") or "empty"), sm_json, None,
    )
    pay_json = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
    return row_tuple, pay_json, has_wal


def load_legacy_json_as_parts(
    legacy_path: Path,
    norm_expected_root: str,
    is_default_root: bool,
) -> dict[str, Any] | None:
    """Parse legacy `.collect_cache.json` once for migration into `.collect_cache.sqlite`."""
    try:
        raw = json.loads(legacy_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log_stderr(f"[警告] 读取旧版增量缓存失败，回退重扫 ({legacy_path.name}: {exc})")
        return None
    if not isinstance(raw, dict) or raw.get("schema_version") != CACHE_SCHEMA_VERSION:
        return None
    if os.path.normcase(str(raw.get("root") or "")) != norm_expected_root:
        return None
    if bool(raw.get("is_default_root")) != bool(is_default_root):
        return None
    entries = raw.get("entries")
    if not isinstance(entries, dict):
        return None

    valid_upper = max_valid_epoch_sec()
    rows: dict[str, tuple[Any, ...]] = {}
    payloads: dict[str, str] = {}
    wal_ids: set[str] = set()
    for cid, entry in entries.items():
        conv = _convert_legacy_entry(cid, entry, valid_upper)
        if conv is None:
            continue
        row_tuple, pay_json, has_wal = conv
        rows[cid] = row_tuple
        payloads[cid] = pay_json
        if has_wal:
            wal_ids.add(cid)

    db_fp = extract_legacy_db_fp(raw.get("outputs_fp"))
    return {
        "rows": rows,
        "payloads": payloads,
        "wal_ids": frozenset(wal_ids),
        "meta_fp": raw.get("meta_fp") if isinstance(raw.get("meta_fp"), list) else None,
        "db_fp": db_fp,
        "last_stats": raw.get("last_stats") if isinstance(raw.get("last_stats"), dict) else None,
        "swarm_cache": raw.get("swarm_cache") if isinstance(raw.get("swarm_cache"), dict) else {},
    }


def build_legacy_migration_rows(
    cache_snap: Any,
    *,
    extra_meta_updates: dict[str, str],
) -> tuple[dict[str, str], list[tuple[str, str, int, int, int, str, str, str | None]], list[tuple[str, str]]]:
    """Assemble full-replace rows & meta to materialize a migrated legacy JSON snapshot into SQLite."""
    dumps = lambda obj: json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    meta_updates = {
        "meta_fp": dumps(cache_snap.meta_fp),
        "meta_content_hash": cache_snap.meta_content_hash or "",
        "db_fp": dumps(cache_snap.db_fp),
        "content_version": cache_snap.content_version or "",
        "last_stats": dumps(cache_snap.last_stats),
        "swarm_cache": dumps(cache_snap.swarm_cache),
        "wal_active_ids": dumps(sorted(cache_snap.wal_active_ids)),
        **extra_meta_updates,
    }
    upsert_idx = [
        (cid, r.fp_json, r.fallback_meta_ts, int(r.used_meta_ts), int(r.first_user_checked), r.source_kind, r.summary_json, r.ckpt_json)
        for cid, r in cache_snap.rows.items()
    ]
    legacy_pay = cache_snap.legacy_payloads or {}
    upsert_pay = [(cid, legacy_pay[cid]) for cid in cache_snap.rows if cid in legacy_pay]
    return meta_updates, upsert_idx, upsert_pay
