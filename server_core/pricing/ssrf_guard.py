"""SSRF URL, IP-range, and DNS validation helpers for live pricing HTTPS requests."""

from __future__ import annotations

import ipaddress
import socket
import urllib.parse

_FORBIDDEN_HOST_SUFFIXES = (".localhost", ".local", ".internal")
# RFC 6052 well-known NAT64 prefix (embeds an IPv4 address in the low 32 bits) and RFC 8215 local-use NAT64.
_NAT64_WELL_KNOWN = ipaddress.IPv6Network("64:ff9b::/96")
_NAT64_LOCAL_USE = ipaddress.IPv6Network("64:ff9b:1::/48")
# RFC 2765 IPv4-translated addresses (`::ffff:0:a.b.c.d`) are never globally routable.
_IPV4_TRANSLATED = ipaddress.IPv6Network("::ffff:0:0/96")
_CONTROL_CHARS_MAX_ORD = 0x20


def _is_forbidden_ip_obj(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True unless `ip` (and any embedded/tunneled IPv4) is strictly globally routable."""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return _is_forbidden_ip_obj(ip.ipv4_mapped)
        if ip in _NAT64_WELL_KNOWN:
            return _is_forbidden_ip_obj(ipaddress.IPv4Address(ip.packed[-4:]))
        if ip in _NAT64_LOCAL_USE or ip in _IPV4_TRANSLATED:
            return True
        if ip.sixtofour is not None and _is_forbidden_ip_obj(ip.sixtofour):
            return True
        if ip.teredo is not None:
            server_ip, client_ip = ip.teredo
            if _is_forbidden_ip_obj(server_ip) or _is_forbidden_ip_obj(client_ip):
                return True
    # `not ip.is_global` catches CGNAT (100.64.0.0/10), 0.0.0.0/8, benchmarking, docs, etc.
    # Explicit `is_site_local` also blocks deprecated IPv6 site-local `fec0::/10` (global=True in Py3.11).
    return (
        not ip.is_global
        or ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or bool(getattr(ip, "is_site_local", False))
    )


def _parse_ip_literal(text: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Parse standard IPv4/IPv6 literals as well as legacy shorthand IPv4 (`127.1`, `0177.0.0.1`, `0x7f000001`)."""
    cleaned = text.split("%", 1)[0].strip()
    if not cleaned:
        return None
    try:
        return ipaddress.ip_address(cleaned)
    except ValueError:
        pass
    if ":" not in cleaned:
        try:
            return ipaddress.IPv4Address(socket.inet_aton(cleaned))
        except OSError:
            return None
    return None


def _resolve_and_validate_ips(
    host: str,
    port: int,
    *,
    allow_dns_failure: bool,
) -> tuple[str, ...]:
    literal_ip = _parse_ip_literal(host)
    if literal_ip is not None:
        if _is_forbidden_ip_obj(literal_ip):
            raise ValueError(f"禁止访问非公网 IP 地址: {host}")
        return (str(literal_ip),)

    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        if allow_dns_failure:
            return ()
        raise
    if not infos:
        raise ValueError(f"域名解析结果为空: {host}")

    validated: list[str] = []
    seen: set[str] = set()
    for info in infos:
        addr_raw = str(info[4][0])
        ip_obj = _parse_ip_literal(addr_raw)
        if ip_obj is None or _is_forbidden_ip_obj(ip_obj):
            raise ValueError(f"禁止访问解析至非公网地址的主机: {host} -> {addr_raw}")
        canonical = str(ip_obj)
        if canonical not in seen:
            seen.add(canonical)
            validated.append(canonical)
    return tuple(validated)


def _has_unsafe_url_chars(raw_url: str) -> bool:
    return any(ord(ch) <= _CONTROL_CHARS_MAX_ORD or ord(ch) == 0x7F for ch in raw_url)


def _normalize_hostname(raw_host: str) -> str:
    """Normalize hostname via IDNA/ASCII so fullwidth dots and Unicode labels cannot bypass guards."""
    cleaned = raw_host.strip()
    if not cleaned:
        return ""
    if ":" in cleaned:
        return cleaned.lower().rstrip(".")
    try:
        ascii_host = cleaned.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError(f"无效的主机名: {raw_host}") from exc
    return ascii_host.strip().lower().rstrip(".")


def validate_public_https_url(
    url: str,
    *,
    allow_dns_failure: bool = True,
    skip_dns_resolution: bool = False,
) -> tuple[str, int, tuple[str, ...]]:
    """Reject non-HTTPS schemes, credentials, control chars, local names, and non-public literals/DNS IPs."""
    raw_url = str(url or "").strip()
    if not raw_url or _has_unsafe_url_chars(raw_url):
        raise ValueError(f"仅允许公开 HTTPS 地址: {url}")
    parsed = urllib.parse.urlsplit(raw_url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError(f"仅允许公开 HTTPS 地址: {url}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("禁止在 URL 中携带认证凭据")
    try:
        raw_port = parsed.port
    except ValueError as exc:
        raise ValueError(f"无效的 HTTPS 端口: {url}") from exc
    if raw_port is not None and raw_port <= 0:
        raise ValueError(f"无效的 HTTPS 端口: {url}")
    port = 443 if raw_port is None else raw_port

    host = _normalize_hostname(parsed.hostname)
    if not host or host == "localhost" or host.endswith(_FORBIDDEN_HOST_SUFFIXES):
        raise ValueError(f"禁止访问本地或内网主机: {host}")

    literal_ip = _parse_ip_literal(host)
    if literal_ip is not None:
        if _is_forbidden_ip_obj(literal_ip):
            raise ValueError(f"禁止访问非公网 IP 地址: {host}")
        return host, port, (str(literal_ip),)
    if skip_dns_resolution:
        return host, port, ()

    ips = _resolve_and_validate_ips(host, port, allow_dns_failure=allow_dns_failure)
    return host, port, ips


__all__ = [
    "_FORBIDDEN_HOST_SUFFIXES",
    "_is_forbidden_ip_obj",
    "_parse_ip_literal",
    "_resolve_and_validate_ips",
    "validate_public_https_url",
]
