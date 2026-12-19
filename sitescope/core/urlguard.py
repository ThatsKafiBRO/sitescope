"""Address normalisation and the address guard. Pure: no DNS, no network.

The caller resolves the host name and passes the resolved IP in, so the same
check runs again on every request the browser makes (DNS rebinding).
"""

import re
from ipaddress import IPv4Address, IPv6Address, IPv6Network, ip_address
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

from sitescope.core.models import SiteRef

Reason = Literal[
    "scheme",
    "port",
    "empty_host",
    "userinfo",
    "invalid_host",
    "ip_literal_host",
    "metadata",
    "embedded_ipv4",
    "private_ip",
    "invalid_ip",
]

_DEFAULT_PORTS = {"http": 80, "https": 443}
_METADATA_HOST = "metadata.google.internal"
_METADATA_IP = IPv4Address("169.254.169.254")
# IPv6 ranges that carry an IPv4 address in the low 32 bits: compatible, mapped, translated, NAT64.
_LOW32_NETWORKS = [
    IPv6Network(n)
    for n in ("::/96", "::ffff:0:0/96", "::ffff:0:0:0/96", "64:ff9b::/96")
]
_LOCAL_NAT64 = IPv6Network("64:ff9b:1::/48")
# Underscores are not valid host names but exist in DNS, and pages load resources from them.
_HOST = re.compile(r"[a-z0-9_-]+(\.[a-z0-9_-]+)*")
# Python's IDNA folds or drops these; browsers keep them, so the two would visit different hosts.
_IDNA_DEVIATIONS = frozenset(
    "\u00df\u03c2\u200c\u200d"
)  # sharp s, final sigma, ZWNJ, ZWJ
# A host whose last label is a number is an IPv4 address to browsers: 127.1, 0x7f000001, 017700000001.
_NUMERIC_LABEL = re.compile(r"0x[0-9a-f]*|[0-9]+")


def normalize(url: str) -> SiteRef:
    """Parse a user-supplied address; raise ValueError when it is not a plain http(s) address.

    The host is lower case without a leading ``www.``, so http/https and www/non-www
    are the same site while subdomains stay separate. Run check_address before visiting.
    """
    parts = urlsplit(url.strip())
    if parts.scheme not in _DEFAULT_PORTS:
        raise ValueError("only http and https addresses are accepted")
    if "@" in parts.netloc:
        raise ValueError("addresses with user information are not accepted")
    raw_host = parts.hostname or ""
    if _IDNA_DEVIATIONS & set(raw_host):
        raise ValueError("the host name has characters that are not accepted")
    # IDNA also folds look-alike spellings (full-width digits and dots) to ASCII.
    host = raw_host.encode("idna").decode().lower().removesuffix(".")
    if not _HOST.fullmatch(host):
        raise ValueError("the address has no valid host name")
    port = parts.port
    netloc = host if port in (None, _DEFAULT_PORTS[parts.scheme]) else f"{host}:{port}"
    site = host.removeprefix("www.")
    return SiteRef(
        host=site if "." in site else host,
        start_url=urlunsplit(
            (parts.scheme, netloc, parts.path or "/", parts.query, "")
        ),
    )


def check_address(
    scheme: str, host: str, port: int, ip: str, *, allow_private_hosts: bool = False
) -> Reason | None:
    """Return why the server must not connect to this address, or None when it may.

    ``ip`` is the address ``host`` resolved to. ``allow_private_hosts`` is for tests only:
    it lets local addresses, IP-literal hosts and other ports through, never cloud metadata.
    """
    if scheme.lower() not in _DEFAULT_PORTS:
        return "scheme"
    if not allow_private_hosts and port not in _DEFAULT_PORTS.values():
        return "port"

    host = host.lower().removesuffix(".")
    if host.startswith("[") and host.endswith("]") and ":" in host:
        host = host[1:-1]
    if not host:
        return "empty_host"
    if "@" in host:
        return "userinfo"
    if host == _METADATA_HOST:
        return "metadata"
    if ":" in host or _NUMERIC_LABEL.fullmatch(host.rsplit(".", 1)[-1]):
        try:
            literal = ip_address(host)
        except ValueError:
            return "ip_literal_host"  # decimal, hex, octal or shortened spelling
        reason = _ip_reason(literal, allow_private_hosts)
        if reason == "metadata" or not allow_private_hosts:
            return "metadata" if reason == "metadata" else "ip_literal_host"
        if reason:
            return reason
    elif not _HOST.fullmatch(host):
        return "invalid_host"

    try:
        resolved = ip_address(ip)
    except ValueError:
        return "invalid_ip"
    return _ip_reason(resolved, allow_private_hosts)


def _ip_reason(
    ip: IPv4Address | IPv6Address, allow_private_hosts: bool
) -> Reason | None:
    embedded = _embedded_ipv4(ip)
    if _METADATA_IP in (ip, *embedded):
        return "metadata"
    if embedded:
        return "embedded_ipv4"
    # is_global is False for private, loopback, link-local, CGNAT and reserved ranges.
    site_local = isinstance(ip, IPv6Address) and ip.is_site_local
    if not allow_private_hosts and (not ip.is_global or ip.is_multicast or site_local):
        return "private_ip"
    return None


def _embedded_ipv4(ip: IPv4Address | IPv6Address) -> list[IPv4Address]:
    """IPv4 addresses an IPv6 address carries: compatible, mapped, 6to4, Teredo and NAT64."""
    number = int(ip)
    if isinstance(ip, IPv4Address) or number <= 1:  # :: and ::1 carry nothing
        return []
    found = [ip.sixtofour] if ip.sixtofour else []
    found.extend(ip.teredo or ())
    if any(ip in network for network in _LOW32_NETWORKS):
        found.append(IPv4Address(number & 0xFFFFFFFF))
    if (
        ip in _LOCAL_NAT64
    ):  # RFC 6052 /48 layout: the address sits around the reserved byte
        found.append(IPv4Address((number >> 64 & 0xFFFF) << 16 | number >> 40 & 0xFFFF))
    return found
