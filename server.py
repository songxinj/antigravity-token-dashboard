#!/usr/bin/env python3
"""Local HTTP static, SQLite query & sync server CLI entrypoint for Antigravity Token Dashboard.

Delegates transport, security headers, routing, bundling, settings persistence, pricing sync,
and hot-reload coordination to the modular `server_core/` package.
"""

from __future__ import annotations

import argparse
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

_RUNTIME = CollectRuntime(
    base_dir=BASE_DIR,
    collect_path=COLLECT_PATH,
    initial_module=initial_collect_module,
    app_id=APP_ID,
)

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


def _sync_module_globals(new_mod: Any, new_sig: tuple[tuple[str, int, int], ...]) -> None:
    """Update module-level compatibility globals atomically while MODULE_RWLOCK.write() is held."""
    global _COLLECT_MODULE, _COLLECT_STAT_SIG
    _COLLECT_MODULE = new_mod
    _COLLECT_STAT_SIG = new_sig


def _get_run_collect(*, sleep_fn: Any = time.sleep) -> Any:
    """Hot-reload `collect.py` + `collector/*.py` atomically and return `run_collect`."""
    _RUNTIME.collect_path = COLLECT_PATH
    _RUNTIME.collect_module = _COLLECT_MODULE
    _RUNTIME.collect_stat_sig = _COLLECT_STAT_SIG
    return _RUNTIME.get_run_collect(sleep_fn=sleep_fn, on_swap=_sync_module_globals)


class _CompatRuntime(CollectRuntime):
    """Thin adapter binding server-module patch points into CollectRuntime for tests & CLI."""

    @property
    def base_dir(self) -> Path:  # type: ignore[override]
        return BASE_DIR

    @base_dir.setter
    def base_dir(self, _value: Path) -> None:
        pass

    def get_module_and_sig(self) -> tuple[Any, tuple[tuple[str, int, int], ...] | None]:
        return _get_module_and_sig()

    def get_run_collect(self, *, sleep_fn: Any = time.sleep, on_swap: Any = None) -> Any:
        return _get_run_collect(sleep_fn=sleep_fn)

    def sync_live_pricing(self, families: list[str]) -> dict[str, Any]:
        return spricing.sync_live_pricing(families)


_COMPAT_RUNTIME = _CompatRuntime(
    base_dir=BASE_DIR,
    collect_path=COLLECT_PATH,
    initial_module=initial_collect_module,
    app_id=APP_ID,
)
_COMPAT_RUNTIME.sync_lock = SYNC_LOCK
_COMPAT_RUNTIME.pricing_sync_lock = PRICING_SYNC_LOCK


class DashboardHandler(_BaseDashboardHandler):
    """Default handler wired to this module's runtime instance."""

    default_runtime = _COMPAT_RUNTIME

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
        "--no-offline",
        "--sqlite-only",
        dest="no_offline",
        action="store_true",
        help="Skip writing offline data.js / data.json bundles during /api/sync (SQLite only).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    args = parse_args(argv)
    out_dir = Path(args.out).expanduser().resolve() if args.out else (BASE_DIR / "data").resolve()
    try:
        httpd = DashboardHTTPServer(
            ("127.0.0.1", args.port),
            DashboardHandler,
            root_dir=args.root,
            out_dir=out_dir,
            write_offline=not args.no_offline,
            runtime=_COMPAT_RUNTIME,
        )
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
