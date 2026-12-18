"""Lazy single-conversation detail drawer SQLite query & subagent rollup aggregation."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from collector.db import connect_dashboard_ro_with_retry
from collector.models import NO_WORKSPACE_LABEL
from collector.query_common import (
    QueryParams,
    _build_record_where,
    _calc_percentile,
    _format_short_md_hm,
    _get_zoneinfo,
    _read_meta_dict,
    _resolve_time_bounds,
)
from collector.query_tools import query_detail_tools


def _ctx_pct(cur_ctx: int, ctx_limit: int, just_compacted: bool, has_regular: bool) -> float | None:
    if just_compacted or not has_regular or ctx_limit <= 0:
        return None
    return (cur_ctx / ctx_limit) * 100.0


def _max_ctx_pct(peak_ctx: int, all_peak_ctx: int, ctx_limit: int) -> float | None:
    if ctx_limit <= 0:
        return None
    pk = max(peak_ctx, all_peak_ctx)
    return (pk / ctx_limit) * 100.0 if pk > 0 else None


def _build_detail_subagents(
    desc_rows: list[tuple[Any, ...]],
    per_sub: dict[int, dict[str, Any]],
    model_names: dict[int, str],
    total_tok: int,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for dr in desc_rows:
        s_idx = dr[0]
        sb = per_sub.get(s_idx)
        if sb is None:
            continue
        best_m_idx = -1
        best_m_tot = -1
        for m_k, m_v in sb["models"].items():
            if m_v > best_m_tot or (m_v == best_m_tot and (best_m_idx < 0 or m_k < best_m_idx)):
                best_m_tot = m_v
                best_m_idx = m_k
        s_cur = int(dr[5])
        s_peak = int(dr[6])
        s_lim = int(dr[7])
        s_comp = int(dr[8])
        s_just = bool(dr[9])
        s_comp_tok = int(dr[10])
        s_hreg = bool(dr[11])
        s_all_peak = int(dr[12])
        out.append(
            {
                "conv_idx": s_idx,
                "id": dr[1],
                "title": dr[2] or "(未命名子代理)",
                "agent": dr[3] or "",
                "depth": dr[4],
                "main_model_idx": best_m_idx,
                "main_model": model_names.get(best_m_idx, "unknown") if best_m_idx >= 0 else "unknown",
                "requests": sb["requests"],
                "input": sb["input"],
                "cache_read": sb["cache_read"],
                "output": sb["output"],
                "total": sb["total"],
                "share": (sb["total"] / total_tok) if total_tok > 0 else 0.0,
                "cur_ctx": s_cur,
                "peak_ctx": s_peak,
                "all_peak_ctx": s_all_peak,
                "has_regular": s_hreg,
                "ctx_limit": s_lim,
                "ctx_pct": _ctx_pct(s_cur, s_lim, s_just, s_hreg),
                "max_ctx_pct": _max_ctx_pct(s_peak, s_all_peak, s_lim),
                "compactions": s_comp,
                "compaction_tokens": s_comp_tok,
                "just_compacted": s_just,
                "last_ts": sb["last_ts"],
            }
        )
    out.sort(key=lambda s: (-s["total"], s["conv_idx"]))
    return out


def _aggregate_detail_records(
    rec_rows: list[tuple[Any, ...]],
    c_idx: int,
    effective_rollup: bool,
    has_subs: bool,
    tz: int,
    tz_info: ZoneInfo | None = None,
) -> tuple[dict[str, Any], dict[int, list[int]], dict[int, dict[str, Any]], dict[str, Any]]:
    total_reqs = main_reqs = total_inp = total_cch = total_out = total_tok = main_tot = 0
    valid_out_sum = rec_min_ts = rec_max_ts = 0
    valid_dur_sum = 0.0
    speeds_list: list[float] = []
    per_model: dict[int, list[int]] = {}
    per_sub: dict[int, dict[str, Any]] = {}
    tl_labels: list[str] = []
    tl_tokens: list[int] = []
    tl_speeds: list[float | None] = []
    tl_durs: list[float] = []
    tl_kinds: list[int] = []

    for j, (_, ts, rc_idx, m_idx, inp, cch, out, dur, kind) in enumerate(rec_rows):
        tot = inp + cch + out
        total_reqs += 1
        total_inp += inp
        total_cch += cch
        total_out += out
        total_tok += tot
        if rec_min_ts == 0 or ts < rec_min_ts:
            rec_min_ts = ts
        if ts > rec_max_ts:
            rec_max_ts = ts

        if rc_idx == c_idx:
            main_reqs += 1
            main_tot += tot
        elif effective_rollup:
            sb = per_sub.get(rc_idx)
            if sb is None:
                sb = {"requests": 0, "input": 0, "cache_read": 0, "output": 0, "total": 0, "last_ts": ts, "models": {}}
                per_sub[rc_idx] = sb
            sb["requests"] += 1
            sb["input"] += inp
            sb["cache_read"] += cch
            sb["output"] += out
            sb["total"] += tot
            if ts > sb["last_ts"]:
                sb["last_ts"] = ts
            sb["models"][m_idx] = sb["models"].get(m_idx, 0) + tot

        pm = per_model.get(m_idx)
        if pm is None:
            per_model[m_idx] = [1, inp, cch, out, tot]
        else:
            pm[0] += 1
            pm[1] += inp
            pm[2] += cch
            pm[3] += out
            pm[4] += tot

        lbl = (
            f"#{j + 1} {_format_short_md_hm(ts, tz, tz_info)}"
            + (" · 子代理" if (has_subs and rc_idx != c_idx) else "")
        )
        tl_labels.append(lbl)
        tl_tokens.append(tot)
        tl_kinds.append(kind)
        if dur > 0.0:
            spd = out / dur
            speeds_list.append(spd)
            valid_out_sum += out
            valid_dur_sum += dur
            tl_speeds.append(spd)
            tl_durs.append(dur)
        else:
            tl_speeds.append(None)
            tl_durs.append(0.0)

    non_out = total_inp + total_cch
    speeds_list.sort()
    stats = {
        "requests": total_reqs,
        "main_requests": main_reqs,
        "sub_requests": total_reqs - main_reqs,
        "input": total_inp,
        "cache_read": total_cch,
        "output": total_out,
        "total": total_tok,
        "main_total": main_tot,
        "sub_total": total_tok - main_tot,
        "cache_rate": (total_cch / non_out) if non_out > 0 else 0.0,
        "weighted_speed": (valid_out_sum / valid_dur_sum) if valid_dur_sum > 0.0 else None,
        "p50_speed": _calc_percentile(speeds_list, 0.5),
        "speed_samples": len(speeds_list),
        "first_ts": rec_min_ts,
        "last_ts": rec_max_ts,
    }
    timeline = {
        "count": len(tl_tokens),
        "labels": tl_labels,
        "tokens": tl_tokens,
        "speeds": tl_speeds,
        "durations": tl_durs,
        "kinds": tl_kinds,
    }
    return stats, per_model, per_sub, timeline


def query_conversation_detail(
    db_path: Path,
    conv_id: str,
    params: QueryParams,
) -> dict[str, Any] | None:
    """Lazy-load a single conversation detail drawer (returns None when conv_id not found)."""
    if not conv_id:
        return None
    conn = connect_dashboard_ro_with_retry(db_path)
    try:
        data_version = _read_meta_dict(conn).get("data_version", "")
        conv_row = conn.execute(
            """
            SELECT
                idx, id, title, workspace, workspace_path, parent, agent,
                user_msgs, first_ts, last_ts, ctx_limit, compactions,
                is_subagent, root_idx, root_id, depth, descendant_count,
                cur_ctx, peak_ctx, just_compacted, compaction_tokens, sub_max_peak_ctx,
                orphan, parent_idx, has_regular, all_peak_ctx, total_user_msgs
            FROM conversations WHERE id = ?
            """,
            (conv_id,),
        ).fetchone()
        if conv_row is None:
            return None

        c_idx = conv_row[0]
        c_title = (conv_row[2] or "") or "(未命名会话)"
        c_ws_path = conv_row[4] or ""
        c_root_idx = conv_row[13]
        c_desc_count = conv_row[16]
        is_root = c_root_idx == c_idx
        rollup = params.rollup if params.rollup is not None else is_root
        effective_rollup = bool(rollup and is_root)
        has_subs = effective_rollup and c_desc_count > 0

        parent_title = ""
        if conv_row[23] >= 0:
            prow = conn.execute("SELECT title FROM conversations WHERE idx = ?", (conv_row[23],)).fetchone()
            if prow is not None:
                parent_title = (prow[0] or "") or "(未命名会话)"
        root_title = c_title
        if not is_root:
            rrow = conn.execute(
                "SELECT title, workspace_path FROM conversations WHERE idx = ?", (c_root_idx,)
            ).fetchone()
            if rrow is not None:
                root_title = (rrow[0] or "") or "(未命名会话)"
                if not c_ws_path and rrow[1]:
                    c_ws_path = rrow[1]

        model_names = {r[0]: r[1] for r in conn.execute("SELECT idx, name FROM models").fetchall()}
        desc_rows = (
            conn.execute(
                """
                SELECT idx, id, title, agent, depth, cur_ctx, peak_ctx, ctx_limit,
                       compactions, just_compacted, compaction_tokens, has_regular, all_peak_ctx, last_ts
                FROM conversations WHERE root_idx = ? AND idx != ? ORDER BY idx ASC
                """,
                (c_idx, c_idx),
            ).fetchall()
            if has_subs
            else []
        )

        bounds = _resolve_time_bounds(params)
        where_sql, bind, is_empty = _build_record_where(
            start_ts=bounds.start_ts,
            end_ts=bounds.end_ts,
            models=params.models,
            workspaces=params.workspaces,
            exclude_workspaces=params.exclude_workspaces,
        )
        scope_col = "root_idx" if effective_rollup else "conv_idx"
        rec_rows = (
            []
            if is_empty
            else conn.execute(
                f"SELECT seq, ts, conv_idx, model_idx, input_tokens, cache_read_tokens, "
                f"output_tokens, dur_s, kind FROM records WHERE {scope_col} = ? AND ({where_sql}) "
                f"ORDER BY ts ASC, seq ASC",
                [c_idx, *bind],
            ).fetchall()
        )

        tz_info = _get_zoneinfo(params.tz)
        stats, per_model, per_sub, timeline = _aggregate_detail_records(
            rec_rows, c_idx, effective_rollup, has_subs, params.tz_offset, tz_info
        )
        stats["user_msgs"] = conv_row[26] if effective_rollup else conv_row[7]

        sub_comp = sum(dr[8] for dr in desc_rows) if has_subs else 0
        sub_comp_tok = sum(dr[10] for dr in desc_rows) if has_subs else 0
        sub_max_ctx_pct: float | None = None
        if has_subs:
            for dr in desc_rows:
                s_pct = _ctx_pct(int(dr[5]), int(dr[7]), bool(dr[9]), bool(dr[11]))
                if s_pct is not None and (sub_max_ctx_pct is None or s_pct > sub_max_ctx_pct):
                    sub_max_ctx_pct = s_pct

        c_cur = int(conv_row[17])
        c_peak = int(conv_row[18])
        c_all_peak = int(conv_row[25])
        c_lim = int(conv_row[10])
        c_just = bool(conv_row[19])
        c_hreg = bool(conv_row[24])
        context = {
            "cur_ctx": c_cur,
            "peak_ctx": c_peak,
            "all_peak_ctx": c_all_peak,
            "has_regular": c_hreg,
            "ctx_limit": c_lim,
            "ctx_pct": _ctx_pct(c_cur, c_lim, c_just, c_hreg),
            "max_ctx_pct": _max_ctx_pct(c_peak, c_all_peak, c_lim),
            "just_compacted": c_just,
            "main_compactions": conv_row[11],
            "sub_compactions": sub_comp,
            "total_compactions": conv_row[11] + sub_comp,
            "compaction_tokens": conv_row[20] + sub_comp_tok,
            "sub_max_peak_ctx": conv_row[21] if has_subs else 0,
            "sub_max_ctx_pct": sub_max_ctx_pct,
        }

        models_out = sorted(
            [
                {
                    "model_idx": m_idx,
                    "name": model_names.get(m_idx, "unknown"),
                    "requests": vals[0],
                    "input": vals[1],
                    "cache_read": vals[2],
                    "output": vals[3],
                    "total": vals[4],
                }
                for m_idx, vals in per_model.items()
            ],
            key=lambda x: (-x["total"], -x["requests"], x["model_idx"]),
        )
        subagents_out = (
            _build_detail_subagents(desc_rows, per_sub, model_names, stats["total"]) if has_subs else []
        )
        tools_out = query_detail_tools(conn, scope_col, c_idx, where_sql, bind, is_empty=is_empty)

        return {
            "ok": True,
            "data_version": data_version,
            "rollup": effective_rollup,
            "conv": {
                "conv_idx": c_idx,
                "id": conv_id,
                "title": c_title,
                "workspace": conv_row[3] or NO_WORKSPACE_LABEL,
                "workspace_path": c_ws_path,
                "parent": conv_row[5] or "",
                "parent_title": parent_title,
                "agent": conv_row[6] or "",
                "user_msgs": conv_row[7],
                "first_ts": conv_row[8],
                "last_ts": conv_row[9],
                "is_subagent": bool(conv_row[12]),
                "is_orphan": bool(conv_row[22]),
                "root_idx": c_root_idx,
                "root_id": conv_row[14] or conv_id,
                "root_title": root_title,
                "depth": conv_row[15],
                "descendant_count": c_desc_count,
            },
            "stats": stats,
            "context": context,
            "models": models_out,
            "tools": tools_out,
            "subagents": subagents_out,
            "timeline": timeline,
        }
    finally:
        conn.close()
