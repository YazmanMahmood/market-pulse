"""The only outbound HTTP path in the application.

Everything a well-behaved crawler owes an origin is enforced here rather than
left to each collector: an identifying user agent, a per-host delay, a
robots.txt check before every request, conditional requests so an unchanged
feed costs nothing, a response size cap, and backoff that honours Retry-After.
"""

from __future__ import annotations

import json
import logging
import random
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from types import TracebackType
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx

from app.core.config import get_settings
from app.ingest.robots import RobotsCache, RobotsDecision
from app.ingest.safeurl import UnsafeURLError, validate_url

logger = logging.getLogger(__name__)

MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_ATTEMPTS = 3
# Upper bound on a server-supplied Retry-After. A feed poll is not worth
# holding a worker for twenty minutes because an origin said so.
MAX_RETRY_AFTER_SECONDS = 120.0
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
# Redirects are followed by hand so that every hop can be validated before it
# is connected to; see `_follow`. A chain longer than this is a loop or a trap.
MAX_REDIRECTS = 5
REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})


class FetchError(RuntimeError):
    """A fetch that cannot be retried usefully."""


class RobotsDisallowed(FetchError):
    """The origin's robots.txt forbids this URL."""


class UnsafeDestination(FetchError):
    """The URL points somewhere this application must not send a request.

    A subclass of `FetchError` so that a collector handling "this fetch did
    not work" handles it too, and a distinct type so that a caller which
    cares about the difference -- the source registry refusing to store a
    URL, say -- can tell an SSRF attempt from a timeout.
    """


@dataclass(frozen=True, slots=True)
class FetchResult:
    url: str
    status_code: int
    content: bytes
    headers: httpx.Headers
    elapsed_seconds: float

    @property
    def not_modified(self) -> bool:
        return self.status_code == 304

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300

    def text(self, fallback_encoding: str = "utf-8") -> str:
        charset = self.headers.get("content-type", "")
        encoding = None
        if "charset=" in charset:
            encoding = charset.split("charset=", 1)[1].split(";")[0].strip().strip('"')
        for candidate in (encoding, fallback_encoding, "latin-1"):
            if not candidate:
                continue
            try:
                return self.content.decode(candidate)
            except (LookupError, UnicodeDecodeError):
                continue
        return self.content.decode("utf-8", errors="replace")


class _HostThrottle:
    """Minimum spacing between requests to the same host."""

    def __init__(self, default_delay: float) -> None:
        self._default = default_delay
        self._next_allowed: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, host: str, delay: float | None = None) -> None:
        # robots.txt Crawl-delay wins when it asks for more than our default;
        # it never shortens our own spacing.
        spacing = max(self._default, delay or 0.0)
        with self._lock:
            now = time.monotonic()
            earliest = self._next_allowed.get(host, 0.0)
            sleep_for = max(0.0, earliest - now)
            self._next_allowed[host] = max(now, earliest) + spacing
        if sleep_for > 0:
            logger.debug("throttling %s for %.2fs", host, sleep_for)
            time.sleep(sleep_for)

    def penalise(self, host: str, seconds: float) -> None:
        """Push a host's next slot back, after a 429 or a 5xx."""
        with self._lock:
            now = time.monotonic()
            self._next_allowed[host] = max(self._next_allowed.get(host, now), now) + seconds


class PoliteClient:
    """A robots-aware, rate-limited HTTP client. Use as a context manager."""

    def __init__(
        self,
        *,
        user_agent: str | None = None,
        timeout_seconds: float | None = None,
        per_host_delay: float | None = None,
    ) -> None:
        settings = get_settings()
        self.user_agent = user_agent or settings.scraper_user_agent
        self._timeout = timeout_seconds or settings.scraper_timeout_seconds
        self._throttle = _HostThrottle(
            per_host_delay
            if per_host_delay is not None
            else settings.scraper_per_domain_delay_seconds
        )
        self._robots = RobotsCache(self.user_agent, timeout_seconds=self._timeout)
        self._client = httpx.Client(
            timeout=self._timeout,
            # Redirects are NOT followed by httpx. Each hop is a URL chosen by
            # the origin, and an origin that is allowed to be fetched can
            # redirect to the instance metadata service or to a database port.
            # `_follow` walks the chain itself and validates every hop.
            follow_redirects=False,
            headers={
                "User-Agent": self.user_agent,
                "Accept-Encoding": "gzip, deflate",
            },
        )

    def __enter__(self) -> PoliteClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def check_robots(self, url: str) -> RobotsDecision:
        return self._robots.check(url, self._client)

    @staticmethod
    def _read_capped(response: httpx.Response, url: str) -> bytes:
        """Read a response body, stopping at `MAX_RESPONSE_BYTES`.

        `response.content` would buffer the whole body first and only then
        compare it to the cap, which makes the cap a report rather than a
        limit: an origin serving a multi-gigabyte body exhausts this
        process's memory before the check ever runs. Reading in chunks and
        abandoning the response as soon as the cap is passed is the same
        policy, actually enforced.
        """
        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_bytes():
            total += len(chunk)
            if total > MAX_RESPONSE_BYTES:
                response.close()
                raise FetchError(f"{url}: response exceeds the {MAX_RESPONSE_BYTES} byte cap")
            chunks.append(chunk)
        return b"".join(chunks)

    @staticmethod
    def _guard(url: str) -> str:
        """Refuse a URL that points anywhere but the public web."""
        try:
            return validate_url(url)
        except UnsafeURLError as exc:
            raise UnsafeDestination(str(exc)) from exc

    def _follow(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        content: bytes | None = None,
        skip_robots: bool = False,
    ) -> httpx.Response:
        """Issue a request and walk its redirect chain, validating each hop.

        httpx is configured not to follow redirects, because it would resolve
        and connect to the `Location` header without asking anything about it.
        A redirect is the *origin* choosing the fetcher's next destination, so
        it gets the same check the original URL got -- scheme, port and
        resolved address -- before a socket is opened.

        A redirected POST is not re-sent. 307 and 308 require the body to be
        replayed, which for a token exchange or a paid query means doing it
        twice; 301/302/303 turn it into a GET, which is not what the caller
        asked for. Both are refused rather than guessed at.
        """
        current = self._guard(url)
        for _ in range(MAX_REDIRECTS + 1):
            request = self._client.build_request(method, current, headers=headers, content=content)
            # `stream=True`: the body is pulled by `_read_capped`, which can
            # then stop early. The caller closes it; a redirect hop is closed
            # here before the next one is issued.
            response = self._client.send(request, stream=True)

            if response.status_code not in REDIRECT_STATUS:
                return response

            location = response.headers.get("location")
            if not location:
                # A redirect status with nowhere to go. Hand it back as-is
                # rather than inventing a destination.
                return response

            response.close()
            if method != "GET":
                raise UnsafeDestination(f"{current}: refusing to follow a redirect on a {method}")

            # `urljoin` semantics, via httpx, so a relative Location resolves
            # against the URL that served it.
            target = str(httpx.URL(current).join(location))
            logger.debug("redirect %s -> %s", current, target)
            current = self._guard(target)
            # The new origin's robots.txt governs the new URL; the old one
            # said nothing about it. `skip_robots` carries through for the
            # same reasons it was set on the original request -- fetching
            # robots.txt itself, or calling an API we hold a key for.
            if not skip_robots:
                decision = self.check_robots(current)
                if not decision.allowed:
                    raise RobotsDisallowed(f"{current}: {decision.reason} (after redirect)")

        raise FetchError(f"{url}: more than {MAX_REDIRECTS} redirects")

    def get(
        self,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
        accept: str = "*/*",
        skip_robots: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> FetchResult:
        """Fetch `url`, obeying robots.txt and the per-host delay.

        `skip_robots` exists for two cases: fetching robots.txt itself, which
        must not recurse, and calling an API we hold a key for -- an
        authenticated endpoint is not a crawl target, and asking it for its
        robots.txt before every call would be nonsense. Feed and page
        collectors never set it.

        `extra_headers` carries per-request credentials for those APIs. It
        cannot override the user agent or the conditional-request headers:
        those are the fetcher's promises to the origin, not a caller's
        choice."""
        url = self._guard(url)
        host = urlsplit(url).netloc.lower()

        crawl_delay: float | None = None
        if not skip_robots:
            decision = self.check_robots(url)
            if not decision.allowed:
                raise RobotsDisallowed(f"{url}: {decision.reason}")
            crawl_delay = decision.crawl_delay

        headers = {"Accept": accept}
        # Conditional request: a feed that has not changed answers 304 with no
        # body, which costs the publisher almost nothing.
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        if extra_headers:
            reserved = {"user-agent", "if-none-match", "if-modified-since", "accept-encoding"}
            for name, value in extra_headers.items():
                if name.lower() in reserved:
                    raise FetchError(f"{name!r} is set by the fetcher and cannot be overridden")
                headers[name] = value

        last_error: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._throttle.wait(host, crawl_delay)
            started = time.monotonic()
            try:
                response = self._follow("GET", url, headers=headers, skip_robots=skip_robots)
            except httpx.HTTPError as exc:
                last_error = exc
                logger.warning("fetch failed (%s/%s) %s: %s", attempt, MAX_ATTEMPTS, url, exc)
                if attempt == MAX_ATTEMPTS:
                    break
                self._backoff(host, attempt)
                continue

            elapsed = time.monotonic() - started

            if response.status_code in RETRYABLE_STATUS and attempt < MAX_ATTEMPTS:
                # The body is streamed, so an abandoned response holds its
                # connection until it is closed.
                response.close()
                self._backoff(host, attempt, response.headers.get("Retry-After"))
                continue

            try:
                content = self._read_capped(response, url)
            finally:
                response.close()

            return FetchResult(
                url=str(response.url),
                status_code=response.status_code,
                content=content,
                headers=response.headers,
                elapsed_seconds=elapsed,
            )

        raise FetchError(f"{url}: giving up after {MAX_ATTEMPTS} attempts ({last_error})")

    def post_form(
        self,
        url: str,
        *,
        data: dict[str, str],
        extra_headers: dict[str, str] | None = None,
    ) -> FetchResult:
        """Form-encoded POST, for OAuth token exchanges.

        Token endpoints are not crawl targets: we hold credentials for them
        and they exist to be called, so robots.txt is not consulted. The
        per-host throttle still applies, and so does the size cap -- a token
        response that is megabytes long is not a token response.
        """
        return self._post(
            url,
            content=urlencode(data).encode(),
            content_type="application/x-www-form-urlencoded",
            extra_headers=extra_headers,
        )

    def post_json(
        self,
        url: str,
        *,
        payload: dict[str, Any],
        extra_headers: dict[str, str] | None = None,
    ) -> FetchResult:
        """JSON POST, for APIs whose query language needs a body."""
        return self._post(
            url,
            content=json.dumps(payload).encode(),
            content_type="application/json",
            extra_headers=extra_headers,
        )

    def _post(
        self,
        url: str,
        *,
        content: bytes,
        content_type: str,
        extra_headers: dict[str, str] | None,
    ) -> FetchResult:
        url = self._guard(url)
        host = urlsplit(url).netloc.lower()

        headers = {"Accept": "application/json", "Content-Type": content_type}
        if extra_headers:
            reserved = {"user-agent", "content-type", "accept-encoding"}
            for name, value in extra_headers.items():
                if name.lower() in reserved:
                    raise FetchError(f"{name!r} is set by the fetcher and cannot be overridden")
                headers[name] = value

        # One attempt, no retry. A POST is not assumed idempotent: retrying a
        # token request that actually succeeded can invalidate the first
        # token, and retrying a query that charged for itself charges twice.
        self._throttle.wait(host, None)
        started = time.monotonic()
        try:
            response = self._follow("POST", url, headers=headers, content=content, skip_robots=True)
        except httpx.HTTPError as exc:
            raise FetchError(f"{url}: {type(exc).__name__}") from exc

        try:
            body = self._read_capped(response, url)
        finally:
            response.close()

        return FetchResult(
            url=str(response.url),
            status_code=response.status_code,
            content=body,
            headers=response.headers,
            elapsed_seconds=time.monotonic() - started,
        )

    def _backoff(self, host: str, attempt: int, retry_after: str | None = None) -> None:
        delay = min(2.0**attempt, 30.0)
        if retry_after:
            # Retry-After may be an HTTP date rather than a count of seconds;
            # the exponential value is a reasonable stand-in for that case
            # rather than a reason to fail the fetch.
            with suppress(ValueError):
                delay = min(float(retry_after), MAX_RETRY_AFTER_SECONDS)
        # Jitter stops several feeds on one host from retrying in lockstep.
        delay += random.uniform(0, delay * 0.25)  # noqa: S311 - not security critical
        logger.info("backing off %.1fs for %s", delay, host)
        self._throttle.penalise(host, delay)
