#!/usr/bin/env python3
"""Local HTTP static, SQLite query & sync server for Antigravity Token Dashboard.

Serves whitelisted assets on 127.0.0.1 only, enforces local Host / same-origin /
anti-XSSI checks, binds exclusively on Windows, safely hot-reloads collect.py +
collector/*.py under a reader-writer lock, provides gzip + ETag/304 + bounded API LRU
caching, and exposes `/api/health`, `/api/meta`, `/api/overview`, `/api/conversations`,
`/api/conversations/<id>`, `/api/export/conversations.csv`, `/api/data`, and `/api/sync`.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import collect as initial_collect_module  # noqa: E402
import server_api as sapi  # noqa: E402
import server_pricing as spricing  # noqa: E402
import server_support as sup  # noqa: E402

SYNC_LOCK = threading.Lock()
PRICING_SYNC_LOCK = threading.Lock()
COLLECT_PATH = BASE_DIR / "collect.py"
MAX_BODY_BYTES = 64 * 1024
REQUEST_TIMEOUT_SEC = 10
APP_ID = "antigravity-token-dashboard"

# Public compatibility aliases
COLLECTOR_SUBMODULE_ORDER = sup.COLLECTOR_SUBMODULE_ORDER
API_RESPONSE_CACHE = sup.API_RESPONSE_CACHE

_COLLECT_MODULE: Any = initial_collect_module
_COLLECT_STAT_SIG: tuple[tuple[str, int, int], ...] | None = sup.collect_watch_sig(COLLECT_PATH)
LAST_SYNC_ELAPSED_MS: int | None = None


def configure_stdio() -> None:
    """Safely configure UTF-8 stdout/stderr when streams exist (pythonw-safe)."""
    with sup.MODULE_RWLOCK.read():
        configure_fn = getattr(_COLLECT_MODULE, "configure_stdio", None)
    if callable(configure_fn):
        configure_fn()
        return
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _file_stat_sig(path: Path) -> tuple[int, int] | None:
    return sup.file_stat_sig(path, sleep_fn=time.sleep)


def _get_module_and_sig() -> tuple[Any, tuple[tuple[str, int, int], ...] | None]:
    return _COLLECT_MODULE, _COLLECT_STAT_SIG


def _get_run_collect() -> Any:
    """Return collect.run_collect, safely hot-reloading collect.py + collector/*.py on change.

    Must only be called while SYNC_LOCK is held. Compiles outside MODULE_RWLOCK so
    SyntaxErrors never stall readers, then swaps sys.modules + globals atomically under
    MODULE_RWLOCK.write() so concurrent GET threads never observe partially loaded modules.
    """
    global _COLLECT_MODULE, _COLLECT_STAT_SIG
    current_sig = sup.collect_watch_sig(COLLECT_PATH, sleep_fn=time.sleep)
    if current_sig is not None and current_sig != _COLLECT_STAT_SIG:
        bundle = sup.compile_isolated_collect_sources(COLLECT_PATH, current_sig, sleep_fn=time.sleep)
        with sup.MODULE_RWLOCK.write():
            new_mod = sup.exec_compiled_collect_module(bundle)
            _COLLECT_MODULE = new_mod
            _COLLECT_STAT_SIG = current_sig
            API_RESPONSE_CACHE.clear()
        return new_mod.run_collect
    with sup.MODULE_RWLOCK.read():
        return _COLLECT_MODULE.run_collect


class DashboardHTTPServer(ThreadingHTTPServer):
    """Multi-threaded local HTTP server bound exclusively to 127.0.0.1."""

    allow_reuse_address = os.name != "nt"
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        RequestHandlerClass: type[BaseHTTPRequestHandler],
        *,
        root_dir: str | None = None,
        out_dir: Path | None = None,
    ) -> None:
        self.collect_root = root_dir
        self.out_dir = (out_dir if out_dir is not None else BASE_DIR / "data").resolve()
        self.last_sync_elapsed_ms: int | None = None
        super().__init__(server_address, RequestHandlerClass)

    def server_bind(self) -> None:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        super().server_bind()


class DashboardHandler(BaseHTTPRequestHandler):
    """Serve whitelisted project static files, SQLite query APIs, and local sync."""

    protocol_version = "HTTP/1.1"
    timeout = REQUEST_TIMEOUT_SEC
    server: DashboardHTTPServer  # type: ignore[assignment]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._sent_header_keys: set[str] = set()
        super().__init__(*args, **kwargs)

    def handle_one_request(self) -> None:
        """Quietly close idle keep-alive / speculative pre-connect sockets on timeout."""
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
        super().send_response(code, message)

    def send_header(self, keyword: str, value: str) -> None:
        self._sent_header_keys.add(keyword.lower())
        super().send_header(keyword, value)

    def end_headers(self) -> None:
        if self.close_connection and "connection" not in self._sent_header_keys:
            super().send_header("Connection", "close")
        if "cache-control" not in self._sent_header_keys:
            super().send_header("Cache-Control", "no-store")
        if "cross-origin-resource-policy" not in self._sent_header_keys:
            super().send_header("Cross-Origin-Resource-Policy", "same-origin")
        if "x-content-type-options" not in self._sent_header_keys:
            super().send_header("X-Content-Type-Options", "nosniff")
        self._sent_header_keys = set()
        super().end_headers()

    def _actual_port(self) -> int:
        return int(self.server.server_address[1])

    def _request_path(self) -> str:
        return urllib.parse.urlsplit(self.path).path

    def _validate_host(self) -> bool:
        """Allow only loopback Host headers to prevent DNS rebinding."""
        if not sapi.is_allowed_loopback_host(self.headers.get("Host"), self._actual_port()):
            self.close_connection = True
            self._send_json(403, {"ok": False, "error": "禁止非法 Host 访问"}, extra_headers={"Connection": "close"})
            return False
        return True

    def _is_cross_site(self) -> bool:
        return sapi.is_cross_site_request(self.headers.get("Sec-Fetch-Site"))

    def _validate_sync_origin(self) -> bool:
        if self._is_cross_site():
            self.close_connection = True
            self._send_json(403, {"ok": False, "error": "禁止跨站同步请求"}, extra_headers={"Connection": "close"})
            return False
        if not sapi.is_allowed_sync_origin(self.headers.get("Origin"), self._actual_port()):
            self.close_connection = True
            self._send_json(403, {"ok": False, "error": "禁止非法 Origin 同步请求"}, extra_headers={"Connection": "close"})
            return False
        return True

    def _read_body(self) -> tuple[bool, bytes]:
        """Safely read a small request body up to MAX_BODY_BYTES; reject truncated bodies with 400."""
        status, err_msg, data = sapi.read_bounded_request_body(
            self.headers, self.rfile, max_body_bytes=MAX_BODY_BYTES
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

    def _send_empty(self, status: int, extra_headers: dict[str, str] | None = None) -> None:
        try:
            self.send_response(status)
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
        except TimeoutError as exc:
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
        except TimeoutError as exc:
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
        self._send_bytes(status, body, "application/json; charset=utf-8", extra_headers=extra_headers, head_only=head_only)

    def _send_cached_file(self, target: Path, content_type: str, *, head_only: bool = False) -> None:
        cached = sup.get_cached_file(target, content_type, sleep_fn=time.sleep)
        hdrs = {"Cache-Control": "no-cache", "ETag": cached.etag, "Vary": "Accept-Encoding"}
        if sup.etag_matches(self.headers.get("If-None-Match"), cached.etag):
            self._send_empty(304, extra_headers=hdrs)
            return
        if cached.gz is not None and sup.accepts_gzip(self.headers.get("Accept-Encoding")):
            hdrs["Content-Encoding"] = "gzip"
            body = cached.gz
        else:
            body = cached.raw
        self._send_bytes(200, body, content_type, extra_headers=hdrs, head_only=head_only)

    def _send_cached_api_entry(self, entry: sup.CachedApiResponse, *, head_only: bool = False) -> None:
        hdrs = {"Cache-Control": "no-cache", "ETag": entry.etag, "Vary": "Accept-Encoding"}
        for k, v in entry.extra_headers:
            hdrs[k] = v
        if sup.etag_matches(self.headers.get("If-None-Match"), entry.etag):
            self._send_empty(304, extra_headers={"Cache-Control": "no-cache", "ETag": entry.etag, "Vary": "Accept-Encoding"})
            return
        if entry.gz is not None and sup.accepts_gzip(self.headers.get("Accept-Encoding")):
            hdrs["Content-Encoding"] = "gzip"
            body = entry.gz
        else:
            body = entry.raw
        self._send_bytes(200, body, entry.content_type, extra_headers=hdrs, head_only=head_only)

    def _handle_sqlite_api(self, path: str, *, head_only: bool = False) -> bool:
        route_kind = sapi.match_sqlite_route(path)
        if not route_kind:
            return False
        if self._is_cross_site():
            self._send_json(403, {"ok": False, "error": "禁止跨站读取数据接口"}, head_only=head_only)
            return True

        conv_id = ""
        if route_kind == "detail":
            conv_id = urllib.parse.unquote(path[len("/api/conversations/") :])
            if not conv_id or "/" in conv_id or "\\" in conv_id or "\x00" in conv_id or ".." in conv_id:
                self._send_json(400, {"ok": False, "error": "无效的会话 ID"}, head_only=head_only)
                return True

        res = sapi.execute_sqlite_api_request(
            path=path,
            raw_query=urllib.parse.urlsplit(self.path).query,
            route_kind=route_kind,
            conv_id=conv_id,
            if_none_match=self.headers.get("If-None-Match"),
            out_dir=self.server.out_dir,
            live_sync_ms=self.server.last_sync_elapsed_ms,
            get_module_and_sig=_get_module_and_sig,
            sleep_fn=time.sleep,
            log_exception=self._log_exception,
        )
        if res.status == 304 and res.not_modified_etag is not None:
            self._send_empty(
                304,
                extra_headers={"Cache-Control": "no-cache", "ETag": res.not_modified_etag, "Vary": "Accept-Encoding"},
            )
        elif res.entry is not None:
            self._send_cached_api_entry(res.entry, head_only=head_only)
        else:
            self._send_json(res.status, {"ok": False, "error": res.error_msg}, head_only=head_only)
        return True

    def _log_exception(self, context: str) -> None:
        self.log_message("%s:\n%s", context, traceback.format_exc().rstrip())

    def _handle_read_request(self, head_only: bool = False) -> None:
        if not self._validate_host():
            return
        path = self._request_path()
        if path == "/api/health":
            self._send_json(200, {"ok": True, "app": APP_ID}, head_only=head_only)
            return
        if self._handle_sqlite_api(path, head_only=head_only):
            return
        if path == "/api/data":
            if self._is_cross_site():
                self._send_json(403, {"ok": False, "error": "禁止跨站读取数据接口"}, head_only=head_only)
                return
            try:
                self._send_cached_file(self.server.out_dir / "data.json", "application/json; charset=utf-8", head_only=head_only)
            except FileNotFoundError:
                self._send_json(404, {"ok": False, "error": "data.json 不存在，请先执行同步"}, head_only=head_only)
            except Exception:
                self._log_exception("read data.json failed")
                self._send_json(500, {"ok": False, "error": "读取数据文件失败，请稍后重试"}, head_only=head_only)
            return
        if path in ("/api/sync", "/api/pricing/sync"):
            self._send_json(405, {"ok": False, "error": f"请使用 POST 请求 {path}"}, extra_headers={"Allow": "POST"}, head_only=head_only)
            return
        if path.startswith("/api/"):
            self._send_json(404, {"ok": False, "error": "未知接口"}, head_only=head_only)
            return

        status, target, err_msg = sup.resolve_whitelisted_static(
            path,
            base_dir=BASE_DIR,
            out_dir=self.server.out_dir,
            is_cross_site=self._is_cross_site(),
            sleep_fn=time.sleep,
        )
        if status == 204:
            self._send_empty(204, extra_headers={"Cache-Control": "no-cache"})
            return
        if status != 200 or target is None:
            self._send_json(status, {"ok": False, "error": err_msg}, head_only=head_only)
            return
        try:
            self._send_cached_file(target, sup.guess_content_type(target), head_only=head_only)
        except Exception:
            self._log_exception("read static failed")
            self._send_json(500, {"ok": False, "error": "读取静态资源失败"}, head_only=head_only)

    def _handle_unsupported_method(self) -> None:
        if not self._validate_host():
            return
        ok, _ = self._read_body()
        if not ok:
            return
        allow = "POST" if self._request_path() in ("/api/sync", "/api/pricing/sync") else "GET, HEAD"
        self._send_json(405, {"ok": False, "error": f"不支持的请求方法: {self.command}"}, extra_headers={"Allow": allow})

    def do_GET(self) -> None:
        self._handle_read_request(head_only=False)

    def do_HEAD(self) -> None:
        self._handle_read_request(head_only=True)

    def do_OPTIONS(self) -> None:
        self._handle_unsupported_method()

    def do_PUT(self) -> None:
        self._handle_unsupported_method()

    def do_DELETE(self) -> None:
        self._handle_unsupported_method()

    def do_PATCH(self) -> None:
        self._handle_unsupported_method()

    def _handle_pricing_sync_post(self) -> None:
        if not self._validate_sync_origin():
            return
        body_ok, body_bytes = self._read_body()
        if not body_ok:
            return
        if not PRICING_SYNC_LOCK.acquire(blocking=False):
            self._send_json(409, {"ok": False, "error": "价格同步进行中"})
            return
        result_payload: dict[str, Any] | None = None
        sync_failed = False
        try:
            families = sapi.parse_pricing_sync_families(body_bytes)
            result_payload = spricing.sync_live_pricing(families)
        except Exception:
            sync_failed = True
            self._log_exception("pricing sync failed")
        finally:
            PRICING_SYNC_LOCK.release()

        if sync_failed or result_payload is None:
            self._send_json(500, {"ok": False, "error": "价格同步失败，请稍后重试"})
            return
        status = 200 if result_payload.get("ok") else 502
        self._send_json(status, result_payload)

    def do_POST(self) -> None:
        global LAST_SYNC_ELAPSED_MS
        if not self._validate_host():
            return
        req_path = self._request_path()
        if req_path == "/api/pricing/sync":
            self._handle_pricing_sync_post()
            return
        if req_path != "/api/sync":
            ok, _ = self._read_body()
            if ok:
                self._send_json(404, {"ok": False, "error": "未知接口"})
            return
        if not self._validate_sync_origin():
            return
        body_ok, body_bytes = self._read_body()
        if not body_ok:
            return

        is_full = sapi.parse_sync_full_flag(urllib.parse.urlsplit(self.path).query, body_bytes)
        sync_mode = "full" if is_full else "incremental"
        if not SYNC_LOCK.acquire(blocking=False):
            self._send_json(409, {"ok": False, "error": "同步进行中"})
            return

        result_payload: dict[str, Any] | None = None
        sync_failed = False
        sync_busy = False
        try:
            t0 = time.perf_counter()
            stats = _get_run_collect()(
                root=self.server.collect_root,
                out=self.server.out_dir,
                verbose=False,
                use_cache=not is_full,
            )
            duration_ms = int(round((time.perf_counter() - t0) * 1000))
            result_payload, elapsed_ms = sapi.finalize_sync_response(
                stats,
                sync_mode=sync_mode,
                duration_ms=duration_ms,
                out_dir=self.server.out_dir,
                get_module_and_sig=_get_module_and_sig,
                sleep_fn=time.sleep,
            )
            self.server.last_sync_elapsed_ms = elapsed_ms
            LAST_SYNC_ELAPSED_MS = elapsed_ms
        except TimeoutError:
            sync_busy = True
            self._log_exception("sync lock timeout")
        except Exception:
            sync_failed = True
            self._log_exception("sync failed")
        finally:
            SYNC_LOCK.release()

        if sync_busy:
            self._send_json(409, {"ok": False, "error": "已有外部采集任务正在进行，请稍后重试"})
            return
        if sync_failed or result_payload is None:
            self._send_json(500, {"ok": False, "error": "数据采集同步失败，请查看服务端日志"})
            return
        self._send_json(200, result_payload)

    def log_message(self, format: str, *args: Any) -> None:
        if sys.stderr is None:
            return
        try:
            msg = format % args
        except Exception:
            msg = str(format)
        try:
            print(f"[server] {self.address_string()} - {msg}", file=sys.stderr)
        except Exception:
            pass


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Local static, SQLite query & sync HTTP server for Antigravity Token Dashboard."
    )
    parser.add_argument("--port", type=int, default=8765, help="Port to listen on 127.0.0.1 (default: 8765)")
    parser.add_argument("--root", default=None, help="Optional Antigravity data root directory passed to collect.py")
    parser.add_argument("--out", default=None, help="Optional output directory for data files (default: ./data)")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open the dashboard in a web browser.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    args = parse_args(argv)
    out_dir = Path(args.out).expanduser().resolve() if args.out else (BASE_DIR / "data").resolve()
    try:
        httpd = DashboardHTTPServer(("127.0.0.1", args.port), DashboardHandler, root_dir=args.root, out_dir=out_dir)
    except OSError as exc:
        if sys.stderr is not None:
            print(f"[错误] 无法监听 127.0.0.1:{args.port}（端口可能已被占用）: {exc}", file=sys.stderr)
        return 1

    url = f"http://127.0.0.1:{httpd.server_address[1]}/index.html"
    if sys.stdout is not None:
        print(f"Antigravity Token Dashboard 本地服务已启动: {url}")
        print("按 Ctrl+C 或关闭窗口停止服务。")
    if not args.no_browser:
        timer = threading.Timer(0.25, lambda: webbrowser.open(url))
        timer.daemon = True
        timer.start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        if sys.stdout is not None:
            print("\n正在停止本地服务...")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
