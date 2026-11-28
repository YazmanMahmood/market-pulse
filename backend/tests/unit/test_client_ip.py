"""Which address the rate limiter and the audit log count against.

X-Forwarded-For is written by whoever sends the request. Trusting it by
default would let one client present a new address per request and walk
straight past the rate limiter; ignoring it behind a proxy collapses every
client into the proxy's address and makes the limiter one global bucket.
Neither is right by default, so the deployment says which it is.
"""

from __future__ import annotations

import pytest

from app.core import deps
from app.core.deps import client_ip


class _Request:
    """The two things `client_ip` reads."""

    def __init__(self, peer: str | None, forwarded: str | None = None) -> None:
        self.client = type("Peer", (), {"host": peer})() if peer else None
        self.headers = {"x-forwarded-for": forwarded} if forwarded else {}


@pytest.fixture
def hops(monkeypatch):
    def set_hops(count: int) -> None:
        settings = deps.get_settings()
        monkeypatch.setattr(
            deps, "get_settings", lambda: settings.model_copy(update={"trusted_proxy_hops": count})
        )

    return set_hops


def test_with_no_trusted_proxy_the_header_is_ignored(hops) -> None:
    """The default. Anyone can send this header, so it proves nothing."""
    hops(0)
    request = _Request("203.0.113.9", forwarded="1.2.3.4")
    assert client_ip(request) == "203.0.113.9"


def test_a_spoofed_header_cannot_shift_the_bucket(hops) -> None:
    """One trusted proxy means one entry we wrote; the rest is the client's.

    The attacker prepends whatever they like. With one hop the client is the
    entry the proxy itself observed -- the last one -- so the forged
    addresses to its left change nothing.
    """
    hops(1)
    request = _Request("10.0.0.1", forwarded="9.9.9.9, 8.8.8.8, 198.51.100.7")
    assert client_ip(request) == "198.51.100.7"

    # A different forgery, same real client: the bucket does not move.
    other = _Request("10.0.0.1", forwarded="1.1.1.1, 198.51.100.7")
    assert client_ip(other) == "198.51.100.7"


def test_two_trusted_hops_step_back_two_entries(hops) -> None:
    """client -> proxy1 -> proxy2 -> api.

    proxy1 appended the client's address, proxy2 appended proxy1's. So the
    client is two from the right, and "203.0.113.5" is forgery the client
    prepended.
    """
    hops(2)
    request = _Request("10.0.0.1", forwarded="203.0.113.5, 198.51.100.7, 198.51.100.8")
    assert client_ip(request) == "198.51.100.7"


def test_a_short_chain_falls_back_to_its_first_entry(hops) -> None:
    """Fewer proxies than configured: do not index off the front."""
    hops(3)
    request = _Request("10.0.0.1", forwarded="203.0.113.5")
    assert client_ip(request) == "203.0.113.5"


def test_a_missing_header_falls_back_to_the_peer(hops) -> None:
    hops(1)
    assert client_ip(_Request("10.0.0.1")) == "10.0.0.1"


def test_no_peer_at_all_is_named_rather_than_crashing(hops) -> None:
    hops(0)
    assert client_ip(_Request(None)) == "unknown"
