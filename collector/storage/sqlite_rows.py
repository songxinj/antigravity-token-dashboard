"""SQLite table row builders (`conversations`, `models`, `workspaces`, `tools`, `tool_calls`, `meta`)."""

from __future__ import annotations

import math
from typing import Any, NamedTuple

from collector.core.constants import CONTEXT_COMPACTION_MODEL, MIN_VALID_EPOCH_SEC
from collector.core.records import is_valid_record_ts, max_valid_epoch_sec
from collector.storage.context_stats import (
    _MAX_SQLITE_INT64,
    _ConvContextState,
    _RecordAggState,
    _aggregate_records,
    _compute_conv_context_stats,
    _safe_sqlite_int,
    _sanitize_duration,
)
from collector.storage.tree import _build_conversation_tree, _resolve_root_workspaces


class DbPreparedData(NamedTuple):
    meta_rows: list[tuple[str, str]]
    model_rows: list[tuple[int, str, str, int, int]]
    workspace_rows: list[tuple[str, str, str, int, int, int]]
    conv_rows: list[tuple[Any, ...]]
    record_rows: list[tuple[int, int, int, int, int, str, int, int, int, float, int, float]]
    tool_rows: list[tuple[int, str, str, int, int, float]] = ()  # type: ignore[assignment]
    tool_call_rows: list[tuple[int, int, int, int, int, str, int, float, int, int, int, int]] = ()  # type: ignore[assignment]


def _resolve_last_sync_ms_str(payload: dict[str, Any], collect_elapsed_ms: int | None) -> str:
    val: Any = collect_elapsed_ms
    if val is None:
        summary = payload.get("summary")
        if isinstance(summary, dict):
            val = summary.get("collect_elapsed_ms")
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return ""
    if not math.isfinite(val) or val < 0:
        return ""
    return str(int(round(val)))


def _summarize_descendants(
    desc: list[int],
    convs_raw: list[dict[str, Any]],
    ctx_state: _ConvContextState,
    base_user_msgs: int,
    base_parts: list[str],
) -> tuple[int, int, str]:
    sub_max_pk = 0
    tot_u_msgs = base_user_msgs
    search_parts = list(base_parts)
    for d_idx in desc:
        sc = convs_raw[d_idx]
        sp = max(ctx_state.peak_ctx[d_idx], ctx_state.all_peak_ctx[d_idx])
        if sp > sub_max_pk:
            sub_max_pk = sp
        tot_u_msgs += _safe_sqlite_int(sc.get("user_msgs"))
        search_parts.append(str(sc.get("title") or ""))
        search_parts.append(str(sc.get("id") or ""))
        search_parts.append(str(sc.get("agent") or ""))
    return sub_max_pk, tot_u_msgs, "\n".join(search_parts).lower()


def _record_root_ws_count(ws_agg: dict[str, list[Any]], ws_name: str, ws_path: str) -> None:
    ws_entry = ws_agg.get(ws_name)
    if ws_entry is None:
        ws_agg[ws_name] = [ws_path, 0, 1, 0]
        return
    ws_entry[2] += 1
    if ws_path and ws_path > ws_entry[0]:
        ws_entry[0] = ws_path


def _build_conversation_rows(
    convs_raw: list[dict[str, Any]], *, tree: dict[str, Any], conv_ws: list[str],
    conv_ws_path: list[str], rec_state: _RecordAggState, ctx_state: _ConvContextState,
) -> tuple[list[tuple[Any, ...]], int, int]:
    """Build `conversations` table rows with pre-lowercased search text and root/subagent counts."""
    root_of, is_subagent, parent_idx = tree["root"], tree["is_subagent"], tree["parent_idx"]
    depth_of, orphan_of, descendants = tree["depth"], tree["orphan"], tree["descendants"]
    conv_rows: list[tuple[Any, ...]] = []
    main_convs = subagent_convs = 0
    for i, cv in enumerate(convs_raw):
        r_idx = root_of[i]
        if r_idx == i:
            main_convs += 1
            _record_root_ws_count(rec_state.ws_agg, conv_ws[i], conv_ws_path[i])
        else:
            subagent_convs += 1
        cid = str(cv.get("id") or f"conv-{i}")
        root_id = str(convs_raw[r_idx].get("id") or f"conv-{r_idx}")
        title, parent_id, agent = str(cv.get("title") or ""), str(cv.get("parent") or ""), str(cv.get("agent") or "")
        u_msgs = _safe_sqlite_int(cv.get("user_msgs"))
        f_ts = _safe_sqlite_int(cv.get("first_ts")) or rec_state.rec_first_ts[i]
        l_ts = _safe_sqlite_int(cv.get("last_ts")) or rec_state.rec_last_ts[i]
        desc = descendants[i]
        sub_max_pk, tot_u_msgs, search_text = _summarize_descendants(desc, convs_raw, ctx_state, u_msgs, [title, cid, conv_ws[i], agent])
        conv_rows.append((
            i, cid, cid.lower(), title, title.lower(), conv_ws[i], conv_ws[i].lower(),
            conv_ws_path[i], parent_id, agent, u_msgs, f_ts, l_ts,
            ctx_state.eff_ctx_limit[i], ctx_state.compactions[i], is_subagent[i], r_idx,
            root_id, depth_of[i], len(desc), ctx_state.cur_ctx[i], ctx_state.peak_ctx[i],
            ctx_state.just_compacted[i], min(rec_state.compaction_tokens[i], _MAX_SQLITE_INT64),
            min(sub_max_pk, _MAX_SQLITE_INT64), orphan_of[i], parent_idx[i],
            ctx_state.has_regular[i], ctx_state.all_peak_ctx[i],
            min(tot_u_msgs, _MAX_SQLITE_INT64), search_text, ctx_state.max_ctx_pct[i],
        ))
    return conv_rows, main_convs, subagent_convs


def _parse_slow_tool_call(
    tc: Any,
    *,
    n_convs: int,
    n_models: int,
    n_tools: int,
    valid_upper: int,
) -> tuple[int, int, int, int, float, int, int, int, int] | None:
    try:
        ts_f = float(tc[0])
        c_idx, m_idx, t_idx, status_val = int(tc[1]), int(tc[2]), int(tc[3]), int(tc[5])
    except (TypeError, ValueError, OverflowError):
        return None
    if not is_valid_record_ts(ts_f, max_ts=valid_upper):
        return None
    if c_idx < 0 or c_idx >= n_convs or m_idx < 0 or m_idx >= n_models or t_idx < 0 or t_idx >= n_tools:
        return None
    dur_v = _sanitize_duration(tc[4])
    st_code = status_val if 0 <= status_val <= 3 else 3
    tlen = len(tc)
    tc_inp = _safe_sqlite_int(tc[6]) if tlen >= 7 else 0
    tc_cch = _safe_sqlite_int(tc[7]) if tlen >= 8 else 0
    tc_out = _safe_sqlite_int(tc[8]) if tlen >= 9 else 0
    return int(ts_f), c_idx, m_idx, t_idx, dur_v, st_code, tc_inp, tc_cch, tc_out


def _aggregate_tool_calls(
    tool_calls_raw: list[Any], *, tools: list[str], n_convs: int, n_models: int,
    root_of: list[int], conv_ws: list[str], valid_upper: int,
) -> tuple[list[tuple[int, str, str, int, int, float]], list[tuple[int, int, int, int, int, str, int, float, int, int, int, int]]]:
    """Single-pass validation & aggregation of tool calls into `tools` and `tool_calls` rows."""
    n_tools, min_valid_ts, max_int64, isfinite = len(tools), MIN_VALID_EPOCH_SEC, _MAX_SQLITE_INT64, math.isfinite
    t_calls, t_toks, t_dur = [0] * n_tools, [0] * n_tools, [0.0] * n_tools
    tool_call_rows: list[tuple[int, int, int, int, int, str, int, float, int, int, int, int]] = []
    append_tc, tc_seq = tool_call_rows.append, 0
    # Hot path: inline exact `type(...) is int/float` checks for ~54k tool_calls on full builds.
    for tc in tool_calls_raw:
        if not isinstance(tc, (list, tuple)) or len(tc) < 6:
            continue
        t0, rc, rm, rt, vd, rs = tc[0], tc[1], tc[2], tc[3], tc[4], tc[5]
        if (
            len(tc) >= 9 and type(t0) is int and type(rc) is int and type(rm) is int and type(rt) is int
            and type(vd) in (int, float) and type(rs) is int
            and type(tc[6]) is int and type(tc[7]) is int and type(tc[8]) is int
        ):
            if t0 < min_valid_ts or t0 > valid_upper or not (0 <= rc < n_convs and 0 <= rm < n_models and 0 <= rt < n_tools):
                continue
            ts_i, c_idx, m_idx, t_idx = t0, rc, rm, rt
            dur_v = (
                (float(vd) if 0 < vd <= max_int64 else _sanitize_duration(vd))
                if type(vd) is int
                else (vd if (isfinite(vd) and vd > 0.0) else 0.0)
            )
            st_code = rs if 0 <= rs <= 3 else 3
            tc_inp = tc[6] if 0 <= tc[6] <= max_int64 else _safe_sqlite_int(tc[6])
            tc_cch = tc[7] if 0 <= tc[7] <= max_int64 else _safe_sqlite_int(tc[7])
            tc_out = tc[8] if 0 <= tc[8] <= max_int64 else _safe_sqlite_int(tc[8])
        else:
            parsed = _parse_slow_tool_call(tc, n_convs=n_convs, n_models=n_models, n_tools=n_tools, valid_upper=valid_upper)
            if parsed is None:
                continue
            ts_i, c_idx, m_idx, t_idx, dur_v, st_code, tc_inp, tc_cch, tc_out = parsed
        append_tc((tc_seq, ts_i, c_idx, root_of[c_idx], m_idx, conv_ws[c_idx], t_idx, dur_v, st_code, tc_inp, tc_cch, tc_out))
        t_calls[t_idx] += 1
        t_toks[t_idx] += tc_inp + tc_cch + tc_out
        t_dur[t_idx] += dur_v
        tc_seq += 1
    tool_rows = [(i, tools[i], tools[i].lower(), t_calls[i], min(t_toks[i], max_int64), round(t_dur[i], 2)) for i in range(n_tools)]
    return tool_rows, tool_call_rows


def _build_meta_rows(
    payload: dict[str, Any],
    *,
    schema_version: int,
    data_version: str,
    content_version: str | None,
    rec_state: _RecordAggState,
    n_convs: int,
    main_convs: int,
    subagent_convs: int,
    tc_count: int,
    collect_elapsed_ms: int | None,
) -> list[tuple[str, str]]:
    total_rows = len(rec_state.record_rows) + tc_count
    rows = [
        ("schema_version", str(schema_version)), ("data_version", data_version),
        ("generated_at", str(payload.get("generated_at") or "")), ("root", str(payload.get("root") or "")),
        ("min_ts", str(rec_state.min_ts) if rec_state.min_ts is not None else ""),
        ("max_ts", str(rec_state.max_ts) if rec_state.max_ts is not None else ""),
        ("total_convs", str(n_convs)), ("main_convs", str(main_convs)), ("subagent_convs", str(subagent_convs)),
        ("total_records", str(len(rec_state.record_rows))), ("total_tool_calls", str(tc_count)),
        ("last_sync_ms", _resolve_last_sync_ms_str(payload, collect_elapsed_ms)),
        ("analyze_row_count", str(total_rows)), ("pending_analyze_delta", "0"),
    ]
    if content_version:
        rows.append(("content_version", content_version))
    return rows


def prepare_sqlite_rows(
    payload: dict[str, Any],
    *,
    schema_version: int,
    data_version: str,
    max_valid_ts: int | None = None,
    collect_elapsed_ms: int | None = None,
    precomputed_tree: dict[str, Any] | None = None,
    content_version: str | None = None,
) -> DbPreparedData:
    """Aggregate payload records, context stats, pre-lowercased fields, and workspaces table rows."""
    models = [str(m or "unknown") for m in (payload.get("models") or [])]
    tools = [str(t or "unknown") for t in (payload.get("tools") or [])]
    convs_raw, records_raw, tool_calls_raw = payload.get("conversations") or [], payload.get("records") or [], payload.get("tool_calls") or []
    n_models, n_convs = len(models), len(convs_raw)
    cc_model_idx = models.index(CONTEXT_COMPACTION_MODEL) if CONTEXT_COMPACTION_MODEL in models else -1

    tree = precomputed_tree if precomputed_tree is not None else _build_conversation_tree(convs_raw)
    root_of: list[int] = tree["root"]
    conv_ws, conv_ws_path = _resolve_root_workspaces(convs_raw, root_of)
    valid_upper = max_valid_epoch_sec() if max_valid_ts is None else max_valid_ts

    rec_state = _aggregate_records(records_raw, n_convs=n_convs, n_models=n_models, cc_model_idx=cc_model_idx, root_of=root_of, conv_ws=conv_ws, valid_upper=valid_upper)
    ctx_state = _compute_conv_context_stats(convs_raw, rec_state, models)
    conv_rows, main_convs, subagent_convs = _build_conversation_rows(convs_raw, tree=tree, conv_ws=conv_ws, conv_ws_path=conv_ws_path, rec_state=rec_state, ctx_state=ctx_state)
    model_rows = [(i, models[i], models[i].lower(), min(rec_state.model_total_tokens[i], _MAX_SQLITE_INT64), rec_state.model_total_reqs[i]) for i in range(n_models)]
    workspace_rows = [(n, n.lower(), v[0], v[1], v[2], min(v[3], _MAX_SQLITE_INT64)) for n, v in sorted(rec_state.ws_agg.items(), key=lambda kv: (-kv[1][3], kv[0].lower()))]
    tool_rows, tool_call_rows = _aggregate_tool_calls(tool_calls_raw, tools=tools, n_convs=n_convs, n_models=n_models, root_of=root_of, conv_ws=conv_ws, valid_upper=valid_upper)
    meta_rows = _build_meta_rows(
        payload, schema_version=schema_version, data_version=data_version, content_version=content_version,
        rec_state=rec_state, n_convs=n_convs, main_convs=main_convs, subagent_convs=subagent_convs,
        tc_count=len(tool_call_rows), collect_elapsed_ms=collect_elapsed_ms,
    )
    return DbPreparedData(meta_rows, model_rows, workspace_rows, conv_rows, rec_state.record_rows, tool_rows, tool_call_rows)
