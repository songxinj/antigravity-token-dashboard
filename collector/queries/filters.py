"""Query constants, `QueryParams` model, rounding/percentile math, and SQL WHERE builders."""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from typing import Any

from collector.core.math_utils import percentile_linear

API_VERSION = 1

MAX_PAGE = 100_000
MAX_PAGE_SIZE = 100
MAX_MODEL_IDX = 100_000
MAX_FILTER_LIST_SIZE = 256
MAX_WORKSPACE_NAME_LEN = 512
MAX_SEARCH_LEN = 256
MAX_TZ_NAME_LEN = 64
NOW_TS_CACHE_QUANTUM_SEC = 60

VALID_PRESETS = frozenset(
    {"today", "24h", "yesterday", "3d", "7d", "30d", "90d", "all", "custom"}
)
VALID_HEATMAP_SCOPES = frozenset({"follow", "7d", "30d", "all"})
DEFAULT_PAGE_SIZE = 10

SORT_KEY_MAP: dict[str, str] = {
    "title": "title",
    "workspace": "workspace",
    "main_model": "main_model",
    "mainModel": "main_model",
    "requests": "requests",
    "input": "input",
    "cache_read": "cache_read",
    "output": "output",
    "total": "total",
    "speed": "speed",
    "avgSpeed": "speed",
    "ttft": "ttft",
    "avgTtft": "ttft",
    "avg_ttft_s": "ttft",
    "ttft_avg_s": "ttft",
    "last_ts": "last_ts",
}

WEEKDAY_LABELS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
HOUR_AXIS_LABELS = tuple(f"{h:02d}:00" for h in range(24))
HEAT_PERIODS: tuple[tuple[str, str, int, int], ...] = (
    ("凌晨", "0–6时", 0, 5),
    ("上午", "6–12时", 6, 11),
    ("下午", "12–18时", 12, 17),
    ("晚间", "18–24时", 18, 23),
)


class QueryParamError(ValueError):
    """Raised when an HTTP query parameter is malformed or out of bounds."""


@dataclass(frozen=True)
class QueryParams:
    start: int | None = None
    end: int | None = None
    preset: str = "all"
    tz_offset: int = 0
    now_ts: int = 0
    models: frozenset[int] | None = None
    workspaces: frozenset[str] | None = None
    exclude_workspaces: frozenset[str] | None = None
    search: str = ""
    sort: str = "total"
    direction: str = "desc"
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE
    rollup: bool | None = None
    tz: str = ""
    now_ts_explicit: bool = False
    heatmap_scope: str = "follow"


def _speed_bin_index(spd: float) -> int:
    for idx, edge in enumerate((10.0, 25.0, 50.0, 75.0, 100.0, 150.0, 200.0, 300.0)):
        if spd < edge:
            return idx
    return 8


def _calc_percentile(sorted_vals: list[float], p: float) -> float | None:
    if not sorted_vals:
        return None
    return percentile_linear(sorted_vals, p)


def _js_round(val: float) -> int:
    """Match JS Math.round() half-away-from-zero for non-negative values."""
    return int(math.floor(val + 0.5))


def _read_meta_dict(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT key, value FROM meta").fetchall()
    return {str(k): str(v) for k, v in rows}


def _meta_int_opt(meta: dict[str, str], key: str) -> int | None:
    raw = (meta.get(key) or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _build_record_where(
    *,
    start_ts: int | None,
    end_ts: int | None,
    models: frozenset[int] | None,
    workspaces: frozenset[str] | None,
    exclude_workspaces: frozenset[str] | None = None,
    alias: str = "",
) -> tuple[str, list[Any], bool]:
    """Build parameterized WHERE clause; third return value True indicates empty-filter short-circuit."""
    if (models is not None and len(models) == 0) or (workspaces is not None and len(workspaces) == 0):
        return "1 = 0", [], True

    pfx = f"{alias}." if alias else ""
    clauses: list[str] = []
    bind: list[Any] = []

    if start_ts is not None:
        clauses.append(f"{pfx}ts >= ?")
        bind.append(start_ts)
    if end_ts is not None:
        clauses.append(f"{pfx}ts < ?")
        bind.append(end_ts)
    if models is not None:
        ordered_m = sorted(models)
        clauses.append(f"{pfx}model_idx IN ({','.join('?' for _ in ordered_m)})")
        bind.extend(ordered_m)
    if workspaces is not None:
        ordered_w = sorted(workspaces)
        clauses.append(f"{pfx}workspace IN ({','.join('?' for _ in ordered_w)})")
        bind.extend(ordered_w)
    elif exclude_workspaces:
        ordered_xw = sorted(exclude_workspaces)
        clauses.append(f"{pfx}workspace NOT IN ({','.join('?' for _ in ordered_xw)})")
        bind.extend(ordered_xw)

    return (" AND ".join(clauses) if clauses else "1 = 1"), bind, False
