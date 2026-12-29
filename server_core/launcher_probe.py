"""Single-process port, `/api/health`, bind probe, and `/api/sync` CLI for `refresh.bat` & `refresh.sh`.

Probe exit codes:
  0  - Healthy Antigravity Token Dashboard server is running on 127.0.0.1:<PORT>.
  2  - Port is occupied by another process or unreachable/unhealthy listener.
  3  - Invalid PORT value (must be ASCII digits 1..65535 without leading zero).
  10 - Port is free and bindable on 127.0.0.1.

Sync (`--sync`) exit codes:
  0  - Sync succeeded, empty-mode default root detected, or server sync still in progress after retries.
  1  - Sync failed (network error, timeout, HTTP 5xx/422 custom root, or malformed response).
  3  - Invalid PORT value.
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import sys
import time
from collections.abc import Callable
from typing import Any

APP_ID = "antigravity-token-dashboard"
EXIT_HEALTHY = 0
EXIT_SYNC_FAILED = 1
EXIT_PORT_IN_USE = 2
EXIT_INVALID_PORT = 3
EXIT_PORT_FREE = 10
SYNC_HTTP_TIMEOUT_SEC = 180.0
SYNC_MAX_RESPONSE_BYTES = 1048576
SYNC_MAX_ATTEMPTS = 4
SYNC_RETRY_DELAY_SEC = 0.5


def parse_valid_port(raw_port: str) -> int | None:
    """Validate an ASCII TCP port string (1..65535, no whitespace or leading zero)."""
    if not (raw_port.isascii() and raw_port.isdigit() and not raw_port.startswith("0")):
        return None
    port = int(raw_port)
    return port if 1 <= port <= 65535 else None


def _probe_running_health(port: int, *, connect_timeout: float = 0.4, read_timeout: float = 2.0) -> int | None:
    """Connect first to detect both 127.0.0.1 and 0.0.0.0 listeners; return None if not listening."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=connect_timeout)
    try:
        try:
            conn.connect()
        except OSError:
            return None
        if conn.sock is not None:
            conn.sock.settimeout(read_timeout)
        conn.request("GET", "/api/health")
        resp = conn.getresponse()
        body = resp.read(4096)
        if resp.status != 200:
            return EXIT_PORT_IN_USE
        data = json.loads(body.decode("utf-8"))
        if isinstance(data, dict) and data.get("ok") is True and data.get("app") == APP_ID:
            return EXIT_HEALTHY
        return EXIT_PORT_IN_USE
    except Exception:
        return EXIT_PORT_IN_USE
    finally:
        conn.close()


def _probe_bind_free(port: int) -> int:
    """Confirm 127.0.0.1:<port> can be bound exclusively (guards non-connectable occupied sockets)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        opt = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if opt is not None:
            try:
                sock.setsockopt(socket.SOL_SOCKET, opt, 1)
            except OSError:
                pass
        else:
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            except OSError:
                pass
        sock.bind(("127.0.0.1", port))
    except OSError:
        return EXIT_PORT_IN_USE
    finally:
        sock.close()
    return EXIT_PORT_FREE


def probe_port(raw_port: str) -> int:
    """Validate `raw_port`, probe `/api/health`, or verify exclusive bind availability."""
    port = parse_valid_port(raw_port)
    if port is None:
        return EXIT_INVALID_PORT
    health_rc = _probe_running_health(port)
    if health_rc is not None:
        return health_rc
    return _probe_bind_free(port)


def _decode_json_dict(raw: bytes) -> dict[str, Any]:
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _post_sync_once(port: int, *, timeout: float = SYNC_HTTP_TIMEOUT_SEC) -> tuple[int, dict[str, Any], str]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("POST", "/api/sync", b"", {"Content-Length": "0", "Content-Type": "application/json"})
        resp = conn.getresponse()
        raw = resp.read(SYNC_MAX_RESPONSE_BYTES)
        status = int(resp.status)
        data = _decode_json_dict(raw) if status in (200, 422) else {}
        return status, data, ""
    except (OSError, http.client.HTTPException, TimeoutError) as exc:
        return 0, {}, str(exc) or exc.__class__.__name__
    finally:
        conn.close()


def _handle_sync_status(status: int, data: dict[str, Any], err_text: str) -> int:
    if status == 200:
        elapsed = data.get("elapsed_ms", data.get("duration_ms", "?"))
        print(
            "[INFO] /api/sync HTTP 200 (mode={0}, records={1}, elapsed={2}ms, cache={3}/{4})".format(
                data.get("mode", "incremental"),
                data.get("records", "?"),
                elapsed,
                data.get("cache_hits", "?"),
                data.get("cache_misses", "?"),
            )
        )
        return 0
    if status == 422 and data.get("code") == "MISSING_DEFAULT_ROOT":
        print("[INFO] No local Antigravity conversation directory detected yet; opening dashboard in empty mode.")
        return 0
    if status == 409:
        return 2
    if status > 0:
        print(f"[INFO] /api/sync HTTP {status}")
    else:
        print(f"[ERROR] /api/sync request failed: {err_text}")
    return EXIT_SYNC_FAILED


def trigger_running_sync(
    raw_port: str,
    *,
    max_attempts: int = SYNC_MAX_ATTEMPTS,
    retry_delay: float = SYNC_RETRY_DELAY_SEC,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> int:
    """Trigger `POST /api/sync` with bounded 409 retries and clean error handling (no tracebacks)."""
    port = parse_valid_port(raw_port)
    if port is None:
        return EXIT_INVALID_PORT
    total_attempts = max(1, int(max_attempts))
    for attempt in range(1, total_attempts + 1):
        status, data, err_text = _post_sync_once(port)
        outcome = _handle_sync_status(status, data, err_text)
        if outcome != 2:
            return outcome
        if attempt < total_attempts:
            print(f"[INFO] Sync already in progress, waiting {retry_delay:g}s before retry ({attempt}/{total_attempts - 1})...")
            sleep_fn(retry_delay)
    print("[INFO] Sync still in progress on server; opening dashboard.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    sync_mode = False
    if "--sync" in args:
        sync_mode = True
        args = [a for a in args if a != "--sync"]
    # Read PORT from environment by default so cmd.exe never expands untrusted %PORT% on the command line.
    raw_port = args[0] if args else os.environ.get("PORT", "")
    if sync_mode:
        return trigger_running_sync(raw_port)
    return probe_port(raw_port)


if __name__ == "__main__":
    raise SystemExit(main())
