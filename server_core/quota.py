"""Non-blocking Antigravity 5h/weekly quota service with disk+memory cache and SingleFlight."""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from server_core.quota_parse import (  # noqa: F401
    QUOTA_CACHE_FILENAME,
    QUOTA_CMD_TIMEOUT_SEC,
    AgyCommandError,
    clear_agy_executable_cache,
    find_agy_executable,
    read_disk_cache,
    run_agy_usage,
    write_disk_cache,
)

QUOTA_SOFT_TTL_SEC = 60.0
QUOTA_REFRESH_COOLDOWN_SEC = 10.0
QUOTA_REFRESH_MAX_ATTEMPTS = 2
QUOTA_RETRY_DELAY_SEC = 0.15
QUOTA_RETRY_EXTRA_BUDGET_SEC = 18.0
_TRANSIENT_QUOTA_ERRORS = (subprocess.TimeoutExpired, AgyCommandError)


class _QuotaEntryState:
    __slots__ = ("disk_loaded", "cached", "refreshing", "inflight_event", "last_error", "last_failure_at")

    def __init__(self) -> None:
        self.disk_loaded = False
        self.cached: dict[str, Any] | None = None
        self.refreshing = False
        self.inflight_event: threading.Event | None = None
        self.last_error = ""
        self.last_failure_at = 0.0


_STATE_LOCK = threading.Lock()
_STATES: dict[Path, _QuotaEntryState] = {}


def clear_quota_state() -> None:
    """Reset in-memory quota cache and inflight state (used in unit tests)."""
    clear_agy_executable_cache()
    with _STATE_LOCK:
        _STATES.clear()


def _log_quota_warning(message: str) -> None:
    if sys.stderr is None:
        return
    try:
        print(f"[quota] {message}", file=sys.stderr)
    except OSError:
        pass


def _ensure_disk_loaded(resolved: Path, st: _QuotaEntryState) -> None:
    loaded = read_disk_cache(resolved / QUOTA_CACHE_FILENAME)
    with _STATE_LOCK:
        if st.disk_loaded:
            return
        st.disk_loaded = True
        if st.cached is None and loaded is not None:
            st.cached = loaded


def _get_state_loaded(out_dir: Path) -> tuple[Path, _QuotaEntryState]:
    resolved = out_dir.resolve()
    with _STATE_LOCK:
        st = _STATES.get(resolved)
        if st is None:
            st = _QuotaEntryState()
            _STATES[resolved] = st
        need_disk = not st.disk_loaded
    if need_disk:
        _ensure_disk_loaded(resolved, st)
    return resolved, st


def _cache_age_sec(cached: dict[str, Any] | None, now_fn: Callable[[], float]) -> float:
    if cached is None:
        return 0.0
    return max(0.0, float(now_fn()) - float(cached["fetched_at"]))


def _build_response(
    *,
    available: bool,
    status: str,
    refreshing: bool,
    stale: bool,
    throttled: bool,
    cached: dict[str, Any] | None,
    error: str = "",
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "ok": True,
        "available": available,
        "status": status,
        "refreshing": refreshing,
        "stale": stale,
        "throttled": throttled,
        "fetched_at": int(cached["fetched_at"]) if cached else 0,
        "description": str(cached["description"]) if cached else "",
        "groups": list(cached["groups"]) if cached else [],
    }
    if error:
        payload["error"] = error
    return payload


def _refresh_total_budget_sec(timeout: float, max_attempts: int = QUOTA_REFRESH_MAX_ATTEMPTS) -> float:
    base = max(0.05, float(timeout))
    if max_attempts <= 1:
        return base
    # Keep total budget (20s + 18s = 38s) inside the frontend's ~40s stepped polling window while giving retry >17s.
    return base + min(base, QUOTA_RETRY_EXTRA_BUDGET_SEC)


def _run_agy_usage_with_retry(
    agy_bin: str,
    *,
    runner: Callable[..., Any],
    timeout: float,
    max_attempts: int = QUOTA_REFRESH_MAX_ATTEMPTS,
    retry_delay_sec: float = QUOTA_RETRY_DELAY_SEC,
    sleep_fn: Callable[[float], None] = time.sleep,
    monotonic_fn: Callable[[], float] = time.monotonic,
) -> tuple[str, list[dict[str, Any]]]:
    base_timeout = max(0.05, float(timeout))
    attempts = max(1, int(max_attempts))
    deadline = monotonic_fn() + _refresh_total_budget_sec(base_timeout, attempts)
    min_retry_timeout = min(2.0, max(0.05, base_timeout * 0.25))

    last_exc: Exception | None = None
    for attempt in range(1, attempts + 1):
        if attempt == 1:
            attempt_timeout = base_timeout
        else:
            remaining_now = deadline - monotonic_fn()
            if remaining_now < min_retry_timeout and last_exc is not None:
                raise last_exc
            attempt_timeout = min(base_timeout, max(0.05, remaining_now))
        try:
            return run_agy_usage(agy_bin, runner=runner, timeout=attempt_timeout)
        except _TRANSIENT_QUOTA_ERRORS as exc:
            last_exc = exc
            if attempt >= attempts:
                raise
            remaining = deadline - monotonic_fn()
            delay = min(max(0.0, float(retry_delay_sec)), max(0.0, remaining * 0.2))
            if remaining - delay < min_retry_timeout:
                raise
            _log_quota_warning(f"刷新账户额度第 {attempt} 次失败，准备重试: {exc!r}")
            if delay > 0:
                sleep_fn(delay)
    raise RuntimeError("agy usage 重试耗尽")


def _finish_refresh_worker(
    resolved_dir: Path,
    st: _QuotaEntryState,
    agy_bin: str,
    ev: threading.Event,
    *,
    runner: Callable[..., Any],
    now_fn: Callable[[], float],
    timeout: float,
) -> None:
    try:
        desc, groups = _run_agy_usage_with_retry(agy_bin, runner=runner, timeout=timeout)
        snap = {"fetched_at": int(now_fn()), "description": desc, "groups": groups}
        try:
            write_disk_cache(resolved_dir / QUOTA_CACHE_FILENAME, snap)
        except OSError as exc:
            _log_quota_warning(f"写入额度缓存失败: {exc}")
        with _STATE_LOCK:
            st.cached = snap
            st.last_error = ""
            st.last_failure_at = 0.0
    except Exception as exc:
        _log_quota_warning(f"刷新账户额度失败: {exc!r}")
        with _STATE_LOCK:
            st.last_error = "获取账户额度失败，请稍后重试"
            st.last_failure_at = float(now_fn())
    finally:
        with _STATE_LOCK:
            st.refreshing = False
            if st.inflight_event is ev:
                st.inflight_event = None
        ev.set()


def _start_or_join_refresh(
    resolved_dir: Path,
    st: _QuotaEntryState,
    agy_bin: str,
    *,
    runner: Callable[..., Any],
    now_fn: Callable[[], float],
    timeout: float,
) -> threading.Event:
    with _STATE_LOCK:
        if st.refreshing and st.inflight_event is not None:
            return st.inflight_event
        ev = threading.Event()
        st.refreshing = True
        st.inflight_event = ev

    try:
        threading.Thread(
            target=_finish_refresh_worker,
            args=(resolved_dir, st, agy_bin, ev),
            kwargs={"runner": runner, "now_fn": now_fn, "timeout": timeout},
            name="quota-refresh",
            daemon=True,
        ).start()
    except BaseException:
        with _STATE_LOCK:
            st.refreshing = False
            if st.inflight_event is ev:
                st.inflight_event = None
        ev.set()
        raise
    return ev


def get_quota_snapshot(
    out_dir: Path,
    *,
    which_fn: Callable[[str], str | None] = shutil.which,
    runner: Callable[..., Any] = subprocess.run,
    now_fn: Callable[[], float] = time.time,
    ttl_sec: float = QUOTA_SOFT_TTL_SEC,
    timeout: float = QUOTA_CMD_TIMEOUT_SEC,
) -> dict[str, Any]:
    """Immediately return cached quota (or loading/unavailable state) without blocking HTTP callers."""
    resolved, st = _get_state_loaded(out_dir)
    agy_bin = find_agy_executable(which_fn=which_fn)
    with _STATE_LOCK:
        cached, refreshing, last_error = st.cached, st.refreshing, st.last_error

    if cached is None:
        if not agy_bin:
            return _build_response(
                available=False, status="unavailable", refreshing=False, stale=False, throttled=False, cached=None
            )
        if last_error and not refreshing:
            return _build_response(
                available=True, status="error", refreshing=False, stale=False,
                throttled=False, cached=None, error=last_error,
            )
        if not refreshing:
            _start_or_join_refresh(resolved, st, agy_bin, runner=runner, now_fn=now_fn, timeout=timeout)
        return _build_response(
            available=True, status="loading", refreshing=True, stale=False, throttled=False, cached=None
        )

    # Polls only read existing snapshots. Sync and the detail popover request refresh explicitly.
    stale = not agy_bin or bool(last_error) or _cache_age_sec(cached, now_fn) > float(ttl_sec)
    return _build_response(
        available=bool(agy_bin), status="ok", refreshing=refreshing, stale=stale,
        throttled=False, cached=cached, error=last_error if not refreshing else "",
    )


def _await_refresh_result(
    st: _QuotaEntryState,
    ev: threading.Event,
    *,
    now_fn: Callable[[], float],
    ttl_sec: float,
    timeout: float,
) -> dict[str, Any]:
    ev.wait(timeout=_refresh_total_budget_sec(timeout) + 2.0)
    with _STATE_LOCK:
        latest, still_refreshing, err = st.cached, st.refreshing, st.last_error
    if latest is None:
        return _build_response(
            available=True, status="error", refreshing=still_refreshing, stale=False,
            throttled=False, cached=None, error=err or "获取账户额度超时",
        )
    stale = bool(err) or _cache_age_sec(latest, now_fn) > float(ttl_sec)
    return _build_response(
        available=True, status="ok", refreshing=still_refreshing, stale=stale,
        throttled=False, cached=latest, error=err,
    )


def refresh_quota(
    out_dir: Path,
    *,
    async_mode: bool = False,
    force: bool = False,
    which_fn: Callable[[str], str | None] = shutil.which,
    runner: Callable[..., Any] = subprocess.run,
    now_fn: Callable[[], float] = time.time,
    ttl_sec: float = QUOTA_SOFT_TTL_SEC,
    cooldown_sec: float = QUOTA_REFRESH_COOLDOWN_SEC,
    timeout: float = QUOTA_CMD_TIMEOUT_SEC,
) -> dict[str, Any]:
    """Refresh quota with SingleFlight coalescing, cooldown throttling, and async/sync modes."""
    resolved, st = _get_state_loaded(out_dir)
    agy_bin = find_agy_executable(which_fn=which_fn)
    with _STATE_LOCK:
        cached, refreshing, last_error, last_failure_at = (
            st.cached,
            st.refreshing,
            st.last_error,
            st.last_failure_at,
        )

    if not agy_bin:
        return _build_response(
            available=False, status="unavailable", refreshing=False, stale=bool(cached), throttled=False, cached=cached
        )

    age = _cache_age_sec(cached, now_fn)
    if not force and not refreshing and cached is not None:
        if not last_error and age < float(cooldown_sec):
            return _build_response(
                available=True, status="ok", refreshing=False, stale=age > float(ttl_sec), throttled=True, cached=cached
            )
        if last_error and last_failure_at > 0 and max(0.0, float(now_fn()) - last_failure_at) < float(cooldown_sec):
            return _build_response(
                available=True, status="ok", refreshing=False, stale=True, throttled=True, cached=cached, error=last_error
            )

    ev = _start_or_join_refresh(resolved, st, agy_bin, runner=runner, now_fn=now_fn, timeout=timeout)
    if async_mode:
        status = "ok" if cached is not None else "loading"
        return _build_response(
            available=True, status=status, refreshing=True, stale=(cached is not None and age > float(ttl_sec)),
            throttled=False, cached=cached,
        )
    return _await_refresh_result(st, ev, now_fn=now_fn, ttl_sec=ttl_sec, timeout=timeout)
