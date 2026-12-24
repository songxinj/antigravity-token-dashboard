"""Single-process port, `/api/health`, and bind probe for `refresh.bat`.

Exit codes match `refresh.sh`:
  0  - Healthy Antigravity Token Dashboard server is running on 127.0.0.1:<PORT>.
  2  - Port is occupied by another process or unreachable/unhealthy listener.
  3  - Invalid PORT value (must be ASCII digits 1..65535 without leading zero).
  10 - Port is free and bindable on 127.0.0.1.
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import sys

APP_ID = "antigravity-token-dashboard"
EXIT_HEALTHY = 0
EXIT_PORT_IN_USE = 2
EXIT_INVALID_PORT = 3
EXIT_PORT_FREE = 10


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


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    # Read PORT from environment by default so cmd.exe never expands untrusted %PORT% on the command line.
    raw_port = args[0] if args else os.environ.get("PORT", "")
    return probe_port(raw_port)


if __name__ == "__main__":
    raise SystemExit(main())
