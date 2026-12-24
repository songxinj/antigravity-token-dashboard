"""Single-pass SQL-paginated conversation leaderboard query engine."""

from __future__ import annotations

import math
import sqlite3
from pathlib import Path
from typing import Any

from collector.core.sqlite_io import connect_dashboard_ro_with_retry
from collector.queries.filters import (
    QueryParams,
    _build_record_where,
    _read_meta_dict,
)
from collector.queries.pop_bounds import _resolve_time_bounds
from collector.queries.time_math import _TimeBounds

_HAS_WINDOW_FUNCS = sqlite3.sqlite_version_info >= (3, 25, 0)
_MATERIALIZED_HINT = "MATERIALIZED " if sqlite3.sqlite_version_info >= (3, 35, 0) else ""

_AGG_SELECT_SQL = """
            root_idx,
            COUNT(*) AS requests,
            SUM(input_tokens) AS input_tokens,
            SUM(cache_read_tokens) AS cache_read_tokens,
            SUM(output_tokens) AS output_tokens,
            SUM(input_tokens + cache_read_tokens + output_tokens) AS total_tokens,
            SUM(CASE WHEN conv_idx != root_idx THEN input_tokens + cache_read_tokens + output_tokens ELSE 0 END) AS sub_tokens,
            COUNT(DISTINCT CASE WHEN conv_idx != root_idx THEN conv_idx END) AS active_subagent_count,
            SUM(CASE WHEN dur_s > 0 THEN output_tokens ELSE 0 END) AS valid_out_sum,
            SUM(CASE WHEN dur_s > 0 THEN dur_s ELSE 0.0 END) AS valid_dur_sum,
            SUM(CASE WHEN dur_s > 0 THEN 1 ELSE 0 END) AS speed_samples,
            MIN(ts) AS first_ts,
            MAX(ts) AS last_ts
"""


def _has_pre_lowercased_cols(conn: sqlite3.Connection, meta: dict[str, str]) -> bool:
    """Return True when DB uses schema >= 2 with `*_lower` columns (no py_lower UDF needed)."""
    try:
        if int(meta.get("schema_version") or 1) >= 2:
            return True
    except ValueError:
        pass
    cols = {r[1] for r in conn.execute("PRAGMA table_info(conversations)").fetchall()}
    return "title_lower" in cols and "workspace_lower" in cols and "id_lower" in cols


def _escape_like_pattern(q: str) -> str:
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _order_by_clause(sort_key: str, direction: str, *, has_lower_cols: bool) -> str:
    dir_sql = "ASC" if direction == "asc" else "DESC"
    if has_lower_cols:
        title_expr, ws_expr, model_expr = "title_sort", "workspace_sort", "main_model_sort"
    else:
        title_expr, ws_expr, model_expr = "py_lower(title)", "py_lower(workspace)", "py_lower(main_model)"
    mapping = {
        "speed": f"(weighted_speed IS NULL) ASC, weighted_speed {dir_sql}, total_tokens DESC, conv_idx ASC",
        "title": f"{title_expr} {dir_sql}, total_tokens DESC, conv_idx ASC",
        "workspace": f"{ws_expr} {dir_sql}, total_tokens DESC, conv_idx ASC",
        "main_model": f"{model_expr} {dir_sql}, total_tokens DESC, conv_idx ASC",
        "input": f"input_tokens {dir_sql}, total_tokens DESC, conv_idx ASC",
        "cache_read": f"cache_read_tokens {dir_sql}, total_tokens DESC, conv_idx ASC",
        "output": f"output_tokens {dir_sql}, total_tokens DESC, conv_idx ASC",
        "requests": f"requests {dir_sql}, total_tokens DESC, conv_idx ASC",
        "last_ts": f"last_ts {dir_sql}, total_tokens DESC, conv_idx ASC",
    }
    return mapping.get(sort_key, f"total_tokens {dir_sql}, conv_idx ASC")


def _build_search_where(search_q: str, *, has_lower_cols: bool, bind: list[Any]) -> str:
    if not search_q:
        return ""
    if has_lower_cols:
        pat = _escape_like_pattern(search_q)
        bind.extend([pat, pat, pat, pat, pat])
        return (
            "WHERE (c.title_lower LIKE ? ESCAPE '\\' "
            "OR c.workspace_lower LIKE ? ESCAPE '\\' "
            "OR c.id_lower LIKE ? ESCAPE '\\' "
            "OR c.search_text LIKE ? ESCAPE '\\' "
            "OR COALESCE(m.name_lower, 'unknown') LIKE ? ESCAPE '\\')"
        )
    bind.extend([search_q, search_q])
    return (
        "WHERE (instr(c.search_text, ?) > 0 "
        "OR instr(py_lower(COALESCE(m.name, 'unknown')), ?) > 0)"
    )


def _build_conversations_cte(
    params: QueryParams,
    bounds: _TimeBounds,
    *,
    include_model_rank: bool,
    has_lower_cols: bool,
) -> tuple[str, list[Any], str, str, list[Any], bool]:
    """Unified conversations CTE builder shared across fast-path, full-path, and CSV export."""
    where_sql, base_bind, is_empty = _build_record_where(
        start_ts=bounds.start_ts,
        end_ts=bounds.end_ts,
        models=params.models,
        workspaces=params.workspaces,
        exclude_workspaces=params.exclude_workspaces,
        alias="r",
    )
    if is_empty:
        return "", [], "", where_sql, [], True

    bind: list[Any] = list(base_bind)
    sort_extra_cols = ""
    if has_lower_cols:
        sort_extra_cols = (
            ",\n            CASE WHEN c.title_lower != '' THEN c.title_lower ELSE '(未命名会话)' END AS title_sort"
            ",\n            c.workspace_lower AS workspace_sort"
        )
        if include_model_rank:
            sort_extra_cols += ",\n            COALESCE(m.name_lower, 'unknown') AS main_model_sort"

    model_cols = ""
    model_joins = ""
    search_sql = ""
    if include_model_rank:
        model_cols = (
            ",\n            COALESCE(mr.model_idx, -1) AS main_model_idx"
            ",\n            COALESCE(m.name, 'unknown') AS main_model"
        )
        search_sql = _build_search_where(
            params.search.strip().lower(), has_lower_cols=has_lower_cols, bind=bind
        )
        if _HAS_WINDOW_FUNCS:
            model_joins = (
                "\n        LEFT JOIN model_rank mr ON mr.root_idx = a.root_idx AND mr.rn = 1"
                "\n        LEFT JOIN models m ON m.idx = mr.model_idx"
            )
            rank_cte = f"""model_rank AS (
        SELECT root_idx, model_idx,
               ROW_NUMBER() OVER (
                   PARTITION BY root_idx
                   ORDER BY SUM(input_tokens + cache_read_tokens + output_tokens) DESC,
                            COUNT(*) DESC, model_idx ASC
               ) AS rn
        FROM filtered GROUP BY root_idx, model_idx
    ),"""
        else:
            model_joins = (
                "\n        LEFT JOIN model_win mr ON mr.root_idx = a.root_idx"
                "\n        LEFT JOIN models m ON m.idx = mr.model_idx"
            )
            rank_cte = """model_totals AS (
        SELECT root_idx, model_idx,
               SUM(input_tokens + cache_read_tokens + output_tokens) AS tot,
               COUNT(*) AS reqs
        FROM filtered GROUP BY root_idx, model_idx
    ),
    model_win AS (
        SELECT mt.root_idx, mt.model_idx FROM model_totals mt
        WHERE NOT EXISTS (
            SELECT 1 FROM model_totals mt2
            WHERE mt2.root_idx = mt.root_idx
              AND (mt2.tot > mt.tot
                   OR (mt2.tot = mt.tot AND mt2.reqs > mt.reqs)
                   OR (mt2.tot = mt.tot AND mt2.reqs = mt.reqs AND mt2.model_idx < mt.model_idx))
        )
    ),"""
        prefix_ctes = f"""
    WITH filtered AS {_MATERIALIZED_HINT}(
        SELECT r.root_idx, r.conv_idx, r.model_idx, r.ts,
               r.input_tokens, r.cache_read_tokens, r.output_tokens, r.dur_s
        FROM records r WHERE {where_sql}
    ),
    agg AS (SELECT {_AGG_SELECT_SQL} FROM filtered GROUP BY root_idx),
    {rank_cte}"""
    else:
        prefix_ctes = f"""
    WITH agg AS (SELECT {_AGG_SELECT_SQL} FROM records r WHERE {where_sql} GROUP BY r.root_idx),"""

    cte_sql = f"""{prefix_ctes}
    joined AS (
        SELECT
            a.root_idx AS conv_idx, c.id,
            CASE WHEN c.title != '' THEN c.title ELSE '(未命名会话)' END AS title,
            c.workspace, c.workspace_path, c.is_subagent, c.orphan,
            c.parent, c.agent, c.descendant_count AS subagent_count,
            c.total_user_msgs AS user_msgs, a.active_subagent_count{model_cols},
            a.requests, a.input_tokens, a.cache_read_tokens, a.output_tokens,
            a.total_tokens, a.sub_tokens,
            CASE WHEN a.valid_dur_sum > 0 THEN (CAST(a.valid_out_sum AS REAL) / a.valid_dur_sum) ELSE NULL END AS weighted_speed,
            a.speed_samples, a.first_ts, a.last_ts{sort_extra_cols}
        FROM agg a
        JOIN conversations c ON c.idx = a.root_idx{model_joins}
        {search_sql}
    )
    """
    order_by = _order_by_clause(params.sort, params.direction, has_lower_cols=has_lower_cols)
    return cte_sql, bind, order_by, where_sql, base_bind, False


def _row_to_conv_item(r: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "conv_idx": r[0], "id": r[1], "title": r[2], "workspace": r[3], "workspace_path": r[4],
        "is_subagent": bool(r[5]), "is_orphan": bool(r[6]), "parent": r[7], "agent": r[8],
        "subagent_count": r[9], "user_msgs": r[10], "active_subagent_count": r[11],
        "main_model_idx": r[12], "main_model": r[13], "requests": r[14], "input": r[15],
        "cache_read": r[16], "output": r[17], "total": r[18], "sub_tokens": r[19],
        "weighted_speed": float(r[20]) if r[20] is not None else None,
        "speed_samples": r[21], "first_ts": r[22], "last_ts": r[23],
    }


def _fetch_main_models_for_roots(
    conn: sqlite3.Connection,
    root_idxs: list[int],
    where_sql: str,
    bind: list[Any],
) -> dict[int, tuple[int, str]]:
    """Compute winning `(model_idx, model_name)` ONLY for the paginated page's <= page_size roots."""
    if not root_idxs:
        return {}
    placeholders = ",".join("?" for _ in root_idxs)
    rows = conn.execute(
        f"SELECT r.root_idx, r.model_idx, COALESCE(m.name, 'unknown'), "
        f"SUM(r.input_tokens + r.cache_read_tokens + r.output_tokens) AS tot, COUNT(*) AS reqs "
        f"FROM records r LEFT JOIN models m ON m.idx = r.model_idx "
        f"WHERE r.root_idx IN ({placeholders}) AND ({where_sql}) "
        f"GROUP BY r.root_idx, r.model_idx",
        [*root_idxs, *bind],
    ).fetchall()
    best: dict[int, tuple[int, int, int, str]] = {}
    for r_idx, m_idx, m_name, tot, reqs in rows:
        key = (tot, reqs, -m_idx)
        cur = best.get(r_idx)
        if cur is None or key > (cur[0], cur[1], cur[2]):
            best[r_idx] = (tot, reqs, -m_idx, m_name)
    return {r_idx: (-val[2], val[3]) for r_idx, val in best.items()}


def query_conversations(db_path: Path, params: QueryParams) -> dict[str, Any]:
    """True single-pass SQL-paginated conversation leaderboard."""
    conn = connect_dashboard_ro_with_retry(db_path)
    try:
        meta = _read_meta_dict(conn)
        data_version = meta.get("data_version", "")
        has_lower_cols = _has_pre_lowercased_cols(conn, meta)
        if not has_lower_cols:
            conn.create_function("py_lower", 1, lambda s: "" if s is None else str(s).lower())

        bounds = _resolve_time_bounds(params)
        include_model_rank = bool(params.search.strip()) or params.sort == "main_model"
        cte_sql, bind, order_by, where_sql, base_bind, is_empty = _build_conversations_cte(
            params, bounds, include_model_rank=include_model_rank, has_lower_cols=has_lower_cols
        )
        ps = params.page_size
        if is_empty:
            return {
                "ok": True, "data_version": data_version, "page": 1, "page_size": ps,
                "total": 0, "total_pages": 1, "merged_subagents": 0, "items": [],
            }

        model_select = "main_model_idx, main_model, " if include_model_rank else ""
        req_page = params.page
        if _HAS_WINDOW_FUNCS:
            select_sql = (
                f"{cte_sql}, "
                f"ranked AS ("
                f"  SELECT COUNT(*) OVER() AS _total, SUM(active_subagent_count) OVER() AS _merged_subs, "
                f"         ROW_NUMBER() OVER (ORDER BY {order_by}) AS _rn, "
                f"         conv_idx, id, title, workspace, workspace_path, is_subagent, orphan, "
                f"         parent, agent, subagent_count, user_msgs, active_subagent_count, {model_select}"
                f"         requests, input_tokens, cache_read_tokens, output_tokens, total_tokens, "
                f"         sub_tokens, weighted_speed, speed_samples, first_ts, last_ts FROM joined"
                f") "
                f"SELECT _total, _merged_subs, conv_idx, id, title, workspace, workspace_path, is_subagent, orphan, "
                f"       parent, agent, subagent_count, user_msgs, active_subagent_count, {model_select}"
                f"       requests, input_tokens, cache_read_tokens, output_tokens, total_tokens, "
                f"       sub_tokens, weighted_speed, speed_samples, first_ts, last_ts "
                f"FROM ranked "
                f"WHERE _rn > ((MIN(?, MAX(1, (_total + ? - 1) / ?)) - 1) * ?) "
                f"  AND _rn <= (MIN(?, MAX(1, (_total + ? - 1) / ?)) * ?) "
                f"ORDER BY _rn ASC"
            )
            page_rows = conn.execute(
                select_sql, [*bind, req_page, ps, ps, ps, req_page, ps, ps, ps]
            ).fetchall()
            if not page_rows:
                return {
                    "ok": True, "data_version": data_version, "page": 1, "page_size": ps,
                    "total": 0, "total_pages": 1, "merged_subagents": 0, "items": [],
                }
            total = int(page_rows[0][0])
            merged_subagents = int(page_rows[0][1] or 0)
            raw_items = [r[2:] for r in page_rows]
        else:
            cnt_row = conn.execute(
                f"{cte_sql} SELECT COUNT(*), COALESCE(SUM(active_subagent_count), 0) FROM joined",
                bind,
            ).fetchone()
            total = int(cnt_row[0]) if cnt_row else 0
            if total <= 0:
                return {
                    "ok": True, "data_version": data_version, "page": 1, "page_size": ps,
                    "total": 0, "total_pages": 1, "merged_subagents": 0, "items": [],
                }
            merged_subagents = int(cnt_row[1] or 0) if cnt_row else 0
            eff_page = min(req_page, max(1, math.ceil(total / ps)))
            offset = (eff_page - 1) * ps
            raw_items = conn.execute(
                f"{cte_sql} "
                f"SELECT conv_idx, id, title, workspace, workspace_path, is_subagent, orphan, "
                f"       parent, agent, subagent_count, user_msgs, active_subagent_count, {model_select}"
                f"       requests, input_tokens, cache_read_tokens, output_tokens, total_tokens, "
                f"       sub_tokens, weighted_speed, speed_samples, first_ts, last_ts "
                f"FROM joined ORDER BY {order_by} LIMIT ? OFFSET ?",
                [*bind, ps, offset],
            ).fetchall()

        total_pages = max(1, math.ceil(total / ps))
        if include_model_rank:
            items = [_row_to_conv_item(r) for r in raw_items]
        else:
            root_idxs = [int(r[0]) for r in raw_items]
            main_models = _fetch_main_models_for_roots(conn, root_idxs, where_sql, base_bind)
            items = [
                _row_to_conv_item((*r[:12], *main_models.get(int(r[0]), (-1, "unknown")), *r[12:]))
                for r in raw_items
            ]

        return {
            "ok": True, "data_version": data_version, "page": min(req_page, total_pages),
            "page_size": ps, "total": total, "total_pages": total_pages,
            "merged_subagents": merged_subagents, "items": items,
        }
    finally:
        conn.close()
