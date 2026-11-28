"""Where the fetcher is allowed to send a request.

The fetcher is handed URLs from the source registry, from links inside
collected feeds and from `Location` headers served by origins. Any of those
can point at the cloud metadata service, at the database, or at something
that is not HTTP at all.
"""

from __future__ import annotations

import pytest

from app.ingest.safeurl import UnsafeURLError, is_safe_url, validate_url


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/x",
        "gopher://example.com/",
        "data:text/plain,hello",
        "//example.com/no-scheme",
    ],
)
def test_non_web_schemes_are_refused(url: str) -> None:
    with pytest.raises(UnsafeURLError):
        validate_url(url, resolve=False)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "http://localhost:8080/",
        "http://[::1]/",
        "http://10.0.0.5/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.64.0.1/",
        "http://198.18.0.1/",
        "http://0.0.0.0/",
    ],
)
def test_private_and_metadata_addresses_are_refused(url: str) -> None:
    """The ranges an SSRF is actually aimed at.

    169.254.169.254 is the one that matters most: on AWS, Azure and GCP it
    answers with instance credentials, and a fetcher that will GET it is a
    credential disclosure with extra steps.
    """
    with pytest.raises(UnsafeURLError):
        validate_url(url)


def test_ipv4_mapped_ipv6_loopback_is_refused() -> None:
    """`::ffff:127.0.0.1` is loopback wearing a different hat."""
    with pytest.raises(UnsafeURLError):
        validate_url("http://[::ffff:127.0.0.1]/")


def test_credentials_in_the_url_are_refused() -> None:
    """`https://trusted.example@169.254.169.254/` reads as the wrong host."""
    with pytest.raises(UnsafeURLError, match="credentials"):
        validate_url("https://trusted.example@169.254.169.254/", resolve=False)


@pytest.mark.parametrize("port", [22, 3306, 5432, 6379, 9200, 11211])
def test_non_web_ports_are_refused(port: int) -> None:
    with pytest.raises(UnsafeURLError, match="port"):
        validate_url(f"http://example.com:{port}/", resolve=False)


@pytest.mark.parametrize("port", [80, 443, 8080, 8443])
def test_web_ports_are_allowed(port: int) -> None:
    assert validate_url(f"https://example.com:{port}/x", resolve=False)


def test_a_public_literal_address_is_allowed() -> None:
    assert validate_url("https://93.184.216.34/") == "https://93.184.216.34/"


def test_a_name_resolving_to_a_private_address_is_refused(monkeypatch) -> None:
    """The bypass a scheme-and-literal check alone would miss.

    An attacker controlling a DNS record points a perfectly ordinary-looking
    name at 127.0.0.1. Nothing about the URL's text is suspicious, so the
    check has to be on what it resolves to.
    """
    import app.ingest.safeurl as safeurl

    monkeypatch.setattr(safeurl, "resolve_host", lambda host, port: ["127.0.0.1"])
    with pytest.raises(UnsafeURLError, match="non-public"):
        validate_url("https://totally-normal.example/")


def test_every_resolved_address_must_be_public(monkeypatch) -> None:
    """One public record does not excuse a private one.

    A name with both would otherwise be a coin flip over which address the
    socket happens to pick.
    """
    import app.ingest.safeurl as safeurl

    monkeypatch.setattr(safeurl, "resolve_host", lambda host, port: ["93.184.216.34", "10.1.2.3"])
    assert is_safe_url("https://mixed.example/") is False


def test_a_name_that_does_not_resolve_is_refused(monkeypatch) -> None:
    import socket

    import app.ingest.safeurl as safeurl

    def boom(host: str, port: int, **kwargs: object) -> None:
        raise socket.gaierror(-2, "Name or service not known")

    monkeypatch.setattr(safeurl.socket, "getaddrinfo", boom)
    with pytest.raises(UnsafeURLError, match="does not resolve"):
        validate_url("https://nowhere.invalid/")


def test_resolve_false_skips_dns_but_not_the_rest() -> None:
    """Shape-only validation, for checking a configured URL at load time."""
    assert validate_url("https://example.com/feed.xml", resolve=False)
    with pytest.raises(UnsafeURLError):
        validate_url("http://127.0.0.1/", resolve=False)
