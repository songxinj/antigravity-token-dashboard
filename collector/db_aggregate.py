"""In-memory conversation tree, D1/D2/D3/D7 context stats & workspace pre-aggregation for SQLite."""

from __future__ import annotations

import math
from typing import Any, NamedTuple

from collector.models import (
    CONTEXT_COMPACTION_MODEL,
    KIND_BROWSER_SUBAGENT,
    KIND_COMPACTION,
    KIND_REGULAR,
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


def _resolve_last_sync_ms_str(
    payload: dict[str, Any],
    collect_elapsed_ms: int | None,
) -> str:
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


def prepare_sqlite_rows(
    payload: dict[str, Any],
    *,
    schema_version: int,
    data_version: str,
    max_valid_ts: int | None = None,
    collect_elapsed_ms: int | None = None,
) -> DbPreparedData:
    """Aggregate payload records, context stats, pre-lowercased fields, and workspaces table rows."""
    models_raw = payload.get("models") or []
    tools_raw = payload.get("tools") or []
    convs_raw = payload.get("conversations") or []
    records_raw = payload.get("records") or []
    tool_calls_raw = payload.get("tool_calls") or []

    models: list[str] = [str(m or "unknown") for m in models_raw]
    tools: list[str] = [str(t or "unknown") for t in tools_raw]
    n_models = len(models)
    n_tools = len(tools)
    n_convs = len(convs_raw)
    try:
        cc_model_idx = models.index(CONTEXT_COMPACTION_MODEL)
    except ValueError:
        cc_model_idx = -1

    tree = _build_conversation_tree(convs_raw)
    is_subagent: list[int] = tree["is_subagent"]
    parent_idx: list[int] = tree["parent_idx"]
    root_of: list[int] = tree["root"]
    depth_of: list[int] = tree["depth"]
    orphan_of: list[int] = tree["orphan"]
    descendants: list[list[int]] = tree["descendants"]

    # Effective workspace & workspace_path inherit from root conversation (matches JS state.convWs).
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

    valid_upper = max_valid_epoch_sec() if max_valid_ts is None else max_valid_ts
    model_total_tokens = [0] * n_models
    model_total_reqs = [0] * n_models

    # Workspace pre-aggregation: name -> [workspace_path, rec_count, conv_count, total_tokens]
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
    seq = 0

    for rec in records_raw:
        if not isinstance(rec, (list, tuple)) or len(rec) < 7:
            continue
        try:
            ts_f = float(rec[0])
        except (TypeError, ValueError):
            continue
        if not is_valid_record_ts(ts_f, max_ts=valid_upper):
            continue
        ts = int(ts_f)

        try:
            c_idx = int(rec[1])
            m_idx = int(rec[2])
        except (TypeError, ValueError):
            continue
        if c_idx < 0 or c_idx >= n_convs or m_idx < 0 or m_idx >= n_models:
            continue

        inp = _safe_sqlite_int(rec[3])
        cch = _safe_sqlite_int(rec[4])
        out = _safe_sqlite_int(rec[5])
        dur = _sanitize_duration(rec[6])

        if len(rec) >= 8 and rec[7] is not None:
            try:
                raw_kind = int(rec[7])
            except (TypeError, ValueError):
                raw_kind = KIND_REGULAR
            kind = raw_kind if raw_kind in (KIND_COMPACTION, KIND_BROWSER_SUBAGENT) else KIND_REGULAR
        else:
            kind = KIND_COMPACTION if (cc_model_idx >= 0 and m_idx == cc_model_idx) else KIND_REGULAR

        r_idx = root_of[c_idx]
        ws = conv_ws[c_idx]
        tot = inp + cch + out

        record_rows.append((seq, ts, c_idx, r_idx, m_idx, ws, inp, cch, out, dur, kind))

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

        # D1/D2/D7 exact parity with JS getConvContextStats.
        prompt_ctx = inp + cch
        if kind == KIND_COMPACTION:
            cc_rec_count[c_idx] += 1
            compaction_tokens[c_idx] += tot
            if prompt_ctx > comp_peak_ctx[c_idx]:
                comp_peak_ctx[c_idx] = prompt_ctx
            if ts > latest_comp_ts[c_idx] or (ts == latest_comp_ts[c_idx] and seq > latest_comp_seq[c_idx]):
                latest_comp_ts[c_idx] = ts
                latest_comp_seq[c_idx] = seq
        elif kind == KIND_BROWSER_SUBAGENT:
            pass
        else:
            if prompt_ctx > reg_peak_ctx[c_idx]:
                reg_peak_ctx[c_idx] = prompt_ctx
            if ts > latest_reg_ts[c_idx] or (ts == latest_reg_ts[c_idx] and seq > latest_reg_seq[c_idx]):
                latest_reg_ts[c_idx] = ts
                latest_reg_seq[c_idx] = seq
                latest_reg_ctx[c_idx] = prompt_ctx

        seq += 1

    has_regular = [0] * n_convs
    just_compacted = [0] * n_convs
    cur_ctx = [0] * n_convs
    all_peak_ctx = [0] * n_convs
    peak_ctx = [0] * n_convs
    compactions = [0] * n_convs

    for i, cv in enumerate(convs_raw):
        h_reg = 1 if latest_reg_seq[i] >= 0 else 0
        has_regular[i] = h_reg
        j_comp = 1 if (
            latest_comp_seq[i] >= 0
            and (
                h_reg == 0
                or latest_comp_ts[i] > latest_reg_ts[i]
                or (latest_comp_ts[i] == latest_reg_ts[i] and latest_comp_seq[i] > latest_reg_seq[i])
            )
        ) else 0
        just_compacted[i] = j_comp
        cur_ctx[i] = latest_reg_ctx[i] if (j_comp == 0 and h_reg == 1) else 0
        ap = reg_peak_ctx[i] if reg_peak_ctx[i] >= comp_peak_ctx[i] else comp_peak_ctx[i]
        all_peak_ctx[i] = ap
        peak_ctx[i] = reg_peak_ctx[i] if reg_peak_ctx[i] > 0 else ap
        raw_comp = _safe_sqlite_int(cv.get("compactions"))
        compactions[i] = raw_comp if raw_comp >= cc_rec_count[i] else cc_rec_count[i]

    conv_rows: list[tuple[Any, ...]] = []
    main_convs = 0
    subagent_convs = 0

    for i, cv in enumerate(convs_raw):
        r_idx = root_of[i]
        if r_idx == i:
            main_convs += 1
            ws_name = conv_ws[i]
            ws_entry = ws_agg.get(ws_name)
            if ws_entry is None:
                ws_agg[ws_name] = [conv_ws_path[i], 0, 1, 0]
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
        f_ts = _safe_sqlite_int(cv.get("first_ts")) or rec_first_ts[i]
        l_ts = _safe_sqlite_int(cv.get("last_ts")) or rec_last_ts[i]
        c_limit = _safe_sqlite_int(cv.get("ctx_limit"))

        desc = descendants[i]
        sub_max_pk = 0
        tot_u_msgs = u_msgs
        search_parts = [title, cid, conv_ws[i], agent]
        if desc:
            for d_idx in desc:
                sc = convs_raw[d_idx]
                sp = peak_ctx[d_idx] if peak_ctx[d_idx] >= all_peak_ctx[d_idx] else all_peak_ctx[d_idx]
                if sp > sub_max_pk:
                    sub_max_pk = sp
                tot_u_msgs += _safe_sqlite_int(sc.get("user_msgs"))
                search_parts.append(str(sc.get("title") or ""))
                search_parts.append(str(sc.get("id") or ""))
                search_parts.append(str(sc.get("agent") or ""))

        search_text = "\n".join(search_parts).lower()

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
                compactions[i],
                is_subagent[i],
                r_idx,
                root_id,
                depth_of[i],
                len(desc),
                cur_ctx[i],
                peak_ctx[i],
                just_compacted[i],
                compaction_tokens[i],
                sub_max_pk,
                orphan_of[i],
                parent_idx[i],
                has_regular[i],
                all_peak_ctx[i],
                tot_u_msgs,
                search_text,
            )
        )

    model_rows = [
        (i, models[i], models[i].lower(), model_total_tokens[i], model_total_reqs[i])
        for i in range(n_models)
    ]

    workspace_rows = [
        (name, name.lower(), vals[0], vals[1], vals[2], vals[3])
        for name, vals in sorted(ws_agg.items(), key=lambda kv: (-kv[1][3], kv[0].lower()))
    ]

    tool_total_calls = [0] * n_tools
    tool_total_tokens = [0] * n_tools
    tool_total_dur = [0.0] * n_tools
    tool_call_rows: list[tuple[int, int, int, int, int, str, int, float, int, int, int, int]] = []
    tc_seq = 0
    for tc in tool_calls_raw:
        if not isinstance(tc, (list, tuple)) or len(tc) < 6:
            continue
        try:
            ts_f = float(tc[0])
            c_idx = int(tc[1])
            m_idx = int(tc[2])
            t_idx = int(tc[3])
            status_val = int(tc[5])
        except (TypeError, ValueError):
            continue
        if not is_valid_record_ts(ts_f, max_ts=valid_upper):
            continue
        if c_idx < 0 or c_idx >= n_convs or m_idx < 0 or m_idx >= n_models or t_idx < 0 or t_idx >= n_tools:
            continue
        ts_i = int(ts_f)
        dur_v = _sanitize_duration(tc[4])
        st_code = status_val if status_val in (0, 1, 2, 3) else 3
        tc_inp = _safe_sqlite_int(tc[6]) if len(tc) >= 7 else 0
        tc_cch = _safe_sqlite_int(tc[7]) if len(tc) >= 8 else 0
        tc_out = _safe_sqlite_int(tc[8]) if len(tc) >= 9 else 0
        r_idx = root_of[c_idx]
        ws = conv_ws[c_idx]
        tool_call_rows.append(
            (tc_seq, ts_i, c_idx, r_idx, m_idx, ws, t_idx, dur_v, st_code, tc_inp, tc_cch, tc_out)
        )
        tool_total_calls[t_idx] += 1
        tool_total_tokens[t_idx] += tc_inp + tc_cch + tc_out
        tool_total_dur[t_idx] += dur_v
        tc_seq += 1

    tool_rows = [
        (i, tools[i], tools[i].lower(), tool_total_calls[i], tool_total_tokens[i], round(tool_total_dur[i], 2))
        for i in range(n_tools)
    ]

    last_sync_ms_str = _resolve_last_sync_ms_str(payload, collect_elapsed_ms)
    meta_rows = [
        ("schema_version", str(schema_version)),
        ("data_version", data_version),
        ("generated_at", str(payload.get("generated_at") or "")),
        ("root", str(payload.get("root") or "")),
        ("min_ts", str(min_ts) if min_ts is not None else ""),
        ("max_ts", str(max_ts) if max_ts is not None else ""),
        ("total_convs", str(n_convs)),
        ("main_convs", str(main_convs)),
        ("subagent_convs", str(subagent_convs)),
        ("total_records", str(len(record_rows))),
        ("total_tool_calls", str(len(tool_call_rows))),
        ("last_sync_ms", last_sync_ms_str),
    ]

    return DbPreparedData(
        meta_rows=meta_rows,
        model_rows=model_rows,
        workspace_rows=workspace_rows,
        conv_rows=conv_rows,
        record_rows=record_rows,
        tool_rows=tool_rows,
        tool_call_rows=tool_call_rows,
    )
