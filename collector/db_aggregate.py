"""In-memory conversation tree, D1/D2/D3/D7 context stats & workspace pre-aggregation for SQLite."""

from __future__ import annotations

import math
from typing import Any, NamedTuple

from collector.models import (
    CONTEXT_COMPACTION_MODEL,
    KIND_BROWSER_SUBAGENT,
    KIND_COMPACTION,
    KIND_REGULAR,
    MIN_VALID_EPOCH_SEC,
    NO_WORKSPACE_LABEL,
    is_valid_record_ts,
    max_valid_epoch_sec,
    safe_nonneg_int,
)

_MAX_SQLITE_INT64 = (1 << 63) - 1


class DbPreparedData(NamedTuple):
    meta_rows: list[tuple[str, str]]
    model_rows: list[tuple[int, str, str, int, int]]
    workspace_rows: list[tuple[str, str, str, int, int, int]]
    conv_rows: list[tuple[Any, ...]]
    record_rows: list[tuple[int, int, int, int, int, str, int, int, int, float, int]]
    tool_rows: list[tuple[int, str, str, int, int, float]] = ()  # type: ignore[assignment]
    tool_call_rows: list[tuple[int, int, int, int, int, str, int, float, int, int, int, int]] = ()  # type: ignore[assignment]


class _RecordAggState(NamedTuple):
    record_rows: list[tuple[int, int, int, int, int, str, int, int, int, float, int]]
    model_total_tokens: list[int]
    model_total_reqs: list[int]
    ws_agg: dict[str, list[Any]]
    latest_reg_ts: list[int]
    latest_reg_seq: list[int]
    latest_reg_ctx: list[int]
    reg_peak_ctx: list[int]
    latest_comp_ts: list[int]
    latest_comp_seq: list[int]
    comp_peak_ctx: list[int]
    cc_rec_count: list[int]
    compaction_tokens: list[int]
    rec_first_ts: list[int]
    rec_last_ts: list[int]
    min_ts: int | None
    max_ts: int | None


class _ConvContextState(NamedTuple):
    has_regular: list[int]
    just_compacted: list[int]
    cur_ctx: list[int]
    all_peak_ctx: list[int]
    peak_ctx: list[int]
    compactions: list[int]


def _safe_sqlite_int(val: Any) -> int:
    n = safe_nonneg_int(val)
    return n if n <= _MAX_SQLITE_INT64 else _MAX_SQLITE_INT64


def _sanitize_duration(raw_dur: Any) -> float:
    try:
        val = float(raw_dur)
    except (TypeError, ValueError):
        return 0.0
    return val if (math.isfinite(val) and val > 0.0) else 0.0


def _build_conversation_tree(conversations: list[dict[str, Any]]) -> dict[str, Any]:
    """Replicate assets/app/data-engine.js buildConversationTree with exact D3 & cycle rules."""
    n = len(conversations)
    id_by_id: dict[str, int] = {}
    for i, cv in enumerate(conversations):
        cid = str(cv.get("id") or "")
        if cid:
            id_by_id[cid] = i

    is_subagent = [0] * n
    parent_idx = [-1] * n
    orphan = [0] * n

    for i, cv in enumerate(conversations):
        parent_id = str(cv.get("parent") or "")
        agent = str(cv.get("agent") or "")
        user_msgs = safe_nonneg_int(cv.get("user_msgs"))
        # D3 guard: human @[Quote] conversations (no agent & user_msgs > 0) are never subagents
        if parent_id and (bool(agent) or user_msgs == 0):
            is_subagent[i] = 1
            p = id_by_id.get(parent_id, -1)
            if p != -1 and p != i:
                parent_idx[i] = p
            else:
                orphan[i] = 1

    root = [-1] * n
    depth = [0] * n
    stamp = [0] * n
    walk_id = 0

    s = 0
    while s < n:
        if root[s] != -1:
            s += 1
            continue
        walk_id += 1
        path: list[int] = []
        cur = s
        while cur != -1 and root[cur] == -1 and stamp[cur] != walk_id:
            stamp[cur] = walk_id
            path.append(cur)
            cur = parent_idx[cur]

        if cur != -1 and root[cur] == -1:
            parent_idx[cur] = -1
            orphan[cur] = 1
            continue

        last = len(path) - 1
        if cur == -1:
            root_i = path[last]
            root[root_i] = root_i
            depth[root_i] = 0
            last -= 1
            base_depth = 0
        else:
            root_i = root[cur]
            base_depth = depth[cur]

        for k in range(last, -1, -1):
            base_depth += 1
            root[path[k]] = root_i
            depth[path[k]] = base_depth

        s += 1

    descendants: list[list[int]] = [[] for _ in range(n)]
    for d in range(n):
        if root[d] != d:
            descendants[root[d]].append(d)

    return {
        "is_subagent": is_subagent,
        "parent_idx": parent_idx,
        "root": root,
        "depth": depth,
        "orphan": orphan,
        "descendants": descendants,
    }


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


def _resolve_root_workspaces(
    convs_raw: list[dict[str, Any]],
    root_of: list[int],
) -> tuple[list[str], list[str]]:
    """Inherit effective workspace & workspace_path from root conversation (matches JS state.convWs)."""
    n_convs = len(convs_raw)
    conv_ws: list[str] = [NO_WORKSPACE_LABEL] * n_convs
    conv_ws_path: list[str] = [""] * n_convs
    for i in range(n_convs):
        rc = convs_raw[root_of[i]]
        ws = str(rc.get("workspace") or "").strip()
        conv_ws[i] = ws if ws else NO_WORKSPACE_LABEL
        wp = str(rc.get("workspace_path") or "").strip()
        if not wp:
            wp = str(convs_raw[i].get("workspace_path") or "").strip()
        conv_ws_path[i] = wp
    return conv_ws, conv_ws_path


def _aggregate_records(
    records_raw: list[Any],
    *,
    n_convs: int,
    n_models: int,
    cc_model_idx: int,
    root_of: list[int],
    conv_ws: list[str],
    valid_upper: int,
) -> _RecordAggState:
    """Single-pass validation & aggregation of payload records into SQLite rows and context counters."""
    min_valid_ts = MIN_VALID_EPOCH_SEC
    max_int64 = _MAX_SQLITE_INT64
    isfinite = math.isfinite

    model_total_tokens = [0] * n_models
    model_total_reqs = [0] * n_models
    ws_agg: dict[str, list[Any]] = {}

    latest_reg_ts = [-1] * n_convs
    latest_reg_seq = [-1] * n_convs
    latest_reg_ctx = [0] * n_convs
    reg_peak_ctx = [0] * n_convs

    latest_comp_ts = [-1] * n_convs
    latest_comp_seq = [-1] * n_convs
    comp_peak_ctx = [0] * n_convs
    cc_rec_count = [0] * n_convs
    compaction_tokens = [0] * n_convs

    rec_first_ts = [0] * n_convs
    rec_last_ts = [0] * n_convs
    min_ts: int | None = None
    max_ts: int | None = None

    record_rows: list[tuple[int, int, int, int, int, str, int, int, int, float, int]] = []
    append_rec = record_rows.append
    seq = 0

    # Hot path: inline exact `type(...) is int/float` checks to avoid ~150k helper calls per sync.
    for rec in records_raw:
        if not isinstance(rec, (list, tuple)):
            continue
        rlen = len(rec)
        if rlen < 7:
            continue

        raw_ts = rec[0]
        if type(raw_ts) is int:
            if raw_ts < min_valid_ts or raw_ts > valid_upper:
                continue
            ts = raw_ts
        else:
            try:
                ts_f = float(raw_ts)
            except (TypeError, ValueError):
                continue
            if not is_valid_record_ts(ts_f, max_ts=valid_upper):
                continue
            ts = int(ts_f)

        raw_c, raw_m = rec[1], rec[2]
        if type(raw_c) is int and type(raw_m) is int:
            c_idx, m_idx = raw_c, raw_m
        else:
            try:
                c_idx, m_idx = int(raw_c), int(raw_m)
            except (TypeError, ValueError):
                continue
        if c_idx < 0 or c_idx >= n_convs or m_idx < 0 or m_idx >= n_models:
            continue

        v3, v4, v5, v6 = rec[3], rec[4], rec[5], rec[6]
        inp = (v3 if v3 <= max_int64 else max_int64) if (type(v3) is int and v3 >= 0) else _safe_sqlite_int(v3)
        cch = (v4 if v4 <= max_int64 else max_int64) if (type(v4) is int and v4 >= 0) else _safe_sqlite_int(v4)
        out = (v5 if v5 <= max_int64 else max_int64) if (type(v5) is int and v5 >= 0) else _safe_sqlite_int(v5)
        if type(v6) is float:
            dur = v6 if (isfinite(v6) and v6 > 0.0) else 0.0
        elif type(v6) is int:
            dur = float(v6) if v6 > 0 else 0.0
        else:
            dur = _sanitize_duration(v6)

        if rlen >= 8 and rec[7] is not None:
            v7 = rec[7]
            if type(v7) is int:
                raw_kind = v7
            else:
                try:
                    raw_kind = int(v7)
                except (TypeError, ValueError):
                    raw_kind = KIND_REGULAR
            kind = raw_kind if (raw_kind == KIND_COMPACTION or raw_kind == KIND_BROWSER_SUBAGENT) else KIND_REGULAR
        else:
            kind = KIND_COMPACTION if (cc_model_idx >= 0 and m_idx == cc_model_idx) else KIND_REGULAR

        r_idx = root_of[c_idx]
        ws = conv_ws[c_idx]
        tot = inp + cch + out
        append_rec((seq, ts, c_idx, r_idx, m_idx, ws, inp, cch, out, dur, kind))

        if min_ts is None or ts < min_ts:
            min_ts = ts
        if max_ts is None or ts > max_ts:
            max_ts = ts
        if rec_first_ts[c_idx] == 0 or ts < rec_first_ts[c_idx]:
            rec_first_ts[c_idx] = ts
        if ts > rec_last_ts[c_idx]:
            rec_last_ts[c_idx] = ts

        model_total_tokens[m_idx] += tot
        model_total_reqs[m_idx] += 1
        ws_entry = ws_agg.get(ws)
        if ws_entry is None:
            ws_agg[ws] = ["", 1, 0, tot]
        else:
            ws_entry[1] += 1
            ws_entry[3] += tot

        prompt_ctx = inp + cch
        if kind == KIND_COMPACTION:
            cc_rec_count[c_idx] += 1
            compaction_tokens[c_idx] += tot
            if prompt_ctx > comp_peak_ctx[c_idx]:
                comp_peak_ctx[c_idx] = prompt_ctx
            if ts > latest_comp_ts[c_idx] or (ts == latest_comp_ts[c_idx] and seq > latest_comp_seq[c_idx]):
                latest_comp_ts[c_idx] = ts
                latest_comp_seq[c_idx] = seq
        elif kind != KIND_BROWSER_SUBAGENT:
            if prompt_ctx > reg_peak_ctx[c_idx]:
                reg_peak_ctx[c_idx] = prompt_ctx
            if ts > latest_reg_ts[c_idx] or (ts == latest_reg_ts[c_idx] and seq > latest_reg_seq[c_idx]):
                latest_reg_ts[c_idx] = ts
                latest_reg_seq[c_idx] = seq
                latest_reg_ctx[c_idx] = prompt_ctx
        seq += 1

    return _RecordAggState(
        record_rows=record_rows,
        model_total_tokens=model_total_tokens,
        model_total_reqs=model_total_reqs,
        ws_agg=ws_agg,
        latest_reg_ts=latest_reg_ts,
        latest_reg_seq=latest_reg_seq,
        latest_reg_ctx=latest_reg_ctx,
        reg_peak_ctx=reg_peak_ctx,
        latest_comp_ts=latest_comp_ts,
        latest_comp_seq=latest_comp_seq,
        comp_peak_ctx=comp_peak_ctx,
        cc_rec_count=cc_rec_count,
        compaction_tokens=compaction_tokens,
        rec_first_ts=rec_first_ts,
        rec_last_ts=rec_last_ts,
        min_ts=min_ts,
        max_ts=max_ts,
    )


def _compute_conv_context_stats(
    convs_raw: list[dict[str, Any]],
    rec_state: _RecordAggState,
) -> _ConvContextState:
    """Compute D1/D2/D7 context occupancy, peaks, and compaction counts per conversation."""
    n_convs = len(convs_raw)
    has_regular = [0] * n_convs
    just_compacted = [0] * n_convs
    cur_ctx = [0] * n_convs
    all_peak_ctx = [0] * n_convs
    peak_ctx = [0] * n_convs
    compactions = [0] * n_convs

    for i, cv in enumerate(convs_raw):
        h_reg = 1 if rec_state.latest_reg_seq[i] >= 0 else 0
        has_regular[i] = h_reg
        j_comp = 1 if (
            rec_state.latest_comp_seq[i] >= 0
            and (
                h_reg == 0
                or rec_state.latest_comp_ts[i] > rec_state.latest_reg_ts[i]
                or (
                    rec_state.latest_comp_ts[i] == rec_state.latest_reg_ts[i]
                    and rec_state.latest_comp_seq[i] > rec_state.latest_reg_seq[i]
                )
            )
        ) else 0
        just_compacted[i] = j_comp
        cur_ctx[i] = min(rec_state.latest_reg_ctx[i], _MAX_SQLITE_INT64) if (j_comp == 0 and h_reg == 1) else 0
        ap = min(max(rec_state.reg_peak_ctx[i], rec_state.comp_peak_ctx[i]), _MAX_SQLITE_INT64)
        all_peak_ctx[i] = ap
        peak_ctx[i] = min(rec_state.reg_peak_ctx[i], _MAX_SQLITE_INT64) if rec_state.reg_peak_ctx[i] > 0 else ap
        raw_comp = _safe_sqlite_int(cv.get("compactions"))
        compactions[i] = max(raw_comp, rec_state.cc_rec_count[i])

    return _ConvContextState(
        has_regular=has_regular,
        just_compacted=just_compacted,
        cur_ctx=cur_ctx,
        all_peak_ctx=all_peak_ctx,
        peak_ctx=peak_ctx,
        compactions=compactions,
    )


def _build_conversation_rows(
    convs_raw: list[dict[str, Any]],
    *,
    tree: dict[str, Any],
    conv_ws: list[str],
    conv_ws_path: list[str],
    rec_state: _RecordAggState,
    ctx_state: _ConvContextState,
) -> tuple[list[tuple[Any, ...]], int, int]:
    """Build `conversations` table rows with pre-lowercased search text and root/subagent counts."""
    root_of: list[int] = tree["root"]
    is_subagent: list[int] = tree["is_subagent"]
    parent_idx: list[int] = tree["parent_idx"]
    depth_of: list[int] = tree["depth"]
    orphan_of: list[int] = tree["orphan"]
    descendants: list[list[int]] = tree["descendants"]

    conv_rows: list[tuple[Any, ...]] = []
    main_convs = 0
    subagent_convs = 0

    for i, cv in enumerate(convs_raw):
        r_idx = root_of[i]
        if r_idx == i:
            main_convs += 1
            ws_name = conv_ws[i]
            ws_entry = rec_state.ws_agg.get(ws_name)
            if ws_entry is None:
                rec_state.ws_agg[ws_name] = [conv_ws_path[i], 0, 1, 0]
            else:
                ws_entry[2] += 1
                if conv_ws_path[i] and conv_ws_path[i] > ws_entry[0]:
                    ws_entry[0] = conv_ws_path[i]
        else:
            subagent_convs += 1

        cid = str(cv.get("id") or f"conv-{i}")
        root_id = str(convs_raw[r_idx].get("id") or f"conv-{r_idx}")
        title = str(cv.get("title") or "")
        parent_id = str(cv.get("parent") or "")
        agent = str(cv.get("agent") or "")
        u_msgs = _safe_sqlite_int(cv.get("user_msgs"))
        f_ts = _safe_sqlite_int(cv.get("first_ts")) or rec_state.rec_first_ts[i]
        l_ts = _safe_sqlite_int(cv.get("last_ts")) or rec_state.rec_last_ts[i]
        c_limit = _safe_sqlite_int(cv.get("ctx_limit"))

        desc = descendants[i]
        sub_max_pk = 0
        tot_u_msgs = u_msgs
        search_parts = [title, cid, conv_ws[i], agent]
        for d_idx in desc:
            sc = convs_raw[d_idx]
            sp = max(ctx_state.peak_ctx[d_idx], ctx_state.all_peak_ctx[d_idx])
            if sp > sub_max_pk:
                sub_max_pk = sp
            tot_u_msgs += _safe_sqlite_int(sc.get("user_msgs"))
            search_parts.append(str(sc.get("title") or ""))
            search_parts.append(str(sc.get("id") or ""))
            search_parts.append(str(sc.get("agent") or ""))

        conv_rows.append(
            (
                i,
                cid,
                cid.lower(),
                title,
                title.lower(),
                conv_ws[i],
                conv_ws[i].lower(),
                conv_ws_path[i],
                parent_id,
                agent,
                u_msgs,
                f_ts,
                l_ts,
                c_limit,
                ctx_state.compactions[i],
                is_subagent[i],
                r_idx,
                root_id,
                depth_of[i],
                len(desc),
                ctx_state.cur_ctx[i],
                ctx_state.peak_ctx[i],
                ctx_state.just_compacted[i],
                min(rec_state.compaction_tokens[i], _MAX_SQLITE_INT64),
                min(sub_max_pk, _MAX_SQLITE_INT64),
                orphan_of[i],
                parent_idx[i],
                ctx_state.has_regular[i],
                ctx_state.all_peak_ctx[i],
                min(tot_u_msgs, _MAX_SQLITE_INT64),
                "\n".join(search_parts).lower(),
            )
        )
    return conv_rows, main_convs, subagent_convs


def _aggregate_tool_calls(
    tool_calls_raw: list[Any],
    *,
    tools: list[str],
    n_convs: int,
    n_models: int,
    root_of: list[int],
    conv_ws: list[str],
    valid_upper: int,
) -> tuple[
    list[tuple[int, str, str, int, int, float]],
    list[tuple[int, int, int, int, int, str, int, float, int, int, int, int]],
]:
    """Single-pass validation & aggregation of tool calls into `tools` and `tool_calls` rows."""
    n_tools = len(tools)
    min_valid_ts = MIN_VALID_EPOCH_SEC
    max_int64 = _MAX_SQLITE_INT64
    isfinite = math.isfinite

    tool_total_calls = [0] * n_tools
    tool_total_tokens = [0] * n_tools
    tool_total_dur = [0.0] * n_tools
    tool_call_rows: list[tuple[int, int, int, int, int, str, int, float, int, int, int, int]] = []
    append_tc = tool_call_rows.append
    tc_seq = 0

    # Hot path: inline exact `type(...) is int/float` checks for ~35k+ tool_calls per sync.
    for tc in tool_calls_raw:
        if not isinstance(tc, (list, tuple)):
            continue
        tlen = len(tc)
        if tlen < 6:
            continue

        raw_ts = tc[0]
        if type(raw_ts) is int:
            if raw_ts < min_valid_ts or raw_ts > valid_upper:
                continue
            ts_i = raw_ts
        else:
            try:
                ts_f = float(raw_ts)
            except (TypeError, ValueError):
                continue
            if not is_valid_record_ts(ts_f, max_ts=valid_upper):
                continue
            ts_i = int(ts_f)

        rc, rm, rt, rs = tc[1], tc[2], tc[3], tc[5]
        if type(rc) is int and type(rm) is int and type(rt) is int and type(rs) is int:
            c_idx, m_idx, t_idx, status_val = rc, rm, rt, rs
        else:
            try:
                c_idx, m_idx, t_idx, status_val = int(rc), int(rm), int(rt), int(rs)
            except (TypeError, ValueError):
                continue
        if c_idx < 0 or c_idx >= n_convs or m_idx < 0 or m_idx >= n_models or t_idx < 0 or t_idx >= n_tools:
            continue

        vd = tc[4]
        if type(vd) is float:
            dur_v = vd if (isfinite(vd) and vd > 0.0) else 0.0
        elif type(vd) is int:
            dur_v = float(vd) if vd > 0 else 0.0
        else:
            dur_v = _sanitize_duration(vd)

        st_code = status_val if 0 <= status_val <= 3 else 3
        if tlen >= 9:
            v6, v7, v8 = tc[6], tc[7], tc[8]
            tc_inp = (v6 if v6 <= max_int64 else max_int64) if (type(v6) is int and v6 >= 0) else _safe_sqlite_int(v6)
            tc_cch = (v7 if v7 <= max_int64 else max_int64) if (type(v7) is int and v7 >= 0) else _safe_sqlite_int(v7)
            tc_out = (v8 if v8 <= max_int64 else max_int64) if (type(v8) is int and v8 >= 0) else _safe_sqlite_int(v8)
        else:
            tc_inp = _safe_sqlite_int(tc[6]) if tlen >= 7 else 0
            tc_cch = _safe_sqlite_int(tc[7]) if tlen >= 8 else 0
            tc_out = 0

        append_tc((tc_seq, ts_i, c_idx, root_of[c_idx], m_idx, conv_ws[c_idx], t_idx, dur_v, st_code, tc_inp, tc_cch, tc_out))
        tool_total_calls[t_idx] += 1
        tool_total_tokens[t_idx] += tc_inp + tc_cch + tc_out
        tool_total_dur[t_idx] += dur_v
        tc_seq += 1

    tool_rows = [
        (i, tools[i], tools[i].lower(), tool_total_calls[i], min(tool_total_tokens[i], max_int64), round(tool_total_dur[i], 2))
        for i in range(n_tools)
    ]
    return tool_rows, tool_call_rows


def prepare_sqlite_rows(
    payload: dict[str, Any],
    *,
    schema_version: int,
    data_version: str,
    max_valid_ts: int | None = None,
    collect_elapsed_ms: int | None = None,
) -> DbPreparedData:
    """Aggregate payload records, context stats, pre-lowercased fields, and workspaces table rows."""
    models = [str(m or "unknown") for m in (payload.get("models") or [])]
    tools = [str(t or "unknown") for t in (payload.get("tools") or [])]
    convs_raw = payload.get("conversations") or []
    records_raw = payload.get("records") or []
    tool_calls_raw = payload.get("tool_calls") or []
    n_models = len(models)
    n_convs = len(convs_raw)
    try:
        cc_model_idx = models.index(CONTEXT_COMPACTION_MODEL)
    except ValueError:
        cc_model_idx = -1

    tree = _build_conversation_tree(convs_raw)
    root_of: list[int] = tree["root"]
    conv_ws, conv_ws_path = _resolve_root_workspaces(convs_raw, root_of)
    valid_upper = max_valid_epoch_sec() if max_valid_ts is None else max_valid_ts

    rec_state = _aggregate_records(
        records_raw,
        n_convs=n_convs,
        n_models=n_models,
        cc_model_idx=cc_model_idx,
        root_of=root_of,
        conv_ws=conv_ws,
        valid_upper=valid_upper,
    )
    ctx_state = _compute_conv_context_stats(convs_raw, rec_state)
    conv_rows, main_convs, subagent_convs = _build_conversation_rows(
        convs_raw,
        tree=tree,
        conv_ws=conv_ws,
        conv_ws_path=conv_ws_path,
        rec_state=rec_state,
        ctx_state=ctx_state,
    )
    model_rows = [
        (i, models[i], models[i].lower(), min(rec_state.model_total_tokens[i], _MAX_SQLITE_INT64), rec_state.model_total_reqs[i])
        for i in range(n_models)
    ]
    workspace_rows = [
        (name, name.lower(), vals[0], vals[1], vals[2], min(vals[3], _MAX_SQLITE_INT64))
        for name, vals in sorted(rec_state.ws_agg.items(), key=lambda kv: (-kv[1][3], kv[0].lower()))
    ]
    tool_rows, tool_call_rows = _aggregate_tool_calls(
        tool_calls_raw,
        tools=tools,
        n_convs=n_convs,
        n_models=n_models,
        root_of=root_of,
        conv_ws=conv_ws,
        valid_upper=valid_upper,
    )

    meta_rows = [
        ("schema_version", str(schema_version)),
        ("data_version", data_version),
        ("generated_at", str(payload.get("generated_at") or "")),
        ("root", str(payload.get("root") or "")),
        ("min_ts", str(rec_state.min_ts) if rec_state.min_ts is not None else ""),
        ("max_ts", str(rec_state.max_ts) if rec_state.max_ts is not None else ""),
        ("total_convs", str(n_convs)),
        ("main_convs", str(main_convs)),
        ("subagent_convs", str(subagent_convs)),
        ("total_records", str(len(rec_state.record_rows))),
        ("total_tool_calls", str(len(tool_call_rows))),
        ("last_sync_ms", _resolve_last_sync_ms_str(payload, collect_elapsed_ms)),
    ]

    return DbPreparedData(
        meta_rows=meta_rows,
        model_rows=model_rows,
        workspace_rows=workspace_rows,
        conv_rows=conv_rows,
        record_rows=rec_state.record_rows,
        tool_rows=tool_rows,
        tool_call_rows=tool_call_rows,
    )
