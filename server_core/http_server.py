"""Bounded multi-threaded loopback HTTP server container (`127.0.0.1` exclusive bind)."""

from __future__ import annotations

import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from server_core.runtime import CollectRuntime

MAX_CONCURRENT_CONNECTIONS = 64
CONNECTION_ACQUIRE_TIMEOUT_SEC = 2.0


class DashboardHTTPServer(ThreadingHTTPServer):
    """Bounded multi-threaded local HTTP server bound exclusively to 127.0.0.1."""

    allow_reuse_address = os.name != "nt"
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        RequestHandlerClass: type[BaseHTTPRequestHandler],
        *,
        root_dir: str | None = None,
        out_dir: Path | None = None,
        runtime: CollectRuntime | None = None,
        max_connections: int = MAX_CONCURRENT_CONNECTIONS,
    ) -> None:
        self.collect_root = root_dir
        self.out_dir = (
            out_dir if out_dir is not None else Path(__file__).resolve().parent.parent / "data"
        ).resolve()
        self.runtime = runtime
        self.last_sync_elapsed_ms: int | None = None
        self._conn_semaphore = threading.BoundedSemaphore(max(1, int(max_connections)))
        super().__init__(server_address, RequestHandlerClass)

    def server_bind(self) -> None:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        super().server_bind()

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._conn_semaphore.acquire(timeout=CONNECTION_ACQUIRE_TIMEOUT_SEC):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._conn_semaphore.release()
            self.shutdown_request(request)
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._conn_semaphore.release()
