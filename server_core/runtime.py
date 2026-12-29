"""Runtime state & atomic hot-reload coordinator for the local dashboard server."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from server_core import pricing as spricing
from server_core.api_cache import API_RESPONSE_CACHE
from server_core.reload import (
    MODULE_RWLOCK,
    collect_watch_sig,
    compile_isolated_collect_sources,
    exec_compiled_collect_module,
)


class CollectRuntime:
    """Owns collector hot-reload state, concurrency locks, and pluggable service dependencies."""

    def __init__(
        self,
        *,
        base_dir: Path,
        collect_path: Path,
        initial_module: Any,
        app_id: str = "antigravity-token-dashboard",
    ) -> None:
        self.base_dir = base_dir
        self.collect_path = collect_path
        self.app_id = app_id
        self.sync_lock = threading.Lock()
        self.pricing_sync_lock = threading.Lock()
        self.collect_module: Any = initial_module
        self.collect_stat_sig: tuple[tuple[str, int, int], ...] | None = collect_watch_sig(collect_path)
        self.last_sync_elapsed_ms: int | None = None

    def get_module_and_sig(self) -> tuple[Any, tuple[tuple[str, int, int], ...] | None]:
        return self.collect_module, self.collect_stat_sig

    def get_run_collect(
        self,
        *,
        sleep_fn: Callable[[float], None] = time.sleep,
        on_swap: Callable[[Any, tuple[tuple[str, int, int], ...]], None] | None = None,
    ) -> Any:
        """Return `collect.run_collect`, hot-reloading `collect.py` + `collector/*.py` atomically on change.

        Must only be called while `sync_lock` is held. Compiles outside `MODULE_RWLOCK` so
        SyntaxErrors never stall readers, then swaps modules atomically under write lock.
        """
        current_sig = collect_watch_sig(self.collect_path, sleep_fn=sleep_fn)
        if current_sig is not None and current_sig != self.collect_stat_sig:
            bundle = compile_isolated_collect_sources(self.collect_path, current_sig, sleep_fn=sleep_fn)
            eff_sig = bundle.actual_sig or current_sig
            with MODULE_RWLOCK.write():
                new_mod = exec_compiled_collect_module(bundle)
                self.collect_module = new_mod
                self.collect_stat_sig = eff_sig
                if on_swap is not None:
                    on_swap(new_mod, eff_sig)
            API_RESPONSE_CACHE.clear()
            return new_mod.run_collect
        with MODULE_RWLOCK.read():
            return self.collect_module.run_collect

    def sync_live_pricing(self, families: list[str]) -> dict[str, Any]:
        return spricing.sync_live_pricing(families)
