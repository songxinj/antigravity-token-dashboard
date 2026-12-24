"""O(M+C) summary statistics calculators and CLI summary printer."""

from __future__ import annotations

import math
import sqlite3
import sys
from pathlib import Path
from typing import Any

from collector.core.constants import (
    LEGACY_UNRECORDED_MODEL,
    REC_CACHE,
    REC_DUR,
    REC_INP,
    REC_MODEL,
    REC_OUT,
    UNKNOWN_MODEL,
)
from collector.core.records import ModelTotals, safe_print
from collector.core.sqlite_io import close_sqlite_quietly, connect_dashboard_ro_with_retry

_UNKNOWN_MODEL_SET = frozenset({UNKNOWN_MODEL, LEGACY_UNRECORDED_MODEL, "unknown"})


def percentile_linear(sorted_values: list[float], p: float) -> float:
    """Compute percentile with linear interpolation on a sorted list."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = (len(sorted_values) - 1) * p
    low, high = math.floor(pos), math.ceil(pos)
    if low == high:
        return sorted_values[low]
    return sorted_values[low] * (high - pos) + sorted_values[high] * (pos - low)


def _format_summary_dict(
    *,
    generated_at: str,
    root: str,
    conv_count: int,
    record_count: int,
    model_count: int,
    unknown_records: int,
    totals: tuple[int, int, int, int],
    speed_samples: int,
    weighted_speed: float,
    p50_speed: float,
    p90_speed: float,
    model_stats: dict[str, Any],
    cache_hits: int,
    cache_misses: int,
    elapsed_ms: int,
    unchanged: bool,
) -> dict[str, Any]:
    speed_coverage = (speed_samples / record_count * 100.0) if record_count > 0 else 0.0
    top_models = [
        {"model": n, "input": v[0], "cache_read": v[1], "output": v[2], "total": v[3], "requests": v[4]}
        for n, v in sorted(model_stats.items(), key=lambda kv: (-kv[1][3], kv[0]))[:5]
    ]
    return {
        "generated_at": generated_at, "root": root, "conversations": conv_count,
        "records": record_count, "models": model_count, "unknown_records": unknown_records,
        "input": totals[0], "cache_read": totals[1], "output": totals[2], "total": totals[3],
        "speed_samples": speed_samples, "speed_coverage": round(speed_coverage, 2),
        "weighted_speed": round(weighted_speed, 2), "p50_speed": round(p50_speed, 2),
        "p90_speed": round(p90_speed, 2), "top_models": top_models,
        "cache_hits": cache_hits, "cache_misses": cache_misses,
        "elapsed_ms": elapsed_ms, "unchanged": unchanged,
    }


def _extract_token_totals(
    records: list[Any],
    models_list: list[str],
    model_stats: dict[str, Any],
) -> tuple[int, int, int, int]:
    if model_stats:
        t_in = sum(v[0] for v in model_stats.values())
        t_cch = sum(v[1] for v in model_stats.values())
        t_out = sum(v[2] for v in model_stats.values())
        unk = sum(v[4] for n, v in model_stats.items() if n in _UNKNOWN_MODEL_SET)
        return t_in, t_cch, t_out, unk
    t_in = sum(r[REC_INP] for r in records)
    t_cch = sum(r[REC_CACHE] for r in records)
    t_out = sum(r[REC_OUT] for r in records)
    unk = sum(1 for r in records if 0 <= r[REC_MODEL] < len(models_list) and models_list[r[REC_MODEL]] in _UNKNOWN_MODEL_SET)
    return t_in, t_cch, t_out, unk


def compute_summary_stats(
    payload: dict[str, Any],
    model_stats: dict[str, ModelTotals | tuple[int, int, int, int, int]],
    *,
    cache_hits: int = 0,
    cache_misses: int = 0,
    elapsed_ms: int = 0,
    unchanged: bool = False,
    include_percentiles: bool = True,
) -> dict[str, Any]:
    """Compute overall token, speed, and cache statistics without redundant full record scans."""
    records = payload["records"]
    models_list = payload["models"]
    t_in, t_cch, t_out, unk = _extract_token_totals(records, models_list, model_stats)

    valid_speeds: list[float] = []
    valid_out = spd_samples = 0
    valid_dur = 0.0
    for rec in records:
        dur_s = rec[REC_DUR]
        if dur_s > 0:
            out = rec[REC_OUT]
            valid_out += out
            valid_dur += dur_s
            spd_samples += 1
            if include_percentiles:
                valid_speeds.append(out / dur_s)
    if include_percentiles:
        valid_speeds.sort()
    return _format_summary_dict(
        generated_at=payload["generated_at"], root=payload["root"],
        conv_count=len(payload["conversations"]), record_count=len(records),
        model_count=len(models_list), unknown_records=unk,
        totals=(t_in, t_cch, t_out, t_in + t_cch + t_out),
        speed_samples=spd_samples, weighted_speed=(valid_out / valid_dur) if valid_dur > 0 else 0.0,
        p50_speed=percentile_linear(valid_speeds, 0.50) if include_percentiles else 0.0,
        p90_speed=percentile_linear(valid_speeds, 0.90) if include_percentiles else 0.0,
        model_stats=model_stats, cache_hits=cache_hits, cache_misses=cache_misses,
        elapsed_ms=elapsed_ms, unchanged=unchanged,
    )


def read_speed_percentiles_from_sqlite(db_path: Path) -> tuple[float, float]:
    """Query `(p50, p90)` tok/s percentiles on demand from `dashboard.sqlite` for verbose CLI output."""
    if not db_path.is_file():
        return 0.0, 0.0
    conn: sqlite3.Connection | None = None
    try:
        conn = connect_dashboard_ro_with_retry(db_path)
        spds = [float(r[0]) for r in conn.execute("SELECT CAST(output_tokens AS REAL) / dur_s FROM records WHERE dur_s > 0").fetchall()]
        spds.sort()
        return percentile_linear(spds, 0.50), percentile_linear(spds, 0.90)
    except (sqlite3.Error, OSError):
        return 0.0, 0.0
    finally:
        close_sqlite_quietly(conn)


def compute_summary_stats_from_summaries(
    *,
    generated_at: str,
    root: str,
    conv_dicts: list[dict[str, Any]],
    summaries_by_id: dict[str, Any],
    model_stats: dict[str, ModelTotals | list[int]],
    db_path: Path | None = None,
    cache_hits: int = 0,
    cache_misses: int = 0,
    elapsed_ms: int = 0,
    include_percentiles: bool = False,
) -> dict[str, Any]:
    """Compute summary stats in O(M + C) without hydrating historical records."""
    t_in = sum(v[0] for v in model_stats.values())
    t_cch = sum(v[1] for v in model_stats.values())
    t_out = sum(v[2] for v in model_stats.values())
    rec_cnt = sum(v[4] for v in model_stats.values())
    unk = sum(v[4] for n, v in model_stats.items() if n in _UNKNOWN_MODEL_SET)
    all_models = set(model_stats.keys())
    spd_samples = v_out = 0
    v_dur = 0.0
    for cv in conv_dicts:
        sm = summaries_by_id.get(str(cv.get("id") or ""))
        if sm is None:
            continue
        spd_samples += sm.speed_samples
        v_out += sm.valid_out_sum
        v_dur += sm.valid_dur_sum
        all_models.update(sm.extra_tool_models)

    p50, p90 = read_speed_percentiles_from_sqlite(db_path) if (include_percentiles and db_path is not None and spd_samples > 0) else (0.0, 0.0)
    return _format_summary_dict(
        generated_at=generated_at, root=root, conv_count=len(conv_dicts),
        record_count=rec_cnt, model_count=len(all_models), unknown_records=unk,
        totals=(t_in, t_cch, t_out, t_in + t_cch + t_out),
        speed_samples=spd_samples, weighted_speed=(v_out / v_dur) if v_dur > 0 else 0.0,
        p50_speed=p50, p90_speed=p90, model_stats=model_stats,
        cache_hits=cache_hits, cache_misses=cache_misses, elapsed_ms=elapsed_ms, unchanged=False,
    )


def print_summary(stats: dict[str, Any], db_path: Path | None = None) -> None:
    """Print collection totals, cache metrics, speed stats, and top 5 models by total tokens."""
    if sys.stdout is None:
        return
    total_all = stats["total"]
    note = "，无变更跳过重写" if stats.get("unchanged") else ""
    safe_print(f"数据源根目录: {stats['root']}\n会话数: {stats['conversations']}\n记录数: {stats['records']}\n未记录/未知模型记录数: {stats['unknown_records']}")
    safe_print(f"增量缓存: 命中 {stats['cache_hits']} / 未命中 {stats['cache_misses']} (总耗时 {stats['elapsed_ms']} ms{note})")
    safe_print(f"input 合计: {stats['input']:,}\ncache_read 合计: {stats['cache_read']:,}\noutput 合计: {stats['output']:,}\ntotal 合计: {total_all:,}")
    safe_print(f"速度有效样本: {stats['speed_samples']:,} / {stats['records']:,} ({stats['speed_coverage']:.2f}%)")
    safe_print(f"加权平均速度: {stats['weighted_speed']:.2f} tok/s\nP50 速度: {stats['p50_speed']:.2f} tok/s\nP90 速度: {stats['p90_speed']:.2f} tok/s\n按 total token 排名前 5 的模型:")
    top_models = stats["top_models"]
    if not top_models:
        safe_print("  (无有效模型记录)")
    else:
        for rank, it in enumerate(top_models, start=1):
            share = (it["total"] / total_all * 100.0) if total_all > 0 else 0.0
            safe_print(f"  {rank}. {it['model']}: total={it['total']:,} ({share:.2f}%), input={it['input']:,}, cache_read={it['cache_read']:,}, output={it['output']:,}, requests={it['requests']:,}")
    target_db = stats.get("db_path") or (str(db_path) if db_path is not None else "")
    if stats.get("unchanged"):
        if target_db:
            safe_print(f"数据无变化，保留现有: {target_db}")
        return
    if target_db:
        safe_print(f"已写出: {target_db}")
