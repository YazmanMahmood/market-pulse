"""The fetcher's destination rules, exercised through `PoliteClient`.

`tests/unit/test_safeurl.py` covers the URL policy itself. This covers the
wiring: that the policy is actually consulted before a socket is opened, that
it is consulted again for every redirect hop, and that the response size cap
is a limit rather than a report.
"""

from __future__ import annotations

import httpx
import pytest

from app.ingest.http import MAX_RESPONSE_BYTES, FetchError, PoliteClient, UnsafeDestination
from app.ingest.robots import RobotsDecision


@pytest.fixture
def client(monkeypatch) -> PoliteClient:
    """A client with robots.txt, the per-host delay and DNS stubbed out.

    None of the three is what these tests are about. DNS in particular has to
    be stubbed because the `.example` names below deliberately do not resolve
    -- the point is to exercise the destination policy, and a resolution
    failure would short-circuit it before the interesting part. Literal
    addresses are checked without DNS, so the metadata-service and private
    cases are unaffected by this.
    """
    import app.ingest.safeurl as safeurl

    monkeypatch.setattr(safeurl, "resolve_host", lambda host, port: ["93.184.216.34"])

    polite = PoliteClient(per_host_delay=0.0)
    monkeypatch.setattr(
        polite, "check_robots", lambda url: RobotsDecision(allowed=True, reason="stubbed")
    )
    return polite


def _mount(polite: PoliteClient, handler) -> None:
    """Replace the client's transport with an in-process handler."""
    polite._client = httpx.Client(
        transport=httpx.MockTransport(handler),
        follow_redirects=False,
        headers={"User-Agent": polite.user_agent},
    )


class TestDestinations:
    def test_a_private_address_is_refused_before_connecting(self, client) -> None:
        def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
            raise AssertionError("a request was made to a private address")

        _mount(client, handler)
        with pytest.raises(UnsafeDestination):
            client.get("http://169.254.169.254/latest/meta-data/")

    def test_a_non_http_scheme_is_refused(self, client) -> None:
        with pytest.raises(UnsafeDestination):
            client.get("file:///etc/passwd")

    def test_a_post_to_a_private_address_is_refused(self, client) -> None:
        with pytest.raises(UnsafeDestination):
            client.post_json("http://127.0.0.1:8080/x", payload={"a": 1})


class TestRedirects:
    def test_a_redirect_into_the_private_network_is_not_followed(self, client) -> None:
        """The hole that `follow_redirects=True` left open.

        The first URL is a perfectly ordinary public one and passes every
        check. The origin then answers 302 to the metadata service, and httpx
        -- left to its own devices -- resolves and fetches it. A redirect is
        the origin choosing our next destination, so it gets checked too.
        """
        seen: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(str(request.url))
            if request.url.host == "news.example":
                return httpx.Response(
                    302, headers={"location": "http://169.254.169.254/latest/meta-data/"}
                )
            raise AssertionError("followed a redirect to the metadata service")

        _mount(client, handler)
        with pytest.raises(UnsafeDestination):
            client.get("https://news.example/story")

        assert seen == ["https://news.example/story"]

    def test_an_allowed_redirect_is_followed(self, client) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/old":
                return httpx.Response(301, headers={"location": "https://news.example/new"})
            return httpx.Response(200, content=b"arrived")

        _mount(client, handler)
        result = client.get("https://news.example/old")
        assert result.ok
        assert result.content == b"arrived"

    def test_a_relative_redirect_resolves_against_the_current_url(self, client) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/a/b":
                return httpx.Response(302, headers={"location": "../c"})
            assert request.url.path == "/c"
            return httpx.Response(200, content=b"ok")

        _mount(client, handler)
        assert client.get("https://news.example/a/b").content == b"ok"

    def test_a_redirect_loop_gives_up(self, client) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(302, headers={"location": "https://news.example/loop"})

        _mount(client, handler)
        with pytest.raises(FetchError, match="redirects"):
            client.get("https://news.example/loop")

    def test_a_post_is_not_redirected(self, client) -> None:
        """Replaying a POST is not safe and turning it into a GET is not it either.

        A token exchange replayed can invalidate the first token; a paid
        query replayed charges twice.
        """

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(307, headers={"location": "https://other.example/token"})

        _mount(client, handler)
        with pytest.raises(UnsafeDestination, match="redirect"):
            client.post_form("https://api.example/token", data={"grant_type": "x"})


class TestResponseCap:
    def test_an_oversized_body_is_abandoned_rather_than_buffered(self, client) -> None:
        """The cap has to stop the read, not measure it afterwards.

        `response.content` would pull the whole body into memory first and
        only then compare it to the cap, which makes a multi-gigabyte
        response an out-of-memory kill rather than a refused fetch.
        """
        chunk = b"x" * 65536
        delivered = 0

        def body():
            nonlocal delivered
            # Far more than the cap, and an assertion that we stop early: if
            # the whole generator is drained the cap did nothing.
            for _ in range((MAX_RESPONSE_BYTES // len(chunk)) * 4):
                delivered += len(chunk)
                yield chunk

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=body())

        _mount(client, handler)
        with pytest.raises(FetchError, match="cap"):
            client.get("https://news.example/huge")

        assert delivered <= MAX_RESPONSE_BYTES + len(chunk), (
            "the whole body was read before the cap was applied"
        )

    def test_a_body_within_the_cap_is_returned_whole(self, client) -> None:
        payload = b"y" * 1024

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=payload)

        _mount(client, handler)
        assert client.get("https://news.example/small").content == payload
