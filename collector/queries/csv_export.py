"""UTF-8 BOM CSV conversation export with spreadsheet formula-injection guard."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from collector.core.sqlite_io import connect_dashboard_ro_with_retry
from collector.queries.conversations import (
    _build_conversations_cte,
    _has_pre_lowercased_cols,
    _row_to_conv_item,
)
from collector.queries.filters import QueryParams, _js_round, _read_meta_dict
from collector.queries.pop_bounds import _resolve_time_bounds
from collector.queries.time_math import _format_epoch_local, _get_zoneinfo

_PURE_NUM_RE = re.compile(r"^-?\d+(?:\.\d+)?%?$")
_FORMULA_PREFIX_RE = re.compile(r"^[\t\r\n]|^[\s\u00a0\u3000]*[=+\-@\uff1d\uff0b\uff0d\uff20]")

_CSV_HEADER = (
    "会话ID",
    "标题",
    "类型",
    "Agent",
    "工作区",
    "工作区路径",
    "主要模型",
    "合并子代理数",
    "请求数",
    "输入Token",
    "缓存读取Token",
    "输出Token",
    "总Token",
    "其中子代理Token",
    "均速 (tok/s)",
    "缓存命中率",
    "用户消息数（全会话，含子代理）",
    "首次活跃时间",
    "最后活跃时间",
)


def csv_escape_cell(val: Any) -> str:
    """Escape a CSV cell with Excel formula-injection guard matching table-export.js."""
    is_num = isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)
    text = "" if val is None else str(val)
    if not is_num and text and not _PURE_NUM_RE.match(text) and _FORMULA_PREFIX_RE.match(text):
        text = "'" + text
    if any(ch in text for ch in ('"', ",", "\r", "\n")):
        return '"' + text.replace('"', '""') + '"'
    return text


def _fmt_speed_num(val: float | None) -> str:
    if val is None or not math.isfinite(val):
        return "—"
    if 0.0 < val < 0.05:
        return "<0.1"
    return str(_js_round(val)) if val > 100.0 else f"{val:.1f}"


def export_conversations_csv(db_path: Path, params: QueryParams) -> tuple[bytes, str]:
    """Export all matching conversations (respecting filters, search & sort) as UTF-8 BOM CSV."""
    conn = connect_dashboard_ro_with_retry(db_path)
    try:
        meta = _read_meta_dict(conn)
        data_version = meta.get("data_version", "")
        has_lower_cols = _has_pre_lowercased_cols(conn, meta)
        if not has_lower_cols:
            conn.create_function("py_lower", 1, lambda s: "" if s is None else str(s).lower())

        lines = [",".join(csv_escape_cell(col) for col in _CSV_HEADER)]
        bounds = _resolve_time_bounds(params)
        cte_sql, bind, order_by, _, _, is_empty = _build_conversations_cte(
            params, bounds, include_model_rank=True, has_lower_cols=has_lower_cols
        )
        if not is_empty:
            rows = conn.execute(
                f"{cte_sql} "
                f"SELECT conv_idx, id, title, workspace, workspace_path, is_subagent, orphan, "
                f"parent, agent, subagent_count, user_msgs, active_subagent_count, "
                f"main_model_idx, main_model, requests, input_tokens, cache_read_tokens, "
                f"output_tokens, total_tokens, sub_tokens, weighted_speed, speed_samples, "
                f"first_ts, last_ts FROM joined ORDER BY {order_by}",
                bind,
            ).fetchall()
            tz = params.tz_offset
            tz_info = _get_zoneinfo(params.tz)
            for r in rows:
                item = _row_to_conv_item(r)
                denom = item["input"] + item["cache_read"]
                hit_pct = f"{(item['cache_read'] / denom) * 100.0:.1f}%" if denom > 0 else "0.0%"
                row_vals = [
                    item["id"],
                    item["title"],
                    "子代理（父会话缺失）" if item["is_orphan"] else "主会话",
                    item["agent"],
                    item["workspace"],
                    item["workspace_path"],
                    item["main_model"],
                    item["active_subagent_count"],
                    item["requests"],
                    item["input"],
                    item["cache_read"],
                    item["output"],
                    item["total"],
                    item["sub_tokens"],
                    _fmt_speed_num(item["weighted_speed"]),
                    hit_pct,
                    item["user_msgs"],
                    _format_epoch_local(item["first_ts"], tz, with_seconds=True, tz_info=tz_info),
                    _format_epoch_local(item["last_ts"], tz, with_seconds=True, tz_info=tz_info),
                ]
                lines.append(",".join(csv_escape_cell(v) for v in row_vals))

        return ("\ufeff" + "\r\n".join(lines)).encode("utf-8"), data_version
    finally:
        conn.close()
