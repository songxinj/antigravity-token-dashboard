"""Summary statistics, atomic JSON/JS output writers with fsync, and CLI summary printer."""

from __future__ import annotations

import json
import math
import os
import shutil
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from collector.cache import (
    _build_conv_fingerprint,
    _cache_entry_to_extracted,
    _extracted_to_cache_entry,
    _replace_with_retry,
)
from collector.db import DB_FILENAME, _build_conversation_tree
from collector.models import (
    LEGACY_UNRECORDED_MODEL,
    NO_WORKSPACE_LABEL,
    REC_CACHE,
    REC_DUR,
    REC_INP,
    REC_MODEL,
    REC_OUT,
    UNKNOWN_MODEL,
    ExtractedConversation,
    ModelTotals,
    RawRecord,
    RawToolCall,
    log_stderr,
)
from collector.sources import (
    BrainArtifacts,
    _extract_single_conversation,
    _resolve_transcript_for_conv,
)
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime


_SNAPSHOT_FILES = ("data.json", "data.js", DB_FILENAME)
_SQLITE_ONLY_SNAPSHOT_FILES = (DB_FILENAME,)
_PENDING_SNAPSHOT = ".collect-publish"
_SCRATCH_PREFIX = ".collect-"


def _is_transient_win_lock(exc: OSError) -> bool:
    return isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 32, 33)


def _remove_tree_best_effort(path: Path, *, max_attempts: int = 5) -> None:
    """Remove a scratch directory with short Windows lock retries without failing a committed sync."""
    if not path.exists():
        return
    delay = 0.04
    last_exc: OSError | None = None
    for attempt in range(max_attempts):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except OSError as exc:
            last_exc = exc
            if not _is_transient_win_lock(exc) or attempt >= max_attempts - 1:
                break
            time.sleep(delay)
            delay = min(delay * 1.5, 0.3)
    if last_exc is not None:
        log_stderr(f"[警告] 清理临时快照目录失败 ({path.name}: {last_exc})，将在下次同步时重试清理")


@contextmanager
def managed_scratch_dir(out_dir: Path) -> Iterator[Path]:
    """Create a `.collect-*` scratch dir and clean it up safely without failing committed writes."""
    scratch = Path(tempfile.mkdtemp(prefix=_SCRATCH_PREFIX, dir=out_dir))
    try:
        yield scratch
    finally:
        _remove_tree_best_effort(scratch)


def _cleanup_stale_scratch_dirs(out_dir: Path) -> None:
    """Reap orphaned `.collect-*` temp dirs left by earlier crashed/locked cleanups."""
    try:
        entries = list(os.scandir(out_dir))
    except OSError:
        return
    for entry in entries:
        name = entry.name
        if not name.startswith(_SCRATCH_PREFIX) or name == _PENDING_SNAPSHOT:
            continue
        _remove_tree_best_effort(Path(entry.path))


def _link_or_copy(src: Path, dst: Path) -> None:
    try:
        os.link(src, dst)
    except FileNotFoundError:
        raise
    except OSError:
        shutil.copy2(src, dst)


def _rollback_snapshot(
    out_dir: Path,
    scratch_dir: Path,
    snapshot_files: tuple[str, ...] = _SNAPSHOT_FILES,
) -> None:
    pending = out_dir / _PENDING_SNAPSHOT
    for name in reversed(snapshot_files):
        incoming = pending / "incoming" / name
        previous = pending / "previous" / name
        if incoming.exists():
            continue
        target = out_dir / name
        if previous.exists():
            restore = scratch_dir / name
            _link_or_copy(previous, restore)
            _replace_with_retry(restore, target)
        elif (pending / ".manifest").is_file():
            try:
                manifest = {
                    line.strip()
                    for line in (pending / ".manifest").read_text(encoding="utf-8").splitlines()
                    if line.strip()
                }
            except OSError:
                manifest = set(snapshot_files)
            if name in manifest:
                try:
                    _replace_with_retry(target, incoming)
                except FileNotFoundError:
                    pass
        else:
            try:
                _replace_with_retry(target, incoming)
            except FileNotFoundError:
                pass
    _replace_with_retry(pending, scratch_dir / "retired")


def recover_interrupted_snapshot(out_dir: Path) -> None:
    """Restore the last complete snapshot if a writer exited during publication, then reap scratch dirs."""
    if (out_dir / _PENDING_SNAPSHOT).exists():
        with managed_scratch_dir(out_dir) as scratch:
            _rollback_snapshot(out_dir, scratch)
    _cleanup_stale_scratch_dirs(out_dir)


def publish_snapshot(
    out_dir: Path,
    incoming: Path,
    *,
    snapshot_files: tuple[str, ...] = _SNAPSHOT_FILES,
) -> None:
    """Publish prepared files with rollback on failure. Caller holds the collection lock."""
    snapshot = incoming.parent
    scratch_dir = snapshot.parent
    previous = snapshot / "previous"
    previous.mkdir()
    (snapshot / ".manifest").write_text("\n".join(snapshot_files) + "\n", encoding="utf-8")
    for name in snapshot_files:
        try:
            _link_or_copy(out_dir / name, previous / name)
        except FileNotFoundError:
            continue

    # The pending directory is the recovery marker. Leave it in place if rollback also fails.
    pending = out_dir / _PENDING_SNAPSHOT
    _replace_with_retry(snapshot, pending)
    try:
        for name in snapshot_files:
            _replace_with_retry(pending / "incoming" / name, out_dir / name)
        _replace_with_retry(pending, scratch_dir / "retired")
    except BaseException:
        _rollback_snapshot(out_dir, scratch_dir, snapshot_files)
        raise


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
    """Hydrate unchanged cached conversations and extract cache misses in parallel."""
    transcript_map = brain_artifacts.transcript_map
    all_conv_ids = sorted(set(db_candidates_map.keys()) | set(transcript_map.keys()))

    extracted_by_id: dict[str, ExtractedConversation] = {}
    next_cache_entries: dict[str, dict[str, Any]] = {}
    work_items: list[tuple[str, list[tuple[Path, int, int, int, int]], Path | None, list[Any], bool, int]] = []
    cache_hits = 0
    cache_misses = 0

    for conv_id in all_conv_ids:
        db_cands = db_candidates_map.get(conv_id, [])
        tr_path = _resolve_transcript_for_conv(
            conv_id, db_cands, transcript_map, root_dir, brain_artifacts=brain_artifacts
        )
        fp = _build_conv_fingerprint(
            db_cands, tr_path, transcript_stats=brain_artifacts.transcript_stats
        )
        m = metadata.get(conv_id) or {}
        need_first_user = (not m.get("title") and not m.get("preview")) or bool(m.get("swarm_title"))
        fallback_meta_ts = int(m.get("last_mod_ts") or 0) if db_cands else 0

        cached = existing_cache.get(conv_id) if use_cache else None
        hydrated: ExtractedConversation | None = None
        if (
            isinstance(cached, dict)
            and cached.get("fp") == fp
            and (not cached.get("used_meta_ts") or cached.get("fallback_meta_ts") == fallback_meta_ts)
        ):
            cand_ext = _cache_entry_to_extracted(conv_id, cached)
            if cand_ext is not None and (not need_first_user or cand_ext.first_user_checked):
                hydrated = cand_ext

        if hydrated is not None:
            cache_hits += 1
            extracted_by_id[conv_id] = hydrated
            next_cache_entries[conv_id] = cached  # type: ignore[assignment]
        else:
            cache_misses += 1
            work_items.append((conv_id, db_cands, tr_path, fp, need_first_user, fallback_meta_ts))

    if work_items:
        max_workers = min(8, os.cpu_count() or 4, len(work_items))
        if max_workers <= 1:
            for cid, db_cands, tr_path, fp, need_first, fb_ts in work_items:
                ext = _extract_single_conversation(
                    cid, db_cands, tr_path,
                    need_first_user=need_first, fallback_meta_ts=fb_ts, max_valid_ts=valid_upper,
                )
                extracted_by_id[cid] = ext
                if ext.cacheable:
                    next_cache_entries[cid] = _extracted_to_cache_entry(fp, ext, fallback_meta_ts=fb_ts)
        else:
            def _run_work(
                item: tuple[str, list[tuple[Path, int, int, int, int]], Path | None, list[Any], bool, int],
            ) -> tuple[str, list[Any], int, ExtractedConversation]:
                cid, db_cands, tr_path, fp, need_first, fb_ts = item
                ext = _extract_single_conversation(
                    cid, db_cands, tr_path,
                    need_first_user=need_first, fallback_meta_ts=fb_ts, max_valid_ts=valid_upper,
                )
                return cid, fp, fb_ts, ext

            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                for cid, fp, fb_ts, ext in executor.map(_run_work, work_items):
                    extracted_by_id[cid] = ext
                    if ext.cacheable:
                        next_cache_entries[cid] = _extracted_to_cache_entry(fp, ext, fallback_meta_ts=fb_ts)

    return extracted_by_id, next_cache_entries, cache_hits, cache_misses


def align_subagent_workspaces_with_roots(
    collected_convs: list[tuple[dict[str, Any], list[RawRecord]]],
) -> None:
    """Align subagent workspace/workspace_path with their root conversation (100% SQLite/JS parity)."""
    convs_only = [item[0] for item in collected_convs]
    tree = _build_conversation_tree(convs_only)
    root_of: list[int] = tree["root"]
    for i, conv_obj in enumerate(convs_only):
        r_idx = root_of[i]
        if r_idx == i:
            continue
        rc = convs_only[r_idx]
        root_ws = str(rc.get("workspace") or "").strip()
        conv_obj["workspace"] = root_ws if root_ws else NO_WORKSPACE_LABEL
        root_wp = str(rc.get("workspace_path") or "").strip()
        if root_wp:
            conv_obj["workspace_path"] = root_wp


def finalize_payload_dict(
    root_dir: Path,
    collected_convs: list[tuple[dict[str, Any], list[RawRecord]]],
    model_totals_mut: dict[str, list[int]],
    *,
    raw_tools_by_conv_id: dict[str, list[RawToolCall]] | None = None,
) -> tuple[dict[str, Any], dict[str, ModelTotals]]:
    """Sort conversations/models/records/tool_calls deterministically and assemble the JSON payload."""
    collected_convs.sort(key=lambda item: (-item[0]["last_ts"], item[0]["id"]))
    sorted_models = sorted(model_totals_mut.keys(), key=lambda name: (-model_totals_mut[name][3], name))
    model_index = {name: idx for idx, name in enumerate(sorted_models)}

    tools_map = raw_tools_by_conv_id or {}
    tool_counts: dict[str, int] = {}
    for conv_obj, _ in collected_convs:
        cid = str(conv_obj.get("id") or "")
        for tc in tools_map.get(cid, ()):
            tool_counts[tc.tool] = tool_counts.get(tc.tool, 0) + 1
            if tc.model not in model_index:
                model_index[tc.model] = len(sorted_models)
                sorted_models.append(tc.model)
    sorted_tools = sorted(tool_counts.keys(), key=lambda name: (-tool_counts[name], name))
    tool_index = {name: idx for idx, name in enumerate(sorted_tools)}

    conversations: list[dict[str, Any]] = []
    sort_items: list[tuple[int, int, int, list[int | float]]] = []
    tool_sort_items: list[tuple[int, int, int, list[int | float]]] = []
    for conv_idx, (conv_obj, raw_records) in enumerate(collected_convs):
        conversations.append(conv_obj)
        for seq_in_conv, rec in enumerate(raw_records):
            sort_items.append(
                (
                    rec.ts,
                    conv_idx,
                    seq_in_conv,
                    [
                        rec.ts,
                        conv_idx,
                        model_index[rec.model],
                        rec.inp,
                        rec.cache_read,
                        rec.out,
                        rec.dur_s,
                        rec.kind,
                    ],
                )
            )
        cid = str(conv_obj.get("id") or "")
        for seq_tc, tc in enumerate(tools_map.get(cid, ())):
            tool_sort_items.append(
                (
                    tc.ts,
                    conv_idx,
                    seq_tc,
                    [
                        tc.ts,
                        conv_idx,
                        model_index[tc.model],
                        tool_index[tc.tool],
                        tc.dur_s,
                        tc.status,
                        tc.inp,
                        tc.cache_read,
                        tc.out,
                    ],
                )
            )

    sort_items.sort(key=lambda item: (item[0], item[1], item[2]))
    tool_sort_items.sort(key=lambda item: (item[0], item[1], item[2]))
    payload: dict[str, Any] = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "root": str(root_dir),
        "models": sorted_models,
        "tools": sorted_tools,
        "conversations": conversations,
        "records": [item[3] for item in sort_items],
        "tool_calls": [item[3] for item in tool_sort_items],
    }
    stats_summary: dict[str, ModelTotals] = {
        name: ModelTotals(vals[0], vals[1], vals[2], vals[3], vals[4])
        for name, vals in model_totals_mut.items()
    }
    return payload, stats_summary


def percentile_linear(sorted_values: list[float], p: float) -> float:
    """Compute percentile with linear interpolation on a sorted list."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = (len(sorted_values) - 1) * p
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return sorted_values[low]
    return sorted_values[low] * (high - pos) + sorted_values[high] * (pos - low)


def compute_summary_stats(
    payload: dict[str, Any],
    model_stats: dict[str, ModelTotals | tuple[int, int, int, int, int]],
    *,
    cache_hits: int = 0,
    cache_misses: int = 0,
    elapsed_ms: int = 0,
    unchanged: bool = False,
) -> dict[str, Any]:
    """Compute overall token, speed, and cache statistics from a built payload."""
    records = payload["records"]
    total_in = sum(r[REC_INP] for r in records)
    total_cache = sum(r[REC_CACHE] for r in records)
    total_out = sum(r[REC_OUT] for r in records)
    total_all = total_in + total_cache + total_out

    valid_speeds: list[float] = []
    valid_out_sum = 0
    valid_dur_sum = 0.0
    for rec in records:
        dur_s = rec[REC_DUR]
        if dur_s > 0:
            out = rec[REC_OUT]
            valid_out_sum += out
            valid_dur_sum += dur_s
            valid_speeds.append(out / dur_s)

    valid_speeds.sort()
    speed_samples = len(valid_speeds)
    record_count = len(records)
    speed_coverage = (speed_samples / record_count * 100.0) if record_count > 0 else 0.0
    weighted_speed = (valid_out_sum / valid_dur_sum) if valid_dur_sum > 0 else 0.0
    p50_speed = percentile_linear(valid_speeds, 0.50)
    p90_speed = percentile_linear(valid_speeds, 0.90)

    models_list = payload["models"]
    unknown_set = {UNKNOWN_MODEL, LEGACY_UNRECORDED_MODEL, "unknown"}
    unknown_records = sum(
        1
        for r in records
        if 0 <= r[REC_MODEL] < len(models_list) and models_list[r[REC_MODEL]] in unknown_set
    )

    top_models = [
        {
            "model": name,
            "input": vals[0],
            "cache_read": vals[1],
            "output": vals[2],
            "total": vals[3],
            "requests": vals[4],
        }
        for name, vals in sorted(model_stats.items(), key=lambda kv: (-kv[1][3], kv[0]))[:5]
    ]

    return {
        "generated_at": payload["generated_at"],
        "root": payload["root"],
        "conversations": len(payload["conversations"]),
        "records": record_count,
        "models": len(models_list),
        "unknown_records": unknown_records,
        "input": total_in,
        "cache_read": total_cache,
        "output": total_out,
        "total": total_all,
        "speed_samples": speed_samples,
        "speed_coverage": round(speed_coverage, 2),
        "weighted_speed": round(weighted_speed, 2),
        "p50_speed": round(p50_speed, 2),
        "p90_speed": round(p90_speed, 2),
        "top_models": top_models,
        "cache_hits": cache_hits,
        "cache_misses": cache_misses,
        "elapsed_ms": elapsed_ms,
        "unchanged": unchanged,
    }


def _escape_json_for_js(json_str: str) -> str:
    """Escape </ and JS line separators so embedded JSON is safe inside <script> / .js."""
    return (
        json_str.replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def write_outputs(
    out_dir: Path,
    payload: dict[str, Any],
    *,
    json_str: str | None = None,
) -> tuple[Path, Path]:
    """Write compact UTF-8 (no BOM) data.json and data.js atomically with fsync to out_dir."""
    out_dir.mkdir(parents=True, exist_ok=True)
    serialized = (
        json_str
        if json_str is not None
        else json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    )
    js_json_str = _escape_json_for_js(serialized)

    json_path = out_dir / "data.json"
    js_path = out_dir / "data.js"

    suffix = f".{os.getpid()}.{threading.get_ident()}.tmp"
    tmp_json = out_dir / f"data.json{suffix}"
    tmp_js = out_dir / f"data.js{suffix}"

    try:
        with open(tmp_json, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(serialized)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        with open(tmp_js, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(f"window.AGY_TOKEN_DATA = {js_json_str};")
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass

        _replace_with_retry(tmp_json, json_path)
        _replace_with_retry(tmp_js, js_path)
    finally:
        for tmp_path in (tmp_json, tmp_js):
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass

    return js_path, json_path


def print_summary(stats: dict[str, Any], js_path: Path, json_path: Path) -> None:
    """Print collection totals, cache metrics, speed stats, and top 5 models by total tokens."""
    if sys.stdout is None:
        return
    total_all = stats["total"]
    unchanged_note = "，无变更跳过重写" if stats.get("unchanged") else ""
    print(f"数据源根目录: {stats['root']}")
    print(f"会话数: {stats['conversations']}")
    print(f"记录数: {stats['records']}")
    print(f"未记录/未知模型记录数: {stats['unknown_records']}")
    print(
        f"增量缓存: 命中 {stats['cache_hits']} / 未命中 {stats['cache_misses']} "
        f"(总耗时 {stats['elapsed_ms']} ms{unchanged_note})"
    )
    print(f"input 合计: {stats['input']:,}")
    print(f"cache_read 合计: {stats['cache_read']:,}")
    print(f"output 合计: {stats['output']:,}")
    print(f"total 合计: {total_all:,}")
    print(
        f"速度有效样本: {stats['speed_samples']:,} / {stats['records']:,} "
        f"({stats['speed_coverage']:.2f}%)"
    )
    print(f"加权平均速度: {stats['weighted_speed']:.2f} tok/s")
    print(f"P50 速度: {stats['p50_speed']:.2f} tok/s")
    print(f"P90 速度: {stats['p90_speed']:.2f} tok/s")
    print("按 total token 排名前 5 的模型:")

    top_models = stats["top_models"]
    if not top_models:
        print("  (无有效模型记录)")
    else:
        for rank, item in enumerate(top_models, start=1):
            share = (item["total"] / total_all * 100.0) if total_all > 0 else 0.0
            print(
                f"  {rank}. {item['model']}: total={item['total']:,} ({share:.2f}%), "
                f"input={item['input']:,}, cache_read={item['cache_read']:,}, "
                f"output={item['output']:,}, requests={item['requests']:,}"
            )

    db_path_str = stats.get("db_path")
    has_offline = bool(stats.get("write_offline", True))
    if stats.get("unchanged"):
        if not has_offline and db_path_str:
            print(f"数据无变化，保留现有: {db_path_str}")
        elif db_path_str:
            print(f"数据无变化，保留现有: {js_path} / {json_path} / {db_path_str}")
        else:
            print(f"数据无变化，保留现有: {js_path} / {json_path}")
    else:
        if has_offline:
            print(f"已写出: {js_path}")
            print(f"已写出: {json_path}")
        if db_path_str:
            print(f"已写出: {db_path_str}")
