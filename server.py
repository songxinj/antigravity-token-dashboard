#!/usr/bin/env python3
"""Local HTTP static, SQLite query & sync server CLI entrypoint for Antigravity Token Dashboard.

Delegates transport, security headers, routing, bundling, settings persistence, pricing sync,
and hot-reload coordination to the modular `server_core/` package.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import collect as initial_collect_module  # noqa: E402
from server_core import api as sapi  # noqa: E402
from server_core import pricing as spricing  # noqa: E402
from server_core import support as sup  # noqa: E402
from server_core.handler import (  # noqa: E402
    DashboardHandler as _BaseDashboardHandler,
    DashboardHTTPServer,
)
from server_core.http_base import (  # noqa: E402
    DEFAULT_CSP,
    MAX_BODY_BYTES,
    REQUEST_TIMEOUT_SEC,
)
from server_core.runtime import CollectRuntime  # noqa: E402

APP_ID = "antigravity-token-dashboard"
COLLECT_PATH = BASE_DIR / "collect.py"

# Public compatibility aliases
COLLECTOR_SUBMODULE_ORDER = sup.COLLECTOR_SUBMODULE_ORDER
API_RESPONSE_CACHE = sup.API_RESPONSE_CACHE


class _CompatRuntime(CollectRuntime):
    """Single runtime binding server-module patch points into CollectRuntime for tests & CLI."""

    @property
    def base_dir(self) -> Path:  # type: ignore[override]
        return BASE_DIR

    @base_dir.setter
    def base_dir(self, _value: Path) -> None:
        pass

    @property
    def collect_path(self) -> Path:  # type: ignore[override]
        return COLLECT_PATH

    @collect_path.setter
    def collect_path(self, _value: Path) -> None:
        pass

    def get_module_and_sig(self) -> tuple[Any, tuple[tuple[str, int, int], ...] | None]:
        return _get_module_and_sig()

    def get_run_collect(self, *, sleep_fn: Any = time.sleep, on_swap: Any = None) -> Any:
        _ = on_swap
        return _get_run_collect(sleep_fn=sleep_fn)

    def sync_live_pricing(self, families: list[str]) -> dict[str, Any]:
        return spricing.sync_live_pricing(families)


_RUNTIME = _CompatRuntime(
    base_dir=BASE_DIR,
    collect_path=COLLECT_PATH,
    initial_module=initial_collect_module,
    app_id=APP_ID,
)
_COMPAT_RUNTIME = _RUNTIME

SYNC_LOCK = _RUNTIME.sync_lock
PRICING_SYNC_LOCK = _RUNTIME.pricing_sync_lock
_COLLECT_MODULE: Any = _RUNTIME.collect_module
_COLLECT_STAT_SIG: tuple[tuple[str, int, int], ...] | None = _RUNTIME.collect_stat_sig


def configure_stdio() -> None:
    """Safely configure UTF-8 stdout/stderr when streams exist (pythonw-safe)."""
    with sup.MODULE_RWLOCK.read():
        configure_fn = getattr(_COLLECT_MODULE, "configure_stdio", None)
    if callable(configure_fn):
        configure_fn()
        return
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None) if stream is not None else None
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _file_stat_sig(path: Path) -> tuple[int, int] | None:
    return sup.file_stat_sig(path, sleep_fn=time.sleep)


def _get_module_and_sig() -> tuple[Any, tuple[tuple[str, int, int], ...] | None]:
    return _COLLECT_MODULE, _COLLECT_STAT_SIG


def _sync_module_globals(new_mod: Any, new_sig: tuple[tuple[str, int, int], ...]) -> None:
    """Update module-level compatibility globals atomically while MODULE_RWLOCK.write() is held."""
    global _COLLECT_MODULE, _COLLECT_STAT_SIG
    _COLLECT_MODULE = new_mod
    _COLLECT_STAT_SIG = new_sig


def _get_run_collect(*, sleep_fn: Any = time.sleep) -> Any:
    """Hot-reload `collect.py` + `collector/**/*.py` atomically and return `run_collect`."""
    _RUNTIME.collect_module = _COLLECT_MODULE
    _RUNTIME.collect_stat_sig = _COLLECT_STAT_SIG
    return CollectRuntime.get_run_collect(_RUNTIME, sleep_fn=sleep_fn, on_swap=_sync_module_globals)


class DashboardHandler(_BaseDashboardHandler):
    """Default handler wired to this module's runtime instance."""

    default_runtime = _RUNTIME

    def _sleep_fn(self) -> Any:
        return time.sleep


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Local static, SQLite query & sync HTTP server for Antigravity Token Dashboard."
    )
    parser.add_argument("--port", type=int, default=8765, help="Port to listen on 127.0.0.1 (default: 8765)")
    parser.add_argument("--root", default=None, help="Optional Antigravity data root directory passed to collect.py")
    parser.add_argument("--out", default=None, help="Optional output directory for data files (default: ./data)")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open the dashboard in a web browser.")
    parser.add_argument(
        "--sync-on-start",
        action="store_true",
        help="Run an in-process incremental sync after binding the port and before opening the browser.",
    )
    parser.add_argument(
        "--allow-missing-default-root",
        action="store_true",
        help="With --sync-on-start, launch in empty mode if the default Antigravity data directory does not exist.",
    )
    return parser.parse_args(argv)


def _safe_print(message: str, *, file: Any = None, flush: bool = False) -> None:
    """Write text safely even on non-UTF-8 (e.g. English Windows cp1252) streams."""
    stream = sys.stdout if file is None else file
    if stream is None:
        return
    try:
        print(message, file=stream, flush=flush)
    except UnicodeEncodeError:
        enc = getattr(stream, "encoding", None) or "ascii"
        try:
            fallback = message.encode(enc, errors="replace").decode(enc, errors="replace")
            print(fallback, file=stream, flush=flush)
        except OSError:
            pass
    except OSError:
        pass


def _handle_startup_sync_error(exc: Exception, args: argparse.Namespace) -> bool:
    """Return True to continue in empty mode, or log error and return False to abort startup."""
    if isinstance(exc, FileNotFoundError) and args.allow_missing_default_root and not args.root:
        _safe_print(
            "[提示] 暂未检测到本地 Antigravity 会话目录（~/.gemini/antigravity*），"
            "跳过初始采集并以空面板模式启动服务。",
            flush=True,
        )
        return True
    _safe_print(f"[错误] 初始采集失败: {exc}", file=sys.stderr)
    return False


def _run_startup_sync(httpd: DashboardHTTPServer, args: argparse.Namespace) -> bool:
    """Execute one in-process incremental sync right after binding the port (avoids a second Python spawn)."""
    _safe_print("[信息] 正在执行初始增量同步...", flush=True)
    collect_kwargs: dict[str, Any] = {
        "root": args.root,
        "out": httpd.out_dir,
        "verbose": False,
        "use_cache": True,
    }
    t0 = time.perf_counter()
    with _RUNTIME.sync_lock:
        try:
            stats = _get_run_collect()(**collect_kwargs)
        except Exception as exc:
            return _handle_startup_sync_error(exc, args)
        duration_ms = int(round((time.perf_counter() - t0) * 1000))
        payload, elapsed_ms = sapi.finalize_sync_response(
            stats,
            sync_mode="incremental",
            duration_ms=duration_ms,
            out_dir=httpd.out_dir,
            get_module_and_sig=_get_module_and_sig,
        )
        httpd.last_sync_elapsed_ms = elapsed_ms
        _RUNTIME.last_sync_elapsed_ms = elapsed_ms
    _safe_print(
        f"[信息] 初始增量同步完成：records={payload['records']}, elapsed={elapsed_ms}ms, "
        f"cache={payload['cache_hits']}/{payload['cache_misses']}",
        flush=True,
    )
    return True


def _try_open_wsl_browser(url: str) -> bool:
    if not (os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP")):
        return False
    for opener in ("wslview", "explorer.exe"):
        exe = shutil.which(opener)
        if exe:
            subprocess.Popen(
                [exe, url],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
    return False


def _open_browser_quietly(url: str) -> None:
    try:
        is_unix = sys.platform.startswith(("linux", "freebsd", "openbsd"))
        has_gui = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
        if is_unix and not has_gui:
            _try_open_wsl_browser(url)
            return
        webbrowser.open(url)
    except Exception:
        pass


def _serve_with_startup_sync(httpd: DashboardHTTPServer, args: argparse.Namespace) -> int:
    """Answer `/api/health` immediately during `--sync-on-start` so concurrent probes never false-fail."""
    httpd.startup_syncing = bool(args.sync_on_start)
    serve_thread = threading.Thread(
        target=httpd.serve_forever,
        kwargs={"poll_interval": 0.1},
        name="dashboard-http-accept",
        daemon=True,
    )
    serve_thread.start()
    try:
        if args.sync_on_start:
            if not _run_startup_sync(httpd, args):
                return 1
            httpd.startup_syncing = False

        url = f"http://127.0.0.1:{httpd.server_address[1]}/"
        _safe_print(f"Antigravity Token Dashboard 本地服务已启动: {url}")
        _safe_print("按 Ctrl+C 或关闭窗口停止服务。")
        if not args.no_browser:
            timer = threading.Timer(0.25, lambda: _open_browser_quietly(url))
            timer.daemon = True
            timer.start()
        while serve_thread.is_alive():
            serve_thread.join(timeout=0.25)
    except KeyboardInterrupt:
        _safe_print("\n正在停止本地服务...")
    finally:
        httpd.startup_syncing = False
        httpd.shutdown()
        serve_thread.join(timeout=2.0)
        httpd.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    args = parse_args(argv)
    if not (0 <= int(args.port) <= 65535):
        _safe_print(f"[错误] 无效端口 {args.port}（允许范围 0-65535）", file=sys.stderr)
        return 1
    raw_out = os.path.expanduser(args.out) if (args.out and str(args.out).startswith("~")) else args.out
    out_dir = Path(raw_out).resolve() if raw_out else (BASE_DIR / "data").resolve()
    try:
        httpd = DashboardHTTPServer(
            ("127.0.0.1", args.port),
            DashboardHandler,
            root_dir=args.root,
            out_dir=out_dir,
            runtime=_RUNTIME,
        )
    except (OSError, OverflowError, ValueError) as exc:
        _safe_print(f"[错误] 无法监听 127.0.0.1:{args.port}（端口可能已被占用）: {exc}", file=sys.stderr)
        return 1
    return _serve_with_startup_sync(httpd, args)


if __name__ == "__main__":
    raise SystemExit(main())
