"""SSRF-guarded, DNS-pinned HTTPS client with wall-clock deadline enforcement."""

from __future__ import annotations

import http.client
import json
import socket
import ssl
import string
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from server_core.pricing.ssrf_guard import (  # noqa: F401
    _FORBIDDEN_HOST_SUFFIXES,
    _is_forbidden_ip_obj,
    _parse_ip_literal,
    _resolve_and_validate_ips,
    validate_public_https_url,
)

REQUEST_HEADERS: dict[str, str] = {
    "User-Agent": "antigravity-token-dashboard/1.0",
    "Accept": "application/json",
}
READ_CHUNK_BYTES = 65536
MAX_REDIRECTS = 3
MAX_REDIRECT_DRAIN_BYTES = 4096
MIN_BUDGET_SEC = 0.05
MIN_STEP_TIMEOUT_SEC = 0.01
_SENSITIVE_REDIRECT_HEADERS = frozenset(("authorization", "cookie", "proxy-authorization"))


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection pinning verified public IPs (or tunneling via user's configured HTTP proxy)."""

    def __init__(
        self,
        host: str,
        port: int | None = None,
        *,
        validated_ips: tuple[str, ...],
        via_proxy: bool = False,
        wall_deadline: float | None = None,
        timeout: float | None = None,
        context: ssl.SSLContext | None = None,
    ) -> None:
        super().__init__(host, port=port, timeout=timeout, context=context)
        self._validated_ips = validated_ips
        self._via_proxy = via_proxy
        self._wall_deadline = wall_deadline
        self._tls_context = context or ssl.create_default_context()

    def _step_timeout(self) -> float | None:
        base = (
            float(self.timeout)
            if isinstance(self.timeout, (int, float)) and not isinstance(self.timeout, bool)
            else None
        )
        if self._wall_deadline is None:
            return base
        rem = self._wall_deadline - time.monotonic()
        if rem <= 0:
            raise TimeoutError("连接上游响应超时（超出总挂钟预算）")
        return max(MIN_STEP_TIMEOUT_SEC, min(base, rem) if base is not None else rem)

    def _per_ip_timeout(self, remaining_ips: int) -> float | None:
        step = self._step_timeout()
        if step is None or remaining_ips <= 1:
            return step
        return max(MIN_STEP_TIMEOUT_SEC, step / remaining_ips)

    def _open_raw_socket(self) -> socket.SocketType:
        if self._via_proxy and self._tunnel_host:
            return socket.create_connection((self.host, self.port), self._step_timeout())
        if not self._validated_ips:
            raise OSError(f"缺少可用的公网解析地址: {self.host}")
        last_err: OSError | None = None
        total = len(self._validated_ips)
        for idx, ip_str in enumerate(self._validated_ips):
            try:
                return socket.create_connection((ip_str, self.port), self._per_ip_timeout(total - idx))
            except (TimeoutError, socket.timeout) as exc:
                last_err = exc
                if self._wall_deadline is not None and time.monotonic() >= self._wall_deadline:
                    raise
            except OSError as exc:
                last_err = exc
        raise last_err or OSError(f"连接公网目标失败: {self.host}")

    def connect(self) -> None:
        raw_sock = self._open_raw_socket()
        try:
            tls_host = self.host
            if self._tunnel_host:
                self.sock = raw_sock
                self._tunnel()
                tls_host = self._tunnel_host
            eff_to = self._step_timeout()
            if eff_to is not None:
                raw_sock.settimeout(eff_to)
            self.sock = self._tls_context.wrap_socket(raw_sock, server_hostname=tls_host)
        except BaseException:
            self.sock = None
            raw_sock.close()
            raise


def _resolve_proxy_target_url(req: urllib.request.Request, tunnel_host: str) -> str:
    full = str(req.full_url or "")
    parsed = urllib.parse.urlsplit(full)
    if parsed.scheme.lower() == "https" and parsed.hostname:
        return full
    selector = getattr(req, "selector", "") or "/"
    if selector.startswith("https://"):
        return selector
    path = selector if selector.startswith("/") else f"/{selector}"
    return f"https://{tunnel_host}{path}"


class _DynamicHttpsProxyHandler(urllib.request.ProxyHandler):
    """Evaluate `HTTPS_PROXY`/`NO_PROXY` dynamically at request time without enabling non-HTTPS schemes."""

    handler_order = urllib.request.ProxyHandler.handler_order

    def __init__(self) -> None:
        super().__init__(proxies={})

    def https_open(self, req: urllib.request.Request) -> Any:
        proxy = urllib.request.getproxies().get("https")
        if not proxy:
            return None
        # `urllib` sends plaintext `CONNECT` (plus Basic proxy auth), so only `http://` or bare `host:port` is allowed.
        if "://" in proxy:
            proxy_scheme = proxy.split("://", 1)[0].strip().lower()
            if proxy_scheme != "http":
                raise ValueError(f"不支持的 HTTPS 代理协议: {proxy_scheme}")
        return self.proxy_open(req, proxy, "https")


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    """HTTPSHandler pinning verified public IPs directly or tunneling safely via configured proxy."""

    def __init__(self) -> None:
        self._ssl_ctx = ssl.create_default_context()
        super().__init__(context=self._ssl_ctx)

    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        tunnel_host = getattr(req, "_tunnel_host", None)
        via_proxy = isinstance(tunnel_host, str) and bool(tunnel_host.strip())
        if via_proxy:
            target_url = _resolve_proxy_target_url(req, tunnel_host)
            validate_public_https_url(target_url, skip_dns_resolution=True)
            validated_ips: tuple[str, ...] = ()
        else:
            _, _, validated_ips = validate_public_https_url(req.full_url, allow_dns_failure=False)
        wall_deadline = getattr(req, "_wall_deadline", None)

        def _conn_factory(host: str, **kwargs: Any) -> _PinnedHTTPSConnection:
            return _PinnedHTTPSConnection(
                host,
                validated_ips=validated_ips,
                via_proxy=via_proxy,
                wall_deadline=wall_deadline,
                timeout=kwargs.get("timeout"),
                context=self._ssl_ctx,
            )

        return self.do_open(_conn_factory, req)


def _strip_sensitive_headers(req: urllib.request.Request) -> None:
    for header_map in (getattr(req, "headers", None), getattr(req, "unredirected_hdrs", None)):
        if not isinstance(header_map, dict):
            continue
        for key in list(header_map.keys()):
            if str(key).lower() in _SENSITIVE_REDIRECT_HEADERS:
                header_map.pop(key, None)


def _drain_redirect_fp_bounded(fp: Any, wall_deadline: float | None) -> None:
    """Drain at most `MAX_REDIRECT_DRAIN_BYTES` within `wall_deadline` before closing redirect stream."""
    if fp is None:
        return
    try:
        if wall_deadline is not None:
            rem = wall_deadline - time.monotonic()
            if rem <= 0:
                return
            _tighten_response_socket_timeout(fp, min(1.0, rem))
        fp.read(MAX_REDIRECT_DRAIN_BYTES)
    except OSError:
        pass
    finally:
        try:
            fp.close()
        except OSError:
            pass


def _resolve_redirect_target(req: Any, headers: Any) -> str | None:
    raw_loc = headers.get("location") or headers.get("uri")
    if not raw_loc:
        return None
    parts = urllib.parse.urlparse(raw_loc)
    if parts.scheme not in ("http", "https", ""):
        raise urllib.error.HTTPError(raw_loc, 302, f"Redirection to url '{raw_loc}' is not allowed", headers, None)
    if not parts.path and parts.netloc:
        parts = parts._replace(path="/")
    quoted = urllib.parse.quote(urllib.parse.urlunparse(parts), encoding="utf-8", safe=string.punctuation)
    return urllib.parse.urljoin(req.full_url, quoted)


class SafeHttpsRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Allow at most `MAX_REDIRECTS` total hops (no repeats), strictly to public HTTPS URLs."""

    max_redirections = MAX_REDIRECTS
    max_repeats = 1

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        # Strict str check prevents a truthy MagicMock._tunnel_host from bypassing DNS SSRF checks in unit tests.
        tunnel_host = getattr(req, "_tunnel_host", None)
        via_proxy = isinstance(tunnel_host, str) and bool(tunnel_host.strip())
        validate_public_https_url(newurl, allow_dns_failure=False, skip_dns_resolution=via_proxy)
        next_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if next_req is not None:
            _strip_sensitive_headers(next_req)
            wall_deadline = getattr(req, "_wall_deadline", None)
            if isinstance(wall_deadline, (int, float)) and not isinstance(wall_deadline, bool):
                setattr(next_req, "_wall_deadline", wall_deadline)
        return next_req

    def http_error_302(self, req: Any, fp: Any, code: int, msg: str, headers: Any) -> Any:
        wall_deadline = getattr(req, "_wall_deadline", None)
        eff_deadline = wall_deadline if isinstance(wall_deadline, (int, float)) and not isinstance(wall_deadline, bool) else None
        try:
            newurl = _resolve_redirect_target(req, headers)
            if not newurl:
                return None
            new_req = self.redirect_request(req, fp, code, msg, headers, newurl)
            if new_req is None:
                return None
        except BaseException:
            if fp is not None:
                try:
                    fp.close()
                except OSError:
                    pass
            raise

        visited: dict[str, int] = dict(getattr(req, "redirect_dict", None) or {})
        total_hops = int(getattr(req, "_redirect_count", 0))
        if visited.get(newurl, 0) >= self.max_repeats or total_hops >= self.max_redirections:
            _drain_redirect_fp_bounded(fp, eff_deadline)
            raise urllib.error.HTTPError(req.full_url, code, self.inf_msg + msg, headers, None)
        visited[newurl] = visited.get(newurl, 0) + 1
        setattr(new_req, "redirect_dict", visited)
        setattr(new_req, "_redirect_count", total_hops + 1)

        _drain_redirect_fp_bounded(fp, eff_deadline)
        raw_timeout = getattr(req, "timeout", None)
        base_to = float(raw_timeout) if isinstance(raw_timeout, (int, float)) and not isinstance(raw_timeout, bool) else None
        next_timeout: Any = raw_timeout if raw_timeout is not None else socket._GLOBAL_DEFAULT_TIMEOUT
        if eff_deadline is not None:
            rem = eff_deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError("重定向超出总挂钟预算")
            next_timeout = max(MIN_STEP_TIMEOUT_SEC, min(base_to, rem) if base_to is not None else rem)
        return self.parent.open(new_req, timeout=next_timeout)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def _build_safe_https_opener() -> urllib.request.OpenerDirector:
    """Build an HTTPS-only opener without HTTP/FTP/File/Data handlers."""
    opener = urllib.request.OpenerDirector()
    for handler in (
        _DynamicHttpsProxyHandler(),
        _PinnedHTTPSHandler(),
        SafeHttpsRedirectHandler(),
        urllib.request.UnknownHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPErrorProcessor(),
    ):
        opener.add_handler(handler)
    return opener


SAFE_HTTPS_OPENER = _build_safe_https_opener()


def _tighten_response_socket_timeout(resp: Any, step_timeout: float) -> None:
    fp = getattr(resp, "fp", None)
    raw = getattr(fp, "raw", None)
    sock = getattr(raw, "_sock", None)
    settimeout = getattr(sock, "settimeout", None)
    if callable(settimeout):
        try:
            settimeout(max(MIN_STEP_TIMEOUT_SEC, step_timeout))
        except OSError:
            pass


def read_bounded_stream_with_deadline(
    resp: Any,
    *,
    per_op_timeout: float,
    wall_deadline: float,
    max_bytes: int,
) -> bytes:
    if max_bytes <= 0:
        raise ValueError(f"无效的响应体字节上限: {max_bytes}")
    chunks: list[bytes] = []
    total = 0
    while True:
        remaining = wall_deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("读取上游响应超时（超出总挂钟预算）")
        _tighten_response_socket_timeout(resp, min(per_op_timeout, remaining))
        chunk = resp.read(min(READ_CHUNK_BYTES, max_bytes - total + 1))
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValueError(f"响应体超过 {max_bytes} 字节上限")
        chunks.append(chunk)
    return b"".join(chunks)


def _uses_configured_https_proxy(url: str) -> bool:
    proxies = urllib.request.getproxies()
    if not proxies.get("https"):
        return False
    hostname = urllib.parse.urlsplit(str(url or "").strip()).hostname or ""
    if hostname and urllib.request.proxy_bypass(hostname):
        return False
    return True


def read_json_url(
    url: str,
    *,
    opener: Any | None,
    timeout: float,
    wall_budget: float | None = None,
    max_bytes: int,
) -> Any:
    custom_opener = callable(opener)
    proxy_active = (not custom_opener) and _uses_configured_https_proxy(url)
    validate_public_https_url(
        url,
        allow_dns_failure=custom_opener,
        skip_dns_resolution=proxy_active,
    )
    eff_budget = float(wall_budget) if wall_budget is not None else float(timeout)
    wall_deadline = time.monotonic() + max(MIN_BUDGET_SEC, eff_budget)
    step_timeout = max(MIN_BUDGET_SEC, min(float(timeout), eff_budget))

    req = urllib.request.Request(url, headers=REQUEST_HEADERS)
    setattr(req, "_wall_deadline", wall_deadline)
    open_fn = opener if custom_opener else SAFE_HTTPS_OPENER.open
    with open_fn(req, timeout=step_timeout) as resp:
        raw = read_bounded_stream_with_deadline(
            resp,
            per_op_timeout=step_timeout,
            wall_deadline=wall_deadline,
            max_bytes=max_bytes,
        )
    return json.loads(raw.decode("utf-8"))
