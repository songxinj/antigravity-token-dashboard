"""HTTP request security guards, bounded body reader, and JSON POST parameter parsers."""

from __future__ import annotations

import json
import socket
import urllib.parse
from typing import Any


def parse_json_object_body(body_bytes: bytes) -> dict[str, Any]:
    """Parse optional UTF-8 JSON object body; raise `ValueError` on malformed or non-object payloads."""
    if not body_bytes or not body_bytes.strip():
        return {}
    try:
        parsed = json.loads(body_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("请求体必须是合法的 UTF-8 JSON") from exc
    if not isinstance(parsed, dict):
        raise ValueError("请求体必须是 JSON 对象")
    return parsed


def _coerce_bool_value(val: Any) -> bool | None:
    if isinstance(val, bool):
        return val
    if isinstance(val, int) and val in (0, 1):
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("1", "true", "yes"):
            return True
        if low in ("0", "false", "no"):
            return False
    return None


def _parse_bool_flag(raw_query: str, body_bytes: bytes, key: str, default: bool) -> bool:
    parsed_body = parse_json_object_body(body_bytes)
    if raw_query:
        for raw_val in urllib.parse.parse_qs(raw_query, keep_blank_values=False).get(key, []):
            coerced = _coerce_bool_value(raw_val)
            if coerced is not None:
                return coerced
    if key in parsed_body:
        coerced = _coerce_bool_value(parsed_body.get(key))
        if coerced is not None:
            return coerced
    return default


def parse_sync_full_flag(raw_query: str, body_bytes: bytes) -> bool:
    """Parse full-sync flag from `?full=1|true` query param or JSON body `{"full": true}`."""
    return _parse_bool_flag(raw_query, body_bytes, "full", False)


def parse_pricing_sync_families(body_bytes: bytes) -> list[str]:
    """Parse optional `{"families": [...]}` JSON body for `/api/pricing/sync`; raise `ValueError` on bad JSON."""
    parsed = parse_json_object_body(body_bytes)
    if "families" not in parsed or parsed["families"] is None:
        return []
    raw_families = parsed.get("families")
    if not isinstance(raw_families, list):
        raise ValueError("families 字段必须是字符串数组")
    families: list[str] = []
    seen: set[str] = set()
    for item in raw_families:
        if not isinstance(item, str):
            continue
        cleaned = " ".join(item.split()).strip()
        if not cleaned or len(cleaned) > 160 or cleaned in seen:
            continue
        seen.add(cleaned)
        families.append(cleaned)
        if len(families) >= 200:
            break
    return families


def is_allowed_loopback_host(host_header: str | None, port: int) -> bool:
    host = (host_header or "").strip().lower()
    return host in {
        "127.0.0.1",
        f"127.0.0.1:{port}",
        "localhost",
        f"localhost:{port}",
        "[::1]",
        f"[::1]:{port}",
    }


def is_cross_site_request(sec_fetch_site: str | None) -> bool:
    val = (sec_fetch_site or "").strip().lower()
    return bool(val) and val not in ("same-origin", "none")


def is_allowed_sync_origin(origin_header: str | None, port: int) -> bool:
    origin = (origin_header or "").strip().lower()
    if not origin:
        return True
    allowed = {f"http://127.0.0.1:{port}", f"http://localhost:{port}", f"http://[::1]:{port}"}
    if port == 80:
        allowed.update({"http://127.0.0.1", "http://localhost", "http://[::1]"})
    return origin in allowed


def is_json_content_type(content_type_header: str | None) -> bool:
    media = (content_type_header or "").split(";", 1)[0].strip().lower()
    return media == "application/json"


def read_bounded_request_body(
    headers: Any,
    rfile: Any,
    *,
    max_body_bytes: int,
) -> tuple[int, str, bytes]:
    """Read request body up to `max_body_bytes`; return `(status, error_msg, body_bytes)`."""
    te = (headers.get("Transfer-Encoding") or "").strip().lower()
    if te and te != "identity":
        return 413, "不支持流式分块请求体", b""

    raw_len = headers.get("Content-Length")
    if not raw_len:
        return 200, "", b""
    try:
        length = int(raw_len.strip())
    except ValueError:
        return 400, "无效的 Content-Length", b""
    if length < 0:
        return 400, "无效的 Content-Length", b""
    if length > max_body_bytes:
        return 413, "请求体超过 64KB 上限", b""
    if length == 0:
        return 200, "", b""

    chunks: list[bytes] = []
    remaining = length
    try:
        while remaining > 0:
            chunk = rfile.read(min(remaining, 8192))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
    except (TimeoutError, socket.timeout) as exc:
        return 408, f"TIMEOUT:{exc!r}", b""
    except OSError:
        return 0, "", b""

    if remaining > 0:
        return 400, "请求体不完整", b""
    return 200, "", b"".join(chunks)
