"""Clean route-dispatch HTTP handler for Antigravity Token Dashboard."""

from __future__ import annotations

import time
import urllib.parse
from pathlib import Path
from typing import Any

from server_core import api as sapi
from server_core import bundle as sbundle
from server_core import cache as scache
from server_core import http_negotiation as hneg
from server_core import quota as squota
from server_core import request_guards as rguards
from server_core import settings as ssettings
from server_core.http_base import SecureHttpHandler
from server_core.http_server import (  # noqa: F401
    MAX_CONCURRENT_CONNECTIONS,
    DashboardHTTPServer,
)
from server_core.runtime import CollectRuntime


class DashboardHandler(SecureHttpHandler):
    """Route-dispatch handler delegating HTTP verbs to focused read/write endpoints."""

    server: DashboardHTTPServer  # type: ignore[assignment]
    default_runtime: CollectRuntime | None = None

    def _runtime(self) -> CollectRuntime:
        rt = self.server.runtime or self.default_runtime
        if rt is None:
            raise RuntimeError("DashboardHandler requires a CollectRuntime instance")
        return rt

    def _send_transient_busy(self, message: str, *, head_only: bool = False) -> None:
        self._send_json(503, {"ok": False, "error": message}, extra_headers={"Retry-After": "1"}, head_only=head_only)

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
            path=path, raw_query=urllib.parse.urlsplit(self.path).query,
            route_kind=route_kind, conv_id=conv_id,
            if_none_match=self.headers.get("If-None-Match"),
            out_dir=self.server.out_dir, live_sync_ms=self.server.last_sync_elapsed_ms,
            get_module_and_sig=rt.get_module_and_sig, sleep_fn=self._sleep_fn(),
            log_exception=self._log_exception,
        )
        if res.status == 304 and res.not_modified_etag is not None:
            hdrs = {"Cache-Control": "no-cache", "ETag": res.not_modified_etag, "Vary": "Accept-Encoding"}
            self._send_empty(304, extra_headers=hdrs)
        elif res.entry is not None:
            self._send_cached_api_entry(res.entry, head_only=head_only)
        elif res.status == 503:
            self._send_transient_busy(res.error_msg, head_only=head_only)
        else:
            self._send_json(res.status, {"ok": False, "error": res.error_msg}, head_only=head_only)
        return True

    def _fetch_bundle(self, base_dir: Path, kind: str, path: str, err_label: str, *, head_only: bool) -> tuple[bool, Any]:
        try:
            return True, sbundle.get_bundled_resource(base_dir, kind, sleep_fn=self._sleep_fn())
        except scache.TransientFileLockError:
            self._send_transient_busy("静态资源正在更新中，请稍后重试", head_only=head_only)
            return False, None
        except Exception:
            self._log_exception(f"{err_label} ({path})")
            msg = "构建页面资源失败" if "html" in kind else "构建静态资源失败"
            self._send_json(500, {"ok": False, "error": msg}, head_only=head_only)
            return False, None

    def _try_serve_bundled_route(self, base_dir: Path, path: str, *, head_only: bool) -> bool:
        if path in ("/assets/bundle.css", "/assets/bundle.js"):
            kind = "css" if path.endswith(".css") else "js"
            ok, bundled = self._fetch_bundle(base_dir, kind, path, "build bundle failed", head_only=head_only)
            if ok and bundled is None:
                self._send_json(404, {"ok": False, "error": "静态资源不存在"}, head_only=head_only)
            elif ok:
                self._send_cached_blob(bundled[0], bundled[1], head_only=head_only)
            return True

        if path not in ("/", "/index.html"):
            return False
        raw_query = urllib.parse.urlsplit(self.path).query
        html_kind = "raw_html" if "raw=1" in raw_query.split("&") else "html"
        ok, bundled_html = self._fetch_bundle(base_dir, html_kind, path, "assemble html failed", head_only=head_only)
        if not ok:
            return True
        if bundled_html is None:
            return False
        self._send_cached_blob(bundled_html[0], bundled_html[1], head_only=head_only)
        return True

    def _send_static_target(self, target: Path, *, head_only: bool) -> None:
        try:
            self._send_cached_file(target, hneg.guess_content_type(target), head_only=head_only)
        except Exception as exc:
            if scache.is_transient_win_lock(exc):
                self._send_transient_busy("静态资源正在更新中，请稍后重试", head_only=head_only)
                return
            self._log_exception("read static failed")
            self._send_json(500, {"ok": False, "error": "读取静态资源失败"}, head_only=head_only)

    def _serve_static_or_bundle(self, path: str, *, head_only: bool) -> None:
        base_dir = self._runtime().base_dir
        if self._try_serve_bundled_route(base_dir, path, head_only=head_only):
            return
        status, target, err_msg = hneg.resolve_whitelisted_static(
            path, base_dir=base_dir, sleep_fn=self._sleep_fn(),
        )
        if status == 204:
            self._send_empty(204, extra_headers={"Cache-Control": "no-cache"})
            return
        if status == 503:
            self._send_transient_busy(err_msg, head_only=head_only)
            return
        if status != 200 or target is None:
            self._send_json(status, {"ok": False, "error": err_msg}, head_only=head_only)
            return
        self._send_static_target(target, head_only=head_only)

    def _handle_health_get(self, *, head_only: bool) -> None:
        if self._is_cross_site():
            self._send_json(403, {"ok": False, "error": "禁止跨站访问健康检查"}, head_only=head_only)
            return
        payload: dict[str, Any] = {"ok": True, "app": self._runtime().app_id}
        if getattr(self.server, "startup_syncing", False):
            payload["starting"] = True
        self._send_json(200, payload, head_only=head_only)

    def _handle_settings_get(self, *, head_only: bool) -> None:
        if self._is_cross_site():
            self._send_json(403, {"ok": False, "error": "禁止跨站读取设置"}, head_only=head_only)
            return
        exists, settings = ssettings.read_settings(self.server.out_dir)
        self._send_json(200, {"ok": True, "exists": exists, "settings": settings}, head_only=head_only)

    def _handle_quota_get(self, *, head_only: bool) -> None:
        if self._is_cross_site():
            self._send_json(403, {"ok": False, "error": "禁止跨站读取账户额度"}, head_only=head_only)
            return
        try:
            payload = squota.get_quota_snapshot(self.server.out_dir)
        except Exception:
            self._log_exception("quota get failed")
            self._send_json(
                500,
                {"ok": False, "error": "读取账户额度失败，请稍后重试"},
                extra_headers={"Cache-Control": "no-store"},
                head_only=head_only,
            )
            return
        self._send_json(200, payload, extra_headers={"Cache-Control": "no-store"}, head_only=head_only)

    def _handle_read_request(self, head_only: bool = False) -> None:
        if not self._validate_host(head_only=head_only):
            return
        framing_err = rguards.validate_empty_body_headers(self.headers)
        if framing_err is not None:
            self.close_connection = True
            self._send_json(
                framing_err[0],
                {"ok": False, "error": framing_err[1]},
                extra_headers={"Connection": "close"},
                head_only=head_only,
            )
            return
        path = self._request_path()
        if path == "/api/health":
            self._handle_health_get(head_only=head_only)
            return
        if self._handle_sqlite_api(path, head_only=head_only):
            return
        if path == "/api/settings":
            self._handle_settings_get(head_only=head_only)
            return
        if path == "/api/quota":
            self._handle_quota_get(head_only=head_only)
            return
        if path in ("/api/sync", "/api/pricing/sync", "/api/quota/refresh"):
            self._send_json(
                405, {"ok": False, "error": f"请使用 POST 请求 {path}"},
                extra_headers={"Allow": "POST"}, head_only=head_only,
            )
            return
        if path.startswith("/api/"):
            self._send_json(404, {"ok": False, "error": "未知接口"}, head_only=head_only)
            return
        self._serve_static_or_bundle(path, head_only=head_only)

    # -- Write routes -------------------------------------------------------

    def _handle_pricing_sync_post(self) -> None:
        body_ok, body_bytes = self._read_post_body_guarded()
        if not body_ok:
            return
        try:
            families = sapi.parse_pricing_sync_families(body_bytes)
        except ValueError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
            return

        rt = self._runtime()
        if not rt.pricing_sync_lock.acquire(blocking=False):
            self._send_json(409, {"ok": False, "error": "价格同步进行中"})
            return
        try:
            result_payload = rt.sync_live_pricing(families)
        except Exception:
            self._log_exception("pricing sync failed")
            self._send_json(500, {"ok": False, "error": "价格同步失败，请稍后重试"})
            return
        finally:
            rt.pricing_sync_lock.release()
        self._send_json(200 if result_payload.get("ok") else 502, result_payload)

    def _handle_quota_refresh_post(self) -> None:
        body_ok, body_bytes = self._read_post_body_guarded()
        if not body_ok:
            return
        raw_query = urllib.parse.urlsplit(self.path).query
        try:
            async_mode, force = rguards.parse_quota_refresh_flags(raw_query, body_bytes)
        except ValueError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
            return
        try:
            payload = squota.refresh_quota(self.server.out_dir, async_mode=async_mode, force=force)
        except Exception:
            self._log_exception("quota refresh failed")
            self._send_json(
                500,
                {"ok": False, "error": "刷新账户额度失败，请稍后重试"},
                extra_headers={"Cache-Control": "no-store"},
            )
            return
        self._send_json(200, payload, extra_headers={"Cache-Control": "no-store"})

    def _handle_settings_post(self) -> None:
        body_ok, body_bytes = self._read_post_body_guarded()
        if not body_ok:
            return
        try:
            saved = ssettings.save_settings(self.server.out_dir, sapi.parse_json_object_body(body_bytes))
        except ValueError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
            return
        except Exception as exc:
            if scache.is_transient_win_lock(exc):
                self._send_transient_busy("配置文件正被占用，请稍后重试")
                return
            self._log_exception("save settings failed")
            self._send_json(500, {"ok": False, "error": "保存设置失败，请稍后重试"})
            return
        self._send_json(200, {"ok": True, "settings": saved})

    def _execute_collect_sync_locked(self, rt: CollectRuntime, *, is_full: bool) -> dict[str, Any]:
        t0 = time.perf_counter()
        collect_kwargs: dict[str, Any] = {
            "root": self.server.collect_root, "out": self.server.out_dir,
            "verbose": False, "use_cache": not is_full,
        }
        stats = rt.get_run_collect(sleep_fn=self._sleep_fn())(**collect_kwargs)
        duration_ms = int(round((time.perf_counter() - t0) * 1000))
        payload, elapsed_ms = sapi.finalize_sync_response(
            stats, sync_mode="full" if is_full else "incremental",
            duration_ms=duration_ms, out_dir=self.server.out_dir,
            get_module_and_sig=rt.get_module_and_sig, sleep_fn=self._sleep_fn(),
        )
        self.server.last_sync_elapsed_ms = elapsed_ms
        rt.last_sync_elapsed_ms = elapsed_ms
        return payload

    def _handle_sync_post(self) -> None:
        body_ok, body_bytes = self._read_post_body_guarded()
        if not body_ok:
            return
        raw_query = urllib.parse.urlsplit(self.path).query
        try:
            is_full = sapi.parse_sync_full_flag(raw_query, body_bytes)
        except ValueError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
            return

        rt = self._runtime()
        if not rt.sync_lock.acquire(blocking=False):
            self._send_json(409, {"ok": False, "error": "同步进行中"})
            return
        try:
            result_payload = self._execute_collect_sync_locked(rt, is_full=is_full)
        except TimeoutError:
            self._log_exception("sync lock timeout")
            self._send_json(409, {"ok": False, "error": "已有外部采集任务正在进行，请稍后重试"})
            return
        except FileNotFoundError as exc:
            self.log_message("sync source root missing: %s", exc)
            err_code = "MISSING_CUSTOM_ROOT" if self.server.collect_root else "MISSING_DEFAULT_ROOT"
            self._send_json(
                422,
                {
                    "ok": False,
                    "code": err_code,
                    "error": "未检测到本地 Antigravity 会话数据目录，请先运行 Antigravity 或通过 --root 指定路径",
                },
            )
            return
        except Exception:
            self._log_exception("sync failed")
            self._send_json(500, {"ok": False, "error": "数据采集同步失败，请查看服务端日志"})
            return
        finally:
            rt.sync_lock.release()
        self._send_json(200, result_payload)

    # -- HTTP verb dispatch -------------------------------------------------

    def _handle_unsupported_method(self) -> None:
        if not self._validate_host():
            return
        ok, _ = self._read_body()
        if not ok:
            return
        req_path = self._request_path()
        allow = "POST" if req_path in ("/api/sync", "/api/pricing/sync", "/api/quota/refresh") else ("GET, HEAD, POST" if req_path == "/api/settings" else "GET, HEAD")
        self._send_json(405, {"ok": False, "error": f"不支持的请求方法: {self.command}"}, extra_headers={"Allow": allow})

    def do_GET(self) -> None:
        self._handle_read_request(head_only=False)

    def do_HEAD(self) -> None:
        self._handle_read_request(head_only=True)

    def do_POST(self) -> None:
        if not self._validate_host():
            return
        post_routes = {
            "/api/pricing/sync": self._handle_pricing_sync_post,
            "/api/quota/refresh": self._handle_quota_refresh_post,
            "/api/settings": self._handle_settings_post,
            "/api/sync": self._handle_sync_post,
        }
        handler_fn = post_routes.get(self._request_path())
        if handler_fn is not None:
            handler_fn()
            return
        if self._read_body()[0]:
            self._send_json(404, {"ok": False, "error": "未知接口"})

    def do_OPTIONS(self) -> None: self._handle_unsupported_method()
    def do_PUT(self) -> None: self._handle_unsupported_method()
    def do_DELETE(self) -> None: self._handle_unsupported_method()
    def do_PATCH(self) -> None: self._handle_unsupported_method()
