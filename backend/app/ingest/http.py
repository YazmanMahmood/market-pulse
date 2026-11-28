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

logger = logging.getLogger(__name__)

MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_ATTEMPTS = 3
# Upper bound on a server-supplied Retry-After. A feed poll is not worth
# holding a worker for twenty minutes because an origin said so.
MAX_RETRY_AFTER_SECONDS = 120.0
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


class FetchError(RuntimeError):
    """A fetch that cannot be retried usefully."""


class RobotsDisallowed(FetchError):
    """The origin's robots.txt forbids this URL."""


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
            follow_redirects=True,
            # A redirect chain longer than this is a loop or a trap.
            max_redirects=5,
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
        host = urlsplit(url).netloc.lower()
        if not host:
            raise FetchError(f"no host in URL: {url!r}")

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
                response = self._client.get(url, headers=headers)
            except httpx.HTTPError as exc:
                last_error = exc
                logger.warning("fetch failed (%s/%s) %s: %s", attempt, MAX_ATTEMPTS, url, exc)
                if attempt == MAX_ATTEMPTS:
                    break
                self._backoff(host, attempt)
                continue

            elapsed = time.monotonic() - started

            if response.status_code in RETRYABLE_STATUS and attempt < MAX_ATTEMPTS:
                self._backoff(host, attempt, response.headers.get("Retry-After"))
                continue

            content = response.content
            if len(content) > MAX_RESPONSE_BYTES:
                raise FetchError(
                    f"{url}: response of {len(content)} bytes exceeds the "
                    f"{MAX_RESPONSE_BYTES} byte cap"
                )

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
        host = urlsplit(url).netloc.lower()
        if not host:
            raise FetchError(f"no host in URL: {url!r}")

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
            response = self._client.post(url, content=content, headers=headers)
        except httpx.HTTPError as exc:
            raise FetchError(f"{url}: {type(exc).__name__}") from exc

        body = response.content
        if len(body) > MAX_RESPONSE_BYTES:
            raise FetchError(f"{url}: response exceeds the {MAX_RESPONSE_BYTES} byte cap")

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
