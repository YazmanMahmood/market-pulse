"""robots.txt fetching, caching and evaluation.

Policy follows RFC 9309:

* 2xx  - parse and obey.
* 4xx  - no rules published, so everything is allowed.
* 5xx or a network failure - treated as "disallow everything" for a cooling-off
  period. An origin that is failing is exactly when we should not be hammering
  it, and assuming permission from a broken response is the wrong default.

**The rule matcher is written here rather than taken from
`urllib.robotparser`.** The stdlib parser is not RFC 9309 and gets two things
wrong that matter to a crawler reading Pakistani news sites:

1. *No wildcards.* `RuleLine.applies_to` is a bare `str.startswith`, so
   `Disallow: /*/feed/` is matched literally and never fires. Several
   publishers -- ARY among them -- disallow their feeds with exactly that
   pattern.
2. *First match wins.* The stdlib returns the first rule that matches in file
   order, so a group opening with `Allow: /` silently neuters every
   `Disallow` beneath it. RFC 9309 section 2.2.2 specifies that the **most
   specific** (longest) pattern wins, with `Allow` breaking a tie.

Together those two defects turn a file that forbids feed access into a full
allow, which is the opposite of the conclusion this module exists to reach.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from app.ingest.safeurl import UnsafeURLError, validate_url

logger = logging.getLogger(__name__)

# How long a parsed robots.txt stays usable before it is re-fetched.
CACHE_TTL_SECONDS = 6 * 60 * 60
# How long a failed fetch keeps the host blocked before we try again.
FAILURE_TTL_SECONDS = 15 * 60
# A robots.txt larger than this is not a robots.txt.
MAX_ROBOTS_BYTES = 512 * 1024
# robots.txt is often served from a redirect (http -> https, apex -> www).
# Each hop is validated, so the chain is walked by hand and kept short.
MAX_ROBOTS_REDIRECTS = 3


@dataclass(frozen=True, slots=True)
class RobotsDecision:
    allowed: bool
    reason: str
    crawl_delay: float | None = None


def _compile_pattern(pattern: str) -> re.Pattern[str]:
    """Turn a robots path pattern into a regex.

    `*` is any run of characters and a trailing `$` anchors the end; every
    other character is literal. Both are RFC 9309 section 2.2.3.
    """
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    regex = ".*".join(re.escape(part) for part in body.split("*"))
    return re.compile(f"^{regex}{'$' if anchored else ''}")


@dataclass(frozen=True, slots=True)
class _Rule:
    allow: bool
    # The raw pattern is kept because precedence is decided by its length.
    pattern: str
    regex: re.Pattern[str]


@dataclass(slots=True)
class _Group:
    agents: list[str]
    rules: list[_Rule]
    crawl_delay: float | None = None


class RuleSet:
    """The rules from one robots.txt, evaluated per RFC 9309."""

    def __init__(self, groups: list[_Group], user_agent: str) -> None:
        self._group = self._select(groups, user_agent)

    @staticmethod
    def _product_token(user_agent: str) -> str:
        # "MarketPulseBot/0.1 (+url)" -> "marketpulsebot"
        return user_agent.split("/")[0].strip().lower()

    @classmethod
    def _select(cls, groups: list[_Group], user_agent: str) -> _Group | None:
        """Pick the single most specific group that applies to us.

        RFC 9309: a crawler obeys exactly one group -- the one whose
        user-agent token is the longest match for its own name -- and falls
        back to `*` only when no named group matches.
        """
        token = cls._product_token(user_agent)
        best: _Group | None = None
        best_len = -1
        wildcard: _Group | None = None

        for group in groups:
            for agent in group.agents:
                name = agent.lower()
                if name == "*":
                    if wildcard is None:
                        wildcard = group
                    continue
                # A robots file naming "marketpulsebot" should match the UA
                # "MarketPulseBot/0.1".
                if token.startswith(name) and len(name) > best_len:
                    best, best_len = group, len(name)

        return best or wildcard

    def can_fetch(self, url: str) -> bool:
        if self._group is None:
            return True

        parts = urlsplit(url)
        path = parts.path or "/"
        if parts.query:
            path = f"{path}?{parts.query}"

        winner: _Rule | None = None
        for rule in self._group.rules:
            if not rule.regex.match(path):
                continue
            if winner is None or len(rule.pattern) > len(winner.pattern):
                winner = rule
            elif len(rule.pattern) == len(winner.pattern) and rule.allow:
                # Equally specific: Allow wins (RFC 9309 section 2.2.2).
                winner = rule

        return True if winner is None else winner.allow

    @property
    def crawl_delay(self) -> float | None:
        return self._group.crawl_delay if self._group else None


def parse_robots(text: str, user_agent: str) -> RuleSet:
    """Parse robots.txt content into the rule set that applies to `user_agent`."""
    groups: list[_Group] = []
    current: _Group | None = None
    # Consecutive User-agent lines share one group; the first rule line after
    # them closes the header and starts the body.
    accepting_agents = False

    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        field, _, value = line.partition(":")
        field = field.strip().lower()
        value = value.strip()

        if field == "user-agent":
            if current is None or not accepting_agents:
                current = _Group(agents=[], rules=[])
                groups.append(current)
                accepting_agents = True
            current.agents.append(value)
            continue

        if current is None:
            # A rule before any User-agent line belongs to no group.
            continue
        accepting_agents = False

        if field in ("allow", "disallow"):
            if field == "disallow" and not value:
                # "Disallow:" with an empty value disallows nothing.
                continue
            if not value:
                continue
            current.rules.append(
                _Rule(allow=field == "allow", pattern=value, regex=_compile_pattern(value))
            )
        elif field == "crawl-delay":
            try:
                current.crawl_delay = float(value)
            except ValueError:
                logger.debug("ignoring unparseable crawl-delay %r", value)

    return RuleSet(groups, user_agent)


@dataclass(slots=True)
class _CacheEntry:
    rules: RuleSet | None
    fetched_at: float
    expires_at: float
    # Set when the fetch itself failed, so the reason can be reported upward
    # instead of being reduced to a bare False.
    failure: str | None = None


class RobotsCache:
    """Per-origin robots.txt cache. Safe to share across threads."""

    def __init__(self, user_agent: str, timeout_seconds: float = 15.0) -> None:
        self._user_agent = user_agent
        self._timeout = timeout_seconds
        self._entries: dict[str, _CacheEntry] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _origin(url: str) -> str:
        parts = urlsplit(url)
        if not parts.scheme or not parts.netloc:
            raise ValueError(f"cannot determine origin for {url!r}")
        return f"{parts.scheme}://{parts.netloc}"

    def _get(self, url: str, client: httpx.Client) -> httpx.Response:
        """Fetch `url`, following redirects only to destinations we may reach.

        httpx is told not to follow them: `Location` is chosen by the origin,
        and an origin allowed to serve robots.txt is not thereby allowed to
        point this fetcher at a private address. Walking the chain here means
        every hop goes through the same check the first URL did.
        """
        current = validate_url(url)
        for _ in range(MAX_ROBOTS_REDIRECTS + 1):
            response = client.get(
                current,
                timeout=self._timeout,
                follow_redirects=False,
                headers={"User-Agent": self._user_agent, "Accept": "text/plain,*/*"},
            )
            if response.status_code not in {301, 302, 303, 307, 308}:
                return response
            location = response.headers.get("location")
            if not location:
                return response
            current = validate_url(str(httpx.URL(current).join(location)))
        raise UnsafeURLError(f"{url}: more than {MAX_ROBOTS_REDIRECTS} redirects")

    def _fetch(self, origin: str, client: httpx.Client) -> _CacheEntry:
        now = time.monotonic()
        robots_url = f"{origin}/robots.txt"
        try:
            response = self._get(robots_url, client)
        except UnsafeURLError as exc:
            # Not a transport failure: this origin, or something it redirected
            # to, is not a place this application may send a request. Cached
            # as a failure, which means "disallow" -- the correct answer.
            logger.warning("robots.txt for %s is not fetchable: %s", origin, exc)
            return _CacheEntry(
                rules=None,
                fetched_at=now,
                expires_at=now + FAILURE_TTL_SECONDS,
                failure=f"robots.txt destination refused: {exc}",
            )
        except httpx.HTTPError as exc:
            logger.warning("robots.txt unreachable for %s: %s", origin, exc)
            return _CacheEntry(
                rules=None,
                fetched_at=now,
                expires_at=now + FAILURE_TTL_SECONDS,
                failure=f"robots.txt unreachable: {type(exc).__name__}",
            )

        if response.status_code >= 500:
            logger.warning("robots.txt returned %s for %s", response.status_code, origin)
            return _CacheEntry(
                rules=None,
                fetched_at=now,
                expires_at=now + FAILURE_TTL_SECONDS,
                failure=f"robots.txt returned HTTP {response.status_code}",
            )

        if response.status_code >= 400:
            # No rules published. RFC 9309: full allow.
            return _CacheEntry(
                rules=parse_robots("", self._user_agent),
                fetched_at=now,
                expires_at=now + CACHE_TTL_SECONDS,
            )

        body = response.content[:MAX_ROBOTS_BYTES].decode("utf-8", errors="replace")

        # Some origins sit behind a WAF that answers 200 with an HTML error
        # page. That is not a robots.txt, and parsing it would yield an empty
        # rule set that reads as "allow everything" -- the wrong conclusion to
        # draw from a blocked request.
        if _looks_like_html(body):
            logger.warning("robots.txt for %s looks like HTML; treating as unavailable", origin)
            return _CacheEntry(
                rules=None,
                fetched_at=now,
                expires_at=now + FAILURE_TTL_SECONDS,
                failure="robots.txt response was HTML, not a robots file",
            )

        return _CacheEntry(
            rules=parse_robots(body, self._user_agent),
            fetched_at=now,
            expires_at=now + CACHE_TTL_SECONDS,
        )

    def _entry_for(self, origin: str, client: httpx.Client) -> _CacheEntry:
        with self._lock:
            cached = self._entries.get(origin)
            if cached is not None and cached.expires_at > time.monotonic():
                return cached

        # Fetched outside the lock so a slow origin cannot stall every other
        # host; a duplicate fetch on a cold cache is cheaper than that.
        entry = self._fetch(origin, client)
        with self._lock:
            self._entries[origin] = entry
        return entry

    def check(self, url: str, client: httpx.Client) -> RobotsDecision:
        """Decide whether `url` may be fetched."""
        origin = self._origin(url)
        entry = self._entry_for(origin, client)

        if entry.rules is None:
            return RobotsDecision(allowed=False, reason=entry.failure or "robots.txt unavailable")

        if not entry.rules.can_fetch(url):
            return RobotsDecision(
                allowed=False,
                reason=f"disallowed by {origin}/robots.txt for {self._user_agent!r}",
            )

        delay = entry.rules.crawl_delay
        return RobotsDecision(
            allowed=True,
            reason="allowed",
            crawl_delay=float(delay) if delay is not None else None,
        )

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


def _looks_like_html(body: str) -> bool:
    head = body.lstrip()[:200].lower()
    return head.startswith(("<!doctype html", "<html", "<head", "<body")) or "<title>" in head
