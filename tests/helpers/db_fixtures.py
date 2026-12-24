"""Shared multi-day SQLite payload builders and HTTP client helpers for DB & server tests."""

from __future__ import annotations

import http.client
from datetime import datetime, timezone

import tests.helpers  # noqa: F401
from collector.models import (  # noqa: E402
    KIND_BROWSER_SUBAGENT,
    KIND_COMPACTION,
    KIND_REGULAR,
)


def utc_ts(
    y: int,
    m: int,
    d: int,
    hh: int = 0,
    mm: int = 0,
    ss: int = 0,
    tz_offset: int = -480,
) -> int:
    """Convert local wall-clock time (default UTC+8, tz_offset=-480) to UTC epoch seconds."""
    return int(datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc).timestamp()) + tz_offset * 60


def build_rich_payload() -> tuple[dict, int]:
    """Construct a rich multi-day, multi-subagent, D1/D2/D3/D4/D6/D7 test payload."""
    tz = -480
    now_ts = utc_ts(2026, 11, 27, 15, 30, 0, tz)

    models = [
        "Gemini 4 Hydrogen (High)",
        "Gemini 3.8 Flash (High)",
        "Gemini Flash (Compaction)",
        "Gemini Browser Subagent",
    ]
    conversations = [
        {
            "id": "conv-root-1",
            "title": "主会话：SQLite 架构重构",
            "workspace": "demo-workspace",
            "workspace_path": "d:/demo-workspace",
            "parent": "",
            "agent": "",
            "user_msgs": 5,
            "first_ts": utc_ts(2026, 11, 20, 10, 0, 0, tz),
            "last_ts": utc_ts(2026, 11, 27, 14, 20, 0, tz),
            "ctx_limit": 512_000,
            "compactions": 1,
        },
        {
            "id": "conv-sub-1",
            "title": "Cloudflare Worker 专项排查",
            "workspace": "ignored-sub-ws",
            "workspace_path": "",
            "parent": "conv-root-1",
            "agent": "cf-auditor",
            "user_msgs": 0,
            "first_ts": utc_ts(2026, 11, 27, 11, 10, 0, tz),
            "last_ts": utc_ts(2026, 11, 27, 14, 15, 0, tz),
            "ctx_limit": 256_000,
            "compactions": 1,
        },
        {
            "id": "conv-human-quote",
            "title": "=CMD|' /C calc'!A0 人类引用会话",
            "workspace": "otherProj",
            "workspace_path": "d:/otherProj",
            "parent": "conv-root-1",
            "agent": "",
            "user_msgs": 3,
            "first_ts": utc_ts(2026, 11, 26, 9, 0, 0, tz),
            "last_ts": utc_ts(2026, 11, 27, 10, 0, 0, tz),
            "ctx_limit": 256_000,
            "compactions": 0,
        },
        {
            "id": "conv-orphan",
            "title": "孤立子代理任务",
            "workspace": "",
            "workspace_path": "",
            "parent": "missing-parent-999",
            "agent": "orphan-worker",
            "user_msgs": 0,
            "first_ts": utc_ts(2026, 11, 26, 14, 0, 0, tz),
            "last_ts": utc_ts(2026, 11, 26, 14, 5, 0, tz),
            "ctx_limit": 128_000,
            "compactions": 0,
        },
        {
            "id": "conv-cycle-a",
            "title": "循环节点 A",
            "workspace": "cycleWs",
            "workspace_path": "d:/cycleWs",
            "parent": "conv-cycle-b",
            "agent": "loop-a",
            "user_msgs": 0,
            "first_ts": utc_ts(2026, 11, 25, 10, 0, 0, tz),
            "last_ts": utc_ts(2026, 11, 25, 10, 0, 0, tz),
            "ctx_limit": 0,
            "compactions": 0,
        },
        {
            "id": "conv-cycle-b",
            "title": "循环节点 B",
            "workspace": "cycleWs",
            "workspace_path": "d:/cycleWs",
            "parent": "conv-cycle-a",
            "agent": "loop-b",
            "user_msgs": 0,
            "first_ts": utc_ts(2026, 11, 25, 11, 0, 0, tz),
            "last_ts": utc_ts(2026, 11, 25, 11, 0, 0, tz),
            "ctx_limit": 0,
            "compactions": 0,
        },
    ]

    records = [
        [utc_ts(2026, 11, 20, 10, 0, 0, tz), 0, 0, 10_000, 20_000, 1_000, 10.0, KIND_REGULAR],
        [utc_ts(2026, 11, 25, 10, 0, 0, tz), 4, 1, 2_000, 1_000, 300, 3.0, KIND_REGULAR],
        [utc_ts(2026, 11, 25, 11, 0, 0, tz), 5, 1, 1_500, 500, 200, 0.0, KIND_REGULAR],
        [utc_ts(2026, 11, 26, 9, 0, 0, tz), 2, 0, 5_000, 15_000, 500, 5.0, KIND_REGULAR],
        [utc_ts(2026, 11, 26, 14, 0, 0, tz), 3, 1, 3_000, 6_000, 400, 4.0, KIND_REGULAR],
        [utc_ts(2026, 11, 26, 20, 15, 0, tz), 0, 0, 20_000, 80_000, 2_000, 20.0, KIND_REGULAR],
        [utc_ts(2026, 11, 27, 10, 0, 0, tz), 2, 1, 4_000, 12_000, 800, 8.0, KIND_REGULAR],
        [utc_ts(2026, 11, 27, 11, 10, 0, tz), 1, 1, 8_000, 32_000, 1_200, 12.0, KIND_REGULAR],
        [utc_ts(2026, 11, 27, 14, 15, 0, tz), 1, 2, 60_000, 40_000, 1_500, 0.0, KIND_COMPACTION],
        [utc_ts(2026, 11, 27, 14, 18, 0, tz), 0, 0, 100_000, 156_000, 3_000, 30.0, KIND_REGULAR],
        [utc_ts(2026, 11, 27, 14, 20, 0, tz), 0, 3, 2_000, 3_000, 500, 0.0, KIND_BROWSER_SUBAGENT],
    ]

    payload = {
        "generated_at": "2026-11-27T15:30:00+08:00",
        "root": "C:/mock-root",
        "models": models,
        "conversations": conversations,
        "records": records,
    }
    return payload, now_ts


def http_request(
    port: int,
    method: str,
    path: str,
    body: bytes = b"",
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        hdrs = dict(headers or {})
        if body and "Content-Length" not in hdrs:
            hdrs["Content-Length"] = str(len(body))
        conn.request(method, path, body=body, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, resp_headers, raw
    finally:
        conn.close()
