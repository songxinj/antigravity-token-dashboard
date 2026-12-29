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


def _extract_bool_flag(
    qs: dict[str, list[str]],
    parsed_body: dict[str, Any],
    key: str,
    default: bool,
) -> bool:
    for raw_val in qs.get(key, []):
        coerced = _coerce_bool_value(raw_val)
        if coerced is not None:
            return coerced
    if key in parsed_body:
        coerced = _coerce_bool_value(parsed_body.get(key))
        if coerced is not None:
            return coerced
    return default


def _parse_bool_flag(raw_query: str, body_bytes: bytes, key: str, default: bool) -> bool:
    parsed_body = parse_json_object_body(body_bytes)
    qs = urllib.parse.parse_qs(raw_query, keep_blank_values=False) if raw_query else {}
    return _extract_bool_flag(qs, parsed_body, key, default)


def parse_sync_full_flag(raw_query: str, body_bytes: bytes) -> bool:
    """Parse full-sync flag from `?full=1|true` query param or JSON body `{"full": true}`."""
    return _parse_bool_flag(raw_query, body_bytes, "full", False)


def parse_quota_refresh_flags(raw_query: str, body_bytes: bytes) -> tuple[bool, bool]:
    """Parse `(async_mode, force)` flags for `POST /api/quota/refresh` from query or JSON body."""
    parsed_body = parse_json_object_body(body_bytes)
    qs = urllib.parse.parse_qs(raw_query, keep_blank_values=False) if raw_query else {}
    async_mode = _extract_bool_flag(qs, parsed_body, "async", False)
    force = _extract_bool_flag(qs, parsed_body, "force", False)
    return async_mode, force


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


def _header_values(headers: Any, name: str) -> list[str]:
    """Return all raw values for `name` (supporting both `HTTPMessage.get_all` and plain dicts)."""
    get_all = getattr(headers, "get_all", None)
    if callable(get_all):
        vals = get_all(name)
        return [str(v) for v in vals] if vals else []
    single = headers.get(name)
    return [str(single)] if single is not None else []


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


def is_allowed_loopback_headers(headers: Any, port: int) -> bool:
    """Reject missing or duplicate `Host` headers and require an allowed loopback `Host`."""
    hosts = _header_values(headers, "Host")
    if len(hosts) != 1:
        return False
    return is_allowed_loopback_host(hosts[0], port)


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


def _validate_transfer_encoding(headers: Any) -> tuple[int, str] | None:
    te_vals = _header_values(headers, "Transfer-Encoding")
    if not te_vals:
        return None
    if len(te_vals) > 1:
        return 413, "不支持流式分块请求体"
    tokens = [tok.strip().lower() for tok in te_vals[0].split(",") if tok.strip()]
    if tokens and any(tok != "identity" for tok in tokens):
        return 413, "不支持流式分块请求体"
    return None


def validate_empty_body_headers(headers: Any) -> tuple[int, str] | None:
    """Reject GET/HEAD requests carrying Transfer-Encoding or non-zero/invalid Content-Length."""
    if _header_values(headers, "Transfer-Encoding"):
        return 400, "GET/HEAD 请求不支持 Transfer-Encoding"
    cl_vals = _header_values(headers, "Content-Length")
    if not cl_vals:
        return None
    if len(cl_vals) > 1:
        return 400, "重复的 Content-Length"
    cleaned = cl_vals[0].strip()
    if not cleaned or not (cleaned.isascii() and cleaned.isdigit()):
        return 400, "无效的 Content-Length"
    if int(cleaned) != 0:
        return 400, "GET/HEAD 请求不允许携带请求体"
    return None


def _parse_strict_content_length(headers: Any, max_body_bytes: int) -> tuple[int, str, int]:
    cl_vals = _header_values(headers, "Content-Length")
    if not cl_vals:
        return 200, "", 0
    if len(cl_vals) > 1:
        return 400, "重复的 Content-Length", 0
    cleaned = cl_vals[0].strip()
    if not cleaned or not (cleaned.isascii() and cleaned.isdigit()):
        return 400, "无效的 Content-Length", 0
    length = int(cleaned)
    if length > max_body_bytes:
        return 413, "请求体超过 64KB 上限", 0
    return 200, "", length


def read_bounded_request_body(
    headers: Any,
    rfile: Any,
    *,
    max_body_bytes: int,
) -> tuple[int, str, bytes]:
    """Read request body up to `max_body_bytes`; return `(status, error_msg, body_bytes)`."""
    te_err = _validate_transfer_encoding(headers)
    if te_err is not None:
        return te_err[0], te_err[1], b""

    st, err, length = _parse_strict_content_length(headers, max_body_bytes)
    if st != 200 or length == 0:
        return st, err, b""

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
