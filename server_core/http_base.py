"""HTTP/1.1 transport, security guards, and cached/gzip response primitives."""

from __future__ import annotations

import json
import socket
import sys
import time
import traceback
import urllib.parse
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

from server_core import cache as scache
from server_core import http_negotiation as hneg
from server_core import request_guards as rguards

MAX_BODY_BYTES = 64 * 1024
REQUEST_TIMEOUT_SEC = 10
DEFAULT_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)


class SecureHttpHandler(BaseHTTPRequestHandler):
    """Base HTTP/1.1 handler owning connection hygiene, security headers, and response I/O."""

    protocol_version = "HTTP/1.1"
    timeout = REQUEST_TIMEOUT_SEC
    max_body_bytes = MAX_BODY_BYTES
    default_csp = DEFAULT_CSP

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._sent_header_keys: set[str] = set()
        self._sent_response = False
        super().__init__(*args, **kwargs)

    def _sleep_fn(self) -> Callable[[float], None]:
        return time.sleep

    def handle_one_request(self) -> None:
        """Quietly close idle keep-alive / speculative pre-connect sockets on timeout."""
        self._sent_response = False
        peek = getattr(self.rfile, "peek", None)
        if callable(peek):
            try:
                if not peek(1):
                    self.close_connection = True
                    return
            except (TimeoutError, ConnectionResetError, ConnectionAbortedError, BrokenPipeError, OSError):
                self.close_connection = True
                return
        super().handle_one_request()

    def send_response(self, code: int, message: str | None = None) -> None:
        self._sent_header_keys = set()
        self._sent_response = True
        super().send_response(code, message)

    def finish(self) -> None:
        """Flush response and perform bounded RFC 7230 §6.6 half-close drain to avoid TCP RST."""
        super().finish()
        if not (self.close_connection and self._sent_response):
            return
        sock = getattr(self, "connection", None)
        if sock is None:
            return
        try:
            sock.shutdown(socket.SHUT_WR)
        except OSError:
            return
        deadline = time.monotonic() + 0.05
        drained = 0
        try:
            while drained < 16384:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                sock.settimeout(remaining)
                chunk = sock.recv(4096)
                if not chunk:
                    break
                drained += len(chunk)
        except OSError:
            pass

    def send_header(self, keyword: str, value: str) -> None:
        self._sent_header_keys.add(keyword.lower())
        super().send_header(keyword, value)

    def end_headers(self) -> None:
        defaults = (
            ("cache-control", "Cache-Control", "no-store"),
            ("cross-origin-resource-policy", "Cross-Origin-Resource-Policy", "same-origin"),
            ("x-content-type-options", "X-Content-Type-Options", "nosniff"),
            ("x-frame-options", "X-Frame-Options", "DENY"),
            ("referrer-policy", "Referrer-Policy", "no-referrer"),
            ("content-security-policy", "Content-Security-Policy", self.default_csp),
        )
        if self.close_connection and "connection" not in self._sent_header_keys:
            super().send_header("Connection", "close")
        for key_l, header_name, value in defaults:
            if key_l not in self._sent_header_keys:
                super().send_header(header_name, value)
        self._sent_header_keys = set()
        super().end_headers()

    def _actual_port(self) -> int:
        return int(self.server.server_address[1])

    def _request_path(self) -> str:
        return urllib.parse.urlsplit(self.path).path

    def _validate_host(self, *, head_only: bool = False) -> bool:
        """Allow only a single loopback Host header to prevent DNS rebinding."""
        if not rguards.is_allowed_loopback_headers(self.headers, self._actual_port()):
            self.close_connection = True
            self._send_json(
                403,
                {"ok": False, "error": "禁止非法 Host 访问"},
                extra_headers={"Connection": "close"},
                head_only=head_only,
            )
            return False
        return True

    def _is_cross_site(self) -> bool:
        return rguards.is_cross_site_request(self.headers.get("Sec-Fetch-Site"))

    def _validate_sync_origin(self) -> bool:
        if self._is_cross_site():
            self.close_connection = True
            self._send_json(403, {"ok": False, "error": "禁止跨站同步请求"}, extra_headers={"Connection": "close"})
            return False
        if not rguards.is_allowed_sync_origin(self.headers.get("Origin"), self._actual_port()):
            self.close_connection = True
            self._send_json(403, {"ok": False, "error": "禁止非法 Origin 同步请求"}, extra_headers={"Connection": "close"})
            return False
        return True

    def _validate_post_content_type(self) -> bool:
        """Require `Content-Type: application/json` when both `Origin` and `Sec-Fetch-Site` are absent."""
        has_origin = bool((self.headers.get("Origin") or "").strip())
        has_sfs = bool((self.headers.get("Sec-Fetch-Site") or "").strip())
        if has_origin or has_sfs:
            return True
        if rguards.is_json_content_type(self.headers.get("Content-Type")):
            return True
        self.close_connection = True
        self._send_json(
            415,
            {"ok": False, "error": "缺少 Origin 或 Sec-Fetch-Site 时必须指定 Content-Type: application/json"},
            extra_headers={"Connection": "close"},
        )
        return False

    def _read_body(self) -> tuple[bool, bytes]:
        """Safely read a small request body up to `max_body_bytes`; reject truncated bodies with 400."""
        status, err_msg, data = rguards.read_bounded_request_body(
            self.headers, self.rfile, max_body_bytes=self.max_body_bytes
        )
        if status == 200:
            return True, data
        self.close_connection = True
        if status == 408:
            self.log_error("Request timed out while reading body: %s", err_msg.removeprefix("TIMEOUT:"))
            self._send_json(408, {"ok": False, "error": "读取请求超时"}, extra_headers={"Connection": "close"})
        elif status > 0:
            self._send_json(status, {"ok": False, "error": err_msg}, extra_headers={"Connection": "close"})
        return False, b""

    def _read_post_body_guarded(self) -> tuple[bool, bytes]:
        """Validate CSRF origin headers, read bounded POST body, and enforce JSON Content-Type fallback."""
        if not self._validate_sync_origin():
            return False, b""
        body_ok, body_bytes = self._read_body()
        if not body_ok:
            return False, b""
        if not self._validate_post_content_type():
            return False, b""
        return True, body_bytes

    def _send_empty(self, status: int, extra_headers: dict[str, str] | None = None) -> None:
        try:
            self.send_response(status)
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
        except (TimeoutError, socket.timeout) as exc:
            self.log_error("Request timed out while writing response: %r", exc)
            self.close_connection = True
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
            self.close_connection = True

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        extra_headers: dict[str, str] | None = None,
        head_only: bool = False,
    ) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            if not head_only and body:
                self.wfile.write(body)
        except (TimeoutError, socket.timeout) as exc:
            self.log_error("Request timed out while writing response: %r", exc)
            self.close_connection = True
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
            self.close_connection = True

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        extra_headers: dict[str, str] | None = None,
        head_only: bool = False,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send_bytes(
            status, body, "application/json; charset=utf-8", extra_headers=extra_headers, head_only=head_only
        )

    def _send_cached_blob(self, cached: scache.CachedFile, content_type: str, *, head_only: bool = False) -> None:
        hdrs = {"Cache-Control": "no-cache", "ETag": cached.etag, "Vary": "Accept-Encoding"}
        if hneg.etag_matches(self.headers.get("If-None-Match"), cached.etag):
            self._send_empty(304, extra_headers=hdrs)
            return
        if cached.gz is not None and hneg.accepts_gzip(self.headers.get("Accept-Encoding")):
            hdrs["Content-Encoding"] = "gzip"
            body = cached.gz
        else:
            body = cached.raw
        self._send_bytes(200, body, content_type, extra_headers=hdrs, head_only=head_only)

    def _send_cached_file(self, target: Path, content_type: str, *, head_only: bool = False) -> None:
        cached = scache.get_cached_file(target, content_type, sleep_fn=self._sleep_fn())
        self._send_cached_blob(cached, content_type, head_only=head_only)

    def _send_cached_api_entry(self, entry: scache.CachedApiResponse, *, head_only: bool = False) -> None:
        hdrs = {"Cache-Control": "no-cache", "ETag": entry.etag, "Vary": "Accept-Encoding"}
        for k, v in entry.extra_headers:
            hdrs[k] = v
        if hneg.etag_matches(self.headers.get("If-None-Match"), entry.etag):
            self._send_empty(
                304, extra_headers={"Cache-Control": "no-cache", "ETag": entry.etag, "Vary": "Accept-Encoding"}
            )
            return
        if entry.gz is not None and hneg.accepts_gzip(self.headers.get("Accept-Encoding")):
            hdrs["Content-Encoding"] = "gzip"
            body = entry.gz
        else:
            body = entry.raw
        self._send_bytes(200, body, entry.content_type, extra_headers=hdrs, head_only=head_only)

    def _log_exception(self, context: str) -> None:
        self.log_message("%s:\n%s", context, traceback.format_exc().rstrip())

    def log_message(self, format: str, *args: Any) -> None:
        if sys.stderr is None:
            return
        try:
            msg = format % args
        except (TypeError, ValueError):
            msg = str(format)
        text = f"[server] {self.address_string()} - {msg}"
        try:
            print(text, file=sys.stderr)
        except UnicodeEncodeError:
            enc = getattr(sys.stderr, "encoding", None) or "ascii"
            try:
                print(text.encode(enc, errors="replace").decode(enc, errors="replace"), file=sys.stderr)
            except OSError:
                pass
        except OSError:
            pass
