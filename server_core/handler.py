"""Dashboard HTTP server container and clean route-dispatch handler."""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from server_core import api as sapi
from server_core import bundle as sbundle
from server_core import settings as ssettings
from server_core import support as sup
from server_core.http_base import SecureHttpHandler
from server_core.runtime import CollectRuntime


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
        write_offline: bool = True,
        runtime: CollectRuntime | None = None,
    ) -> None:
        self.collect_root = root_dir
        self.out_dir = (
            out_dir if out_dir is not None else Path(__file__).resolve().parent.parent / "data"
        ).resolve()
        self.write_offline = bool(write_offline)
        self.runtime = runtime
        self.last_sync_elapsed_ms: int | None = None
        super().__init__(server_address, RequestHandlerClass)

    def server_bind(self) -> None:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        super().server_bind()


class DashboardHandler(SecureHttpHandler):
    """Route-dispatch handler delegating HTTP verbs to focused read/write endpoints."""

    server: DashboardHTTPServer  # type: ignore[assignment]
    default_runtime: CollectRuntime | None = None

    def _runtime(self) -> CollectRuntime:
        rt = self.server.runtime or self.default_runtime
        if rt is None:
            raise RuntimeError("DashboardHandler requires a CollectRuntime instance")
        return rt

    # -- Read routes --------------------------------------------------------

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

        rt = self._runtime()
        res = sapi.execute_sqlite_api_request(
            path=path,
            raw_query=urllib.parse.urlsplit(self.path).query,
            route_kind=route_kind,
            conv_id=conv_id,
            if_none_match=self.headers.get("If-None-Match"),
            out_dir=self.server.out_dir,
            live_sync_ms=self.server.last_sync_elapsed_ms,
            get_module_and_sig=rt.get_module_and_sig,
            sleep_fn=self._sleep_fn(),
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

    def _serve_data_json(self, *, head_only: bool) -> None:
        if self._is_cross_site():
            self._send_json(403, {"ok": False, "error": "禁止跨站读取数据接口"}, head_only=head_only)
            return
        try:
            self._send_cached_file(
                self.server.out_dir / "data.json", "application/json; charset=utf-8", head_only=head_only
            )
        except FileNotFoundError:
            self._send_json(404, {"ok": False, "error": "data.json 不存在，请先执行同步"}, head_only=head_only)
        except Exception:
            self._log_exception("read data.json failed")
            self._send_json(500, {"ok": False, "error": "读取数据文件失败，请稍后重试"}, head_only=head_only)

    def _serve_static_or_bundle(self, path: str, *, head_only: bool) -> None:
        base_dir = self._runtime().base_dir
        sleep_fn = self._sleep_fn()
        if path in ("/assets/bundle.css", "/assets/bundle.js"):
            kind = "css" if path.endswith(".css") else "js"
            try:
                bundled = sbundle.get_bundled_resource(base_dir, kind, sleep_fn=sleep_fn)
            except Exception:
                self._log_exception(f"build bundle failed ({path})")
                self._send_json(500, {"ok": False, "error": "构建静态资源失败"}, head_only=head_only)
                return
            if bundled is None:
                self._send_json(404, {"ok": False, "error": "静态资源不存在"}, head_only=head_only)
                return
            self._send_cached_blob(bundled[0], bundled[1], head_only=head_only)
            return

        raw_query = urllib.parse.urlsplit(self.path).query
        if path in ("/", "/index.html"):
            html_kind = "raw_html" if "raw=1" in raw_query.split("&") else "html"
            try:
                bundled_html = sbundle.get_bundled_resource(base_dir, html_kind, sleep_fn=sleep_fn)
            except Exception:
                self._log_exception(f"assemble html failed ({path})")
                self._send_json(500, {"ok": False, "error": "构建页面资源失败"}, head_only=head_only)
                return
            if bundled_html is not None:
                self._send_cached_blob(bundled_html[0], bundled_html[1], head_only=head_only)
                return

        status, target, err_msg = sup.resolve_whitelisted_static(
            path,
            base_dir=base_dir,
            out_dir=self.server.out_dir,
            is_cross_site=self._is_cross_site(),
            sleep_fn=sleep_fn,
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

    def _handle_read_request(self, head_only: bool = False) -> None:
        if not self._validate_host(head_only=head_only):
            return
        path = self._request_path()
        if path == "/api/health":
            self._send_json(200, {"ok": True, "app": self._runtime().app_id}, head_only=head_only)
            return
        if self._handle_sqlite_api(path, head_only=head_only):
            return
        if path == "/api/data":
            self._serve_data_json(head_only=head_only)
            return
        if path == "/api/settings":
            if self._is_cross_site():
                self._send_json(403, {"ok": False, "error": "禁止跨站读取设置"}, head_only=head_only)
                return
            exists, settings = ssettings.read_settings(self.server.out_dir)
            self._send_json(200, {"ok": True, "exists": exists, "settings": settings}, head_only=head_only)
            return
        if path in ("/api/sync", "/api/pricing/sync"):
            self._send_json(
                405,
                {"ok": False, "error": f"请使用 POST 请求 {path}"},
                extra_headers={"Allow": "POST"},
                head_only=head_only,
            )
            return
        if path.startswith("/api/"):
            self._send_json(404, {"ok": False, "error": "未知接口"}, head_only=head_only)
            return
        self._serve_static_or_bundle(path, head_only=head_only)

    # -- Write routes -------------------------------------------------------

    def _handle_pricing_sync_post(self) -> None:
        if not self._validate_sync_origin():
            return
        body_ok, body_bytes = self._read_body()
        if not body_ok:
            return
        rt = self._runtime()
        if not rt.pricing_sync_lock.acquire(blocking=False):
            self._send_json(409, {"ok": False, "error": "价格同步进行中"})
            return
        result_payload: dict[str, Any] | None = None
        sync_failed = False
        try:
            families = sapi.parse_pricing_sync_families(body_bytes)
            result_payload = rt.sync_live_pricing(families)
        except Exception:
            sync_failed = True
            self._log_exception("pricing sync failed")
        finally:
            rt.pricing_sync_lock.release()

        if sync_failed or result_payload is None:
            self._send_json(500, {"ok": False, "error": "价格同步失败，请稍后重试"})
            return
        self._send_json(200 if result_payload.get("ok") else 502, result_payload)

    def _handle_settings_post(self) -> None:
        if not self._validate_sync_origin():
            return
        body_ok, body_bytes = self._read_body()
        if not body_ok:
            return
        try:
            parsed = json.loads(body_bytes.decode("utf-8")) if body_bytes.strip() else {}
            saved = ssettings.save_settings(self.server.out_dir, parsed)
        except (ValueError, UnicodeDecodeError) as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
            return
        except Exception:
            self._log_exception("save settings failed")
            self._send_json(500, {"ok": False, "error": "保存设置失败，请稍后重试"})
            return
        self._send_json(200, {"ok": True, "settings": saved})

    def _handle_sync_post(self) -> None:
        if not self._validate_sync_origin():
            return
        body_ok, body_bytes = self._read_body()
        if not body_ok:
            return

        raw_query = urllib.parse.urlsplit(self.path).query
        is_full = sapi.parse_sync_full_flag(raw_query, body_bytes)
        write_offline = sapi.parse_sync_offline_flag(
            raw_query, body_bytes, default=getattr(self.server, "write_offline", True)
        )
        sync_mode = "full" if is_full else "incremental"
        rt = self._runtime()
        if not rt.sync_lock.acquire(blocking=False):
            self._send_json(409, {"ok": False, "error": "同步进行中"})
            return

        result_payload: dict[str, Any] | None = None
        sync_failed = False
        sync_busy = False
        try:
            t0 = time.perf_counter()
            collect_kwargs: dict[str, Any] = {
                "root": self.server.collect_root,
                "out": self.server.out_dir,
                "verbose": False,
                "use_cache": not is_full,
            }
            if not write_offline:
                collect_kwargs["write_offline"] = False
            stats = rt.get_run_collect(sleep_fn=self._sleep_fn())(**collect_kwargs)
            duration_ms = int(round((time.perf_counter() - t0) * 1000))
            result_payload, elapsed_ms = sapi.finalize_sync_response(
                stats,
                sync_mode=sync_mode,
                duration_ms=duration_ms,
                out_dir=self.server.out_dir,
                get_module_and_sig=rt.get_module_and_sig,
                sleep_fn=self._sleep_fn(),
            )
            self.server.last_sync_elapsed_ms = elapsed_ms
            rt.last_sync_elapsed_ms = elapsed_ms
        except TimeoutError:
            sync_busy = True
            self._log_exception("sync lock timeout")
        except Exception:
            sync_failed = True
            self._log_exception("sync failed")
        finally:
            rt.sync_lock.release()

        if sync_busy:
            self._send_json(409, {"ok": False, "error": "已有外部采集任务正在进行，请稍后重试"})
            return
        if sync_failed or result_payload is None:
            self._send_json(500, {"ok": False, "error": "数据采集同步失败，请查看服务端日志"})
            return
        self._send_json(200, result_payload)

    # -- HTTP verb dispatch -------------------------------------------------

    def _handle_unsupported_method(self) -> None:
        if not self._validate_host():
            return
        ok, _ = self._read_body()
        if not ok:
            return
        req_path = self._request_path()
        if req_path in ("/api/sync", "/api/pricing/sync"):
            allow = "POST"
        elif req_path == "/api/settings":
            allow = "GET, HEAD, POST"
        else:
            allow = "GET, HEAD"
        self._send_json(405, {"ok": False, "error": f"不支持的请求方法: {self.command}"}, extra_headers={"Allow": allow})

    def do_GET(self) -> None:
        self._handle_read_request(head_only=False)

    def do_HEAD(self) -> None:
        self._handle_read_request(head_only=True)

    def do_POST(self) -> None:
        if not self._validate_host():
            return
        req_path = self._request_path()
        if req_path == "/api/pricing/sync":
            self._handle_pricing_sync_post()
        elif req_path == "/api/settings":
            self._handle_settings_post()
        elif req_path == "/api/sync":
            self._handle_sync_post()
        else:
            ok, _ = self._read_body()
            if ok:
                self._send_json(404, {"ok": False, "error": "未知接口"})

    def do_OPTIONS(self) -> None:
        self._handle_unsupported_method()

    def do_PUT(self) -> None:
        self._handle_unsupported_method()

    def do_DELETE(self) -> None:
        self._handle_unsupported_method()

    def do_PATCH(self) -> None:
        self._handle_unsupported_method()
