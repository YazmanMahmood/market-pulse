"""The connectors. Three that collect, one that needs a key, one that does not.

Each is small because the hard parts live elsewhere: robots.txt, the per-host
delay, conditional requests and the size cap are enforced by
`app.ingest.http.PoliteClient`, feed parsing is the same `app.ingest.rss`
module the news crawler uses, and permission is decided by the registry
before a connector is constructed.

What each one is allowed to read, and what it cannot see, is recorded in
`config/social.yaml` next to the basis for reading it at all.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime, timedelta
from html import unescape
from typing import Any
from urllib.parse import quote, urlsplit

from app.core.config import get_settings
from app.db.models.social import SocialWatch
from app.ingest.http import FetchError, RobotsDisallowed
from app.ingest.rss import parse_feed
from app.social.base import (
    CollectedItem,
    CollectionOutcome,
    Refused,
    SocialConnector,
    parse_timestamp,
)
from app.social.official import OFFICIAL_CONNECTORS

logger = logging.getLogger(__name__)

# A YouTube channel id. The feed endpoint accepts these and not handles, so
# a handle is rejected at watch-creation time with an explanation rather
# than failing silently on every poll.
CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
HASHTAG_RE = re.compile(r"^[0-9A-Za-z_؀-ۿ]{2,60}$")
TAG_STRIP_RE = re.compile(r"<[^>]+>")


def strip_markup(value: Any) -> str:
    """Mastodon serves post text as HTML. Reduce it to readable plain text.

    Tags out, then entities decoded -- in that order, because decoding first
    would turn an escaped `&lt;b&gt;` into a tag the stripper then eats. The
    excerpt is shown to a reader and sent to a model, and `We&#39;re` in both
    places is noise that makes a real post look like broken data.
    """
    text = TAG_STRIP_RE.sub(" ", str(value or ""))
    return " ".join(unescape(text).split())


class YouTubeConnector(SocialConnector):
    """Public channel uploads, via the Atom feed YouTube publishes.

    **Unreachable, and deliberately kept.** YouTube is registered as
    unavailable because youtube.com/robots.txt disallows /feeds/videos.xml
    for all user agents -- found by running this connector, not by reading
    about it. Two independent gates now stop it: the registry refuses before
    the connector is constructed, and the fetcher would refuse again on
    robots.txt.

    It stays in the tree because the position is about robots.txt rather than
    about the code: an operator with a crawler agreement, or one switching to
    the YouTube Data API, has the parsing and normalisation already written.
    Deleting it would not make the product more compliant, and flipping the
    registry alone would still not make it collect.
    """

    platform_key = "youtube"
    FEED = "https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"

    def supports(self, watch: SocialWatch) -> bool:
        return watch.kind.value == "channel"

    def collect(self, watch: SocialWatch) -> CollectionOutcome:
        channel_id = watch.value.strip()
        if not CHANNEL_ID_RE.match(channel_id):
            raise Refused(
                f"{channel_id!r} is not a channel id. YouTube's feed endpoint takes the "
                "24-character UC... id, not an @handle; open the channel's page source "
                "to find it."
            )

        url = self.FEED.format(channel_id=channel_id)
        try:
            result = self.client.get(url, accept="application/atom+xml, application/xml")
        except RobotsDisallowed as exc:
            raise Refused(f"robots.txt disallows this feed: {exc}") from exc
        except FetchError as exc:
            return CollectionOutcome(status="failed", note=f"fetch failed: {exc}"[:400])

        if result.status_code == 404:
            # Documented flakiness since December 2025, and also what a
            # deleted or renamed channel looks like. Reported, not retried
            # into a tight loop.
            return CollectionOutcome(
                status="failed",
                http_status=404,
                note="YouTube returned 404 for this channel feed; it may be gone, or the "
                "endpoint may be having one of its intermittent outages.",
            )
        if result.status_code in (401, 403):
            raise Refused(f"YouTube refused the request (HTTP {result.status_code}).")
        if not result.ok:
            return CollectionOutcome(
                status="failed",
                http_status=result.status_code,
                note=f"HTTP {result.status_code}",
            )

        parsed = parse_feed(result.content)
        items = [
            CollectedItem(
                url=entry.link,
                title=entry.title,
                # The channel's own description text for the video, as
                # syndicated. Truncated by the base class.
                excerpt=entry.summary,
                author_name=entry.author or parsed.feed_title,
                source_name=parsed.feed_title or "YouTube",
                external_id=entry.guid,
                posted_at=entry.published_at,
            )
            for entry in parsed.items
        ]
        return self.finish(items)


class MastodonConnector(SocialConnector):
    """Public hashtag timelines from one Fediverse instance.

    The documented public API, unauthenticated, as most instances serve it.
    Only hashtag timelines are used: several large instances gate the
    unauthenticated *public* timeline, and working around that would be
    exactly the kind of access-restriction bypass this system refuses.
    """

    platform_key = "mastodon"

    def supports(self, watch: SocialWatch) -> bool:
        return watch.kind.value == "hashtag"

    def _endpoint(self, tag: str) -> str:
        host = self.platform.host or "mastodon.social"
        limit = min(self.platform.max_items_per_poll, 40)
        return f"https://{host}/api/v1/timelines/tag/{quote(tag)}?limit={limit}"

    def collect(self, watch: SocialWatch) -> CollectionOutcome:
        tag = watch.value.strip().lstrip("#")
        if not HASHTAG_RE.match(tag):
            raise Refused(f"{watch.value!r} is not a usable hashtag.")

        try:
            result = self.client.get(self._endpoint(tag), accept="application/json")
        except RobotsDisallowed as exc:
            raise Refused(f"this instance's robots.txt disallows the API: {exc}") from exc
        except FetchError as exc:
            return CollectionOutcome(status="failed", note=f"fetch failed: {exc}"[:400])

        if result.status_code in (401, 403, 422):
            # 422 is how Mastodon declines an unauthenticated timeline read.
            raise Refused(
                f"this instance requires authentication for that timeline "
                f"(HTTP {result.status_code}). We do not authenticate to read public "
                f"timelines, so this watch is disabled."
            )
        if not result.ok:
            return CollectionOutcome(
                status="failed", http_status=result.status_code, note=f"HTTP {result.status_code}"
            )

        try:
            payload = json.loads(result.content)
        except json.JSONDecodeError:
            return CollectionOutcome(status="failed", note="response was not JSON")
        if not isinstance(payload, list):
            return CollectionOutcome(status="failed", note="unexpected response shape")

        host = self.platform.host or "mastodon.social"
        items: list[CollectedItem] = []
        for status in payload:
            if not isinstance(status, dict):
                continue
            url = status.get("url") or status.get("uri")
            if not url:
                continue
            account = status.get("account") or {}
            items.append(
                CollectedItem(
                    url=str(url),
                    # Mastodon posts have no title. The first line of the
                    # text stands in, and the UI labels the platform, so a
                    # reader is never told a post had a headline it did not.
                    title=None,
                    excerpt=strip_markup(status.get("content")),
                    author_name=account.get("display_name") or account.get("username"),
                    author_handle=account.get("acct"),
                    source_name=host,
                    external_id=str(status.get("id") or "") or None,
                    language=status.get("language"),
                    posted_at=parse_timestamp(status.get("created_at")),
                )
            )
        return self.finish(items)


class WebFeedConnector(SocialConnector):
    """A public blog, forum or trade-press feed.

    The same path the news crawler uses, so a site that disallows us in
    robots.txt is skipped without the connector having to know about it.
    """

    platform_key = "web"

    def supports(self, watch: SocialWatch) -> bool:
        return watch.kind.value == "feed"

    def collect(self, watch: SocialWatch) -> CollectionOutcome:
        url = watch.value.strip()
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.netloc:
            raise Refused("feed URLs must be https and have a host.")

        try:
            result = self.client.get(url, accept="application/rss+xml, application/xml, text/xml")
        except RobotsDisallowed as exc:
            raise Refused(f"robots.txt disallows this feed: {exc}") from exc
        except FetchError as exc:
            return CollectionOutcome(status="failed", note=f"fetch failed: {exc}"[:400])

        if result.status_code in (401, 403):
            raise Refused(f"the site refused the request (HTTP {result.status_code}).")
        if not result.ok:
            return CollectionOutcome(
                status="failed", http_status=result.status_code, note=f"HTTP {result.status_code}"
            )

        parsed = parse_feed(result.content)
        items = [
            CollectedItem(
                url=entry.link,
                title=entry.title,
                excerpt=entry.summary,
                author_name=entry.author,
                source_name=parsed.feed_title or parts.netloc,
                external_id=entry.guid,
                posted_at=entry.published_at,
            )
            for entry in parsed.items
        ]
        return self.finish(items)


class SearchConnector(SocialConnector):
    """Discovery through a licensed search index. Off without a key.

    The brief asked for Google and Bing discovery. Querying either
    automatically breaches their terms, and the official alternatives closed
    -- Microsoft retired the Bing Search APIs in August 2025 and Google ended
    whole-web Custom Search JSON queries in January 2026. So this calls a
    third-party index whose terms permit programmatic use, with a key the
    operator supplies, and there is no SERP-scraping fallback: if the key is
    absent the platform reports itself unavailable and the UI says why.

    What comes back for a walled garden is whatever that platform allowed the
    index to see -- typically a title and a snippet, not the post. That is a
    real limitation and it is stated rather than papered over.
    """

    platform_key = "search"
    ENDPOINT = "https://api.search.brave.com/res/v1/web/search"

    def supports(self, watch: SocialWatch) -> bool:
        return watch.kind.value == "query"

    def collect(self, watch: SocialWatch) -> CollectionOutcome:
        settings = get_settings()
        api_key = settings.social_search_api_key
        if not api_key:
            raise Refused(
                "no search provider key is configured, so search discovery is off. "
                "Set SOCIAL_SEARCH_API_KEY to enable it."
            )

        query = " ".join(watch.value.split())[:300]
        count = min(self.platform.max_items_per_poll, 20)
        url = f"{self.ENDPOINT}?q={quote(query)}&count={count}"
        try:
            # The provider's own API, called with its key. robots.txt does
            # not govern an authenticated API we hold a key for, which is the
            # same reasoning the inference client documents.
            result = self.client.get(
                url,
                accept="application/json",
                skip_robots=True,
                extra_headers={"X-Subscription-Token": api_key},
            )
        except FetchError as exc:
            return CollectionOutcome(status="failed", note=f"search failed: {exc}"[:400])

        if result.status_code in (401, 403):
            raise Refused(
                f"the search provider rejected the key (HTTP {result.status_code}). "
                "Check SOCIAL_SEARCH_API_KEY and the plan's quota."
            )
        if result.status_code == 429:
            return CollectionOutcome(
                status="failed", http_status=429, note="search provider rate limit reached"
            )
        if not result.ok:
            return CollectionOutcome(
                status="failed", http_status=result.status_code, note=f"HTTP {result.status_code}"
            )

        try:
            payload = json.loads(result.content)
        except json.JSONDecodeError:
            return CollectionOutcome(status="failed", note="response was not JSON")

        results = ((payload.get("web") or {}).get("results")) or []
        items: list[CollectedItem] = []
        for entry in results:
            if not isinstance(entry, dict) or not entry.get("url"):
                continue
            items.append(
                CollectedItem(
                    url=str(entry["url"]),
                    title=entry.get("title"),
                    # The index's snippet, which is what it is licensed to
                    # show. We do not then fetch the page to get more.
                    excerpt=entry.get("description"),
                    source_name=urlsplit(str(entry["url"])).netloc,
                    # Brave reports `page_age` when it knows one. Absent for
                    # most results, and left absent rather than guessed.
                    posted_at=parse_timestamp(entry.get("page_age")),
                )
            )
        return self.finish(items)


#: Every connector the backend knows how to run. A platform whose key is not
#: here cannot be collected even if the registry marked it supported, which
#: is the second half of the gate in `app.catalog.social.assert_collectable`.
CONNECTORS: dict[str, type[SocialConnector]] = {
    MastodonConnector.platform_key: MastodonConnector,
    WebFeedConnector.platform_key: WebFeedConnector,
    SearchConnector.platform_key: SearchConnector,
    # The credentialed official APIs. Registered here so the collector can
    # find them, and kept off by the registry until their key is present --
    # being in this table grants nothing.
    **OFFICIAL_CONNECTORS,
}


def recent_cutoff(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


__all__ = [
    "CONNECTORS",
    "MastodonConnector",
    "SearchConnector",
    "WebFeedConnector",
    "YouTubeConnector",
]
