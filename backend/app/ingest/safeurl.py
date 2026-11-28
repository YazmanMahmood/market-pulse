"""Where an outbound request is allowed to go.

The fetcher takes URLs from places the operator does not fully control: the
source registry, links inside collected feeds, social connector endpoints and
redirect headers served by the origins themselves. Any of those can point at
something that is not a public web page.

Two shapes of that matter here.

**Reaching inward.** `http://169.254.169.254/latest/meta-data/` is the cloud
instance metadata service and answers with credentials. `http://localhost:5432`
is the database. `http://10.0.0.5/admin` is whatever else is on the private
network. A fetcher that resolves and connects to whatever it is handed is a
proxy into the deployment's own network, and the response comes back through
the application where it can be read.

**Leaving the web entirely.** `file:///etc/passwd` and `ftp://` are not HTTP
and have no business in a crawler; httpx would happily open the first one.

So every outbound URL passes through `validate_url` before a connection is
made -- including each hop of a redirect chain, which is why redirects are
followed by hand in `PoliteClient` rather than left to httpx. A redirect is
the origin choosing the next URL, so an origin that is allowed to be fetched
can otherwise point the fetcher at the metadata service and be followed
without a second thought.

Validation resolves the hostname and checks every address it resolves to.
That closes the obvious bypass -- a public name with a private A record --
and narrows DNS rebinding, which this cannot fully close without pinning the
socket to the address that was checked. The remaining window is a name that
resolves publicly here and privately a moment later during the connect; the
caps on response size and redirect depth bound what that could achieve.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

#: Only the two web schemes. `file:`, `ftp:`, `gopher:` and friends are not
#: things a crawler fetches, and httpx or a redirect would otherwise accept
#: some of them.
ALLOWED_SCHEMES = frozenset({"http", "https"})

#: Ports an origin may be fetched on. A crawler talks to web servers; a URL
#: pointing at 22, 3306 or 6379 is either a mistake or an attempt to use this
#: process as a port scanner, and neither is worth supporting. 8080 and 8443
#: are here because public sites do use them.
ALLOWED_PORTS = frozenset({80, 443, 8080, 8443})

#: Addresses the fetcher must never connect to, beyond what `ipaddress`
#: already classifies. 100.64.0.0/10 is carrier-grade NAT, 198.18.0.0/15 is
#: benchmarking space, and both are routable-looking but not the public
#: internet. The metadata services are listed explicitly because they are the
#: single most valuable target of an SSRF and deserve to be unmissable in the
#: deny list rather than merely implied by "link-local".
_EXTRA_DENIED = (
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("169.254.169.254/32"),  # AWS / Azure / GCP metadata
    ipaddress.ip_network("fd00:ec2::254/128"),  # AWS IMDSv6
)


class UnsafeURLError(ValueError):
    """The URL is not somewhere this application may send a request."""


def _address_is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True only for addresses on the public internet.

    `is_global` is the right primitive and covers loopback, private ranges,
    link-local, multicast, reserved and unspecified in one check; the extras
    above cover the ranges it considers global but a crawler should not reach.
    An IPv4-mapped IPv6 address is unwrapped first, because `::ffff:127.0.0.1`
    is loopback wearing a different hat.
    """
    if isinstance(ip, ipaddress.IPv6Address):
        mapped = ip.ipv4_mapped
        if mapped is not None:
            return _address_is_public(mapped)
        if ip.sixtofour is not None:
            return _address_is_public(ip.sixtofour)

    if not ip.is_global:
        return False
    return not any(ip in network for network in _EXTRA_DENIED)


def resolve_host(host: str, port: int) -> list[str]:
    """Every address `host` resolves to, as strings.

    Raises `UnsafeURLError` when the name does not resolve: a fetch that
    cannot name its destination is not one to attempt, and letting the
    resolution failure surface here keeps the callers' error handling in one
    shape.
    """
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"{host!r} does not resolve: {exc.strerror or exc}") from exc
    # sockaddr is (host, port) for IPv4 and (host, port, flowinfo, scope)
    # for IPv6; the first element is the address in both, and is a string.
    return [str(info[4][0]) for info in infos]


def validate_url(url: str, *, resolve: bool = True) -> str:
    """Return `url` if it may be fetched, else raise `UnsafeURLError`.

    `resolve=False` skips the DNS check and validates only the shape of the
    URL. It exists for callers that validate a configured URL at load time,
    where a name that does not resolve yet is not a reason to reject the
    configuration. Nothing that is about to open a connection uses it.
    """
    parts = urlsplit(url)

    scheme = (parts.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UnsafeURLError(f"scheme {scheme or '(none)'!r} is not fetchable: {url!r}")

    # Credentials in a URL are a way of smuggling a different host past a
    # careless reader ("https://trusted.example@169.254.169.254/"), and no
    # source this fetches needs them.
    if parts.username or parts.password:
        raise UnsafeURLError(f"credentials in URL are not accepted: {url!r}")

    host = parts.hostname
    if not host:
        raise UnsafeURLError(f"no host in URL: {url!r}")

    try:
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise UnsafeURLError(f"invalid port in URL: {url!r}") from exc
    if port not in ALLOWED_PORTS:
        raise UnsafeURLError(f"port {port} is not fetchable: {url!r}")

    # A literal address in the URL is checked directly: there is nothing to
    # resolve, and skipping the check for literals would be the whole bypass.
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        literal = None
    if literal is not None:
        if not _address_is_public(literal):
            raise UnsafeURLError(f"{literal} is not a public address: {url!r}")
        return url

    if not resolve:
        return url

    addresses = resolve_host(host, port)
    if not addresses:
        raise UnsafeURLError(f"{host!r} resolved to nothing: {url!r}")
    for raw in addresses:
        # getaddrinfo hands back scoped IPv6 ("fe80::1%eth0"); the scope is
        # not part of the address.
        ip = ipaddress.ip_address(raw.split("%", 1)[0])
        if not _address_is_public(ip):
            # Every address has to be acceptable, not just one: a name with
            # both a public and a private record would otherwise be a
            # coin-flip over which the socket picks.
            raise UnsafeURLError(f"{host!r} resolves to the non-public address {ip}: {url!r}")

    return url


def is_safe_url(url: str, *, resolve: bool = True) -> bool:
    """`validate_url` as a predicate, for filtering rather than failing."""
    try:
        validate_url(url, resolve=resolve)
    except UnsafeURLError:
        return False
    return True


__all__ = [
    "ALLOWED_PORTS",
    "ALLOWED_SCHEMES",
    "UnsafeURLError",
    "is_safe_url",
    "resolve_host",
    "validate_url",
]
