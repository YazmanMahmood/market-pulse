"""Connectors for the platforms reachable only through their own API.

None of these run without credentials, and none of them scrape. What each
platform offers is an API whose terms the operator accepts when they obtain a
key -- a stronger and clearer permission than robots.txt ever gives, because
the platform decided who may read what and issued the key saying so.

They are written against the documented endpoints and cannot be exercised
here, because none of these credentials exist on this machine. That is stated
plainly rather than papered over: `docs/SOCIAL_SOURCES.md` marks each one
*implemented, untested against live credentials*, and the first thing an
operator should do after adding a key is run one collection and read the run
log.

What they all share, enforced by `SocialConnector` and the collector:

* The registry decides whether they may run; they do not.
* A 401 or 403 raises `Refused`, which disables the watch rather than
  retrying it. A credential that has been revoked is a refusal, not a glitch.
* Excerpts are bounded and engagement counts are never read, even where the
  API returns them in the same payload.
"""

from __future__ import annotations

import json
import logging
from typing import Any
from urllib.parse import quote, urlencode

from app.core.config import get_settings
from app.db.models.social import SocialWatch
from app.ingest.http import FetchError, FetchResult
from app.social.base import (
    CollectedItem,
    CollectionOutcome,
    Refused,
    SocialConnector,
    parse_timestamp,
)

logger = logging.getLogger(__name__)

# Meta pins its Graph API to a version in the path. Bumping this is a
# deliberate act: an unpinned version changes behaviour under you.
GRAPH_VERSION = "v21.0"
LINKEDIN_VERSION = "202411"


def _json(result: FetchResult) -> dict[str, Any]:
    try:
        payload = json.loads(result.content)
    except json.JSONDecodeError as exc:
        raise FetchError("response was not JSON") from exc
    if not isinstance(payload, dict):
        raise FetchError(f"response was {type(payload).__name__}, expected an object")
    return payload


class _CredentialedConnector(SocialConnector):
    """Shared handling for "the platform answered, and it was not yes"."""

    def _guard(self, result: FetchResult, label: str) -> CollectionOutcome | None:
        """Map a response to a refusal, a retryable failure, or None for ok."""
        if result.status_code in (401, 403):
            raise Refused(
                f"{label} rejected the credential (HTTP {result.status_code}). The key may "
                f"be missing a scope, expired, or revoked; this source is disabled until "
                f"it is replaced."
            )
        if result.status_code == 429:
            return CollectionOutcome(
                status="failed", http_status=429, note=f"{label} rate limit reached"
            )
        if not result.ok:
            body = result.text()[:160].replace("\n", " ")
            return CollectionOutcome(
                status="failed",
                http_status=result.status_code,
                note=f"{label} returned HTTP {result.status_code}: {body}",
            )
        return None


class YouTubeDataConnector(_CredentialedConnector):
    """Public videos and their top-level comments, via the Data API v3.

    Two calls per watch, deliberately: `search.list` to find videos, then one
    `commentThreads.list` for the first video. Search costs 100 quota units
    against a default 10,000 a day, so a watch polled twice daily is ~200
    units; the quota, not the money, is what runs out.

    Comments are collected because the brief asks for them and because they
    are where customer complaints actually appear. They are stored as bounded
    excerpts attributed to their author, like any other post.
    """

    platform_key = "youtube"
    SEARCH = "https://www.googleapis.com/youtube/v3/search"
    COMMENTS = "https://www.googleapis.com/youtube/v3/commentThreads"

    def supports(self, watch: SocialWatch) -> bool:
        return watch.kind.value in {"channel", "query"}

    def collect(self, watch: SocialWatch) -> CollectionOutcome:
        key = get_settings().social_youtube_api_key
        if not key:
            raise Refused("no YouTube Data API key is configured.")

        params: dict[str, str] = {
            "key": key,
            "part": "snippet",
            "type": "video",
            "order": "date",
            "maxResults": str(min(self.platform.max_items_per_poll, 25)),
        }
        if watch.kind.value == "channel":
            params["channelId"] = watch.value.strip()
        else:
            params["q"] = " ".join(watch.value.split())[:200]

        try:
            result = self.client.get(
                f"{self.SEARCH}?{urlencode(params)}",
                accept="application/json",
                skip_robots=True,
            )
        except FetchError as exc:
            return CollectionOutcome(status="failed", note=f"fetch failed: {exc}"[:400])

        refused = self._guard(result, "YouTube")
        if refused is not None:
            return refused

        payload = _json(result)
        items: list[CollectedItem] = []
        video_ids: list[str] = []

        for entry in payload.get("items") or []:
            snippet = (entry or {}).get("snippet") or {}
            video_id = ((entry or {}).get("id") or {}).get("videoId")
            if not video_id:
                continue
            video_ids.append(video_id)
            items.append(
                CollectedItem(
                    url=f"https://www.youtube.com/watch?v={video_id}",
                    title=snippet.get("title"),
                    excerpt=snippet.get("description"),
                    author_name=snippet.get("channelTitle"),
                    source_name="YouTube",
                    external_id=video_id,
                    posted_at=parse_timestamp(snippet.get("publishedAt")),
                )
            )

        if video_ids:
            items.extend(self._comments(key, video_ids[0]))
        return self.finish(items)

    def _comments(self, key: str, video_id: str) -> list[CollectedItem]:
        """Top-level comments on one video. Never fatal to the run.

        Comments are disabled on plenty of videos, and that returns 403 --
        which here means "this video has no comments", not "the credential
        is bad". So this path swallows its errors rather than raising
        `Refused` and disabling the whole watch.
        """
        params = {
            "key": key,
            "part": "snippet",
            "videoId": video_id,
            "order": "time",
            "maxResults": "10",
            "textFormat": "plainText",
        }
        try:
            result = self.client.get(
                f"{self.COMMENTS}?{urlencode(params)}",
                accept="application/json",
                skip_robots=True,
            )
            if not result.ok:
                return []
            payload = _json(result)
        except FetchError:
            return []

        out: list[CollectedItem] = []
        for thread in payload.get("items") or []:
            top = (((thread or {}).get("snippet") or {}).get("topLevelComment") or {}).get(
                "snippet"
            ) or {}
            text = top.get("textDisplay") or top.get("textOriginal")
            if not text:
                continue
            out.append(
                CollectedItem(
                    url=f"https://www.youtube.com/watch?v={video_id}"
                    f"&lc={quote(str(thread.get('id') or ''))}",
                    title=None,
                    excerpt=text,
                    author_name=top.get("authorDisplayName"),
                    source_name="YouTube comment",
                    external_id=str(thread.get("id") or "") or None,
                    posted_at=parse_timestamp(top.get("publishedAt")),
                )
            )
        return out


class RedditConnector(_CredentialedConnector):
    """Public subreddit search over the Data API, with an OAuth2 token.

    The only sanctioned programmatic route left, and one with an expiry
    date: Reddit has said remaining public Data API access closes in March
    2027. The connector will start refusing then, the watch will disable
    itself with Reddit's own message, and the platform returns to manual
    links -- which is the correct behaviour, not a bug to work around.
    """

    platform_key = "reddit"
    # The URL of the token endpoint, not a token.
    TOKEN_URL = "https://www.reddit.com/api/v1/access_token"  # noqa: S105
    SEARCH = "https://oauth.reddit.com/search"

    def supports(self, watch: SocialWatch) -> bool:
        return watch.kind.value in {"query", "channel"}

    def _token(self) -> str:
        settings = get_settings()
        client_id = settings.social_reddit_client_id
        secret = settings.social_reddit_client_secret
        if not client_id or not secret:
            raise Refused(
                "Reddit needs both SOCIAL_REDDIT_CLIENT_ID and "
                "SOCIAL_REDDIT_CLIENT_SECRET; one of them is missing."
            )
        import base64

        basic = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
        try:
            result = self.client.post_form(
                self.TOKEN_URL,
                data={"grant_type": "client_credentials"},
                extra_headers={"Authorization": f"Basic {basic}"},
            )
        except FetchError as exc:
            raise Refused(f"could not reach Reddit for a token: {exc}") from exc

        if result.status_code in (401, 403):
            raise Refused("Reddit rejected the client credentials.")
        if not result.ok:
            raise Refused(f"Reddit token request returned HTTP {result.status_code}.")

        token = _json(result).get("access_token")
        if not token:
            raise Refused("Reddit returned no access token.")
        return str(token)

    def collect(self, watch: SocialWatch) -> CollectionOutcome:
        token = self._token()
        limit = min(self.platform.max_items_per_poll, 25)

        if watch.kind.value == "channel":
            subreddit = watch.value.strip().lstrip("r/").strip("/")
            url = f"https://oauth.reddit.com/r/{quote(subreddit)}/new?{urlencode({'limit': limit})}"
        else:
            params = {"q": " ".join(watch.value.split())[:200], "limit": limit, "sort": "new"}
            url = f"{self.SEARCH}?{urlencode(params)}"

        try:
            result = self.client.get(
                url,
                accept="application/json",
                skip_robots=True,
                extra_headers={"Authorization": f"Bearer {token}"},
            )
        except FetchError as exc:
            return CollectionOutcome(status="failed", note=f"fetch failed: {exc}"[:400])

        refused = self._guard(result, "Reddit")
        if refused is not None:
            return refused

        payload = _json(result)
        children = ((payload.get("data") or {}).get("children")) or []
        items: list[CollectedItem] = []
        for child in children:
            data = (child or {}).get("data") or {}
            permalink = data.get("permalink")
            if not permalink:
                continue
            items.append(
                CollectedItem(
                    url=f"https://www.reddit.com{permalink}",
                    title=data.get("title"),
                    excerpt=data.get("selftext") or data.get("title"),
                    author_handle=data.get("author"),
                    source_name=f"r/{data.get('subreddit')}" if data.get("subreddit") else "Reddit",
                    external_id=str(data.get("id") or "") or None,
                    # `created_utc` is a POSIX float; parse_timestamp wants
                    # ISO, so it is converted here rather than guessed at.
                    posted_at=_from_epoch(data.get("created_utc")),
                )
            )
        return self.finish(items)


class TwitterConnector(_CredentialedConnector):
    """Recent search over the X API v2, with an app bearer token.

    Seven-day window, pay-per-use since February 2026. Every poll has a
    direct cost, which is why this platform's default interval is twelve
    hours rather than six.
    """

    platform_key = "twitter_x"
    SEARCH = "https://api.x.com/2/tweets/search/recent"

    def supports(self, watch: SocialWatch) -> bool:
        return watch.kind.value == "query"

    def collect(self, watch: SocialWatch) -> CollectionOutcome:
        token = get_settings().social_x_bearer_token
        if not token:
            raise Refused("no X bearer token is configured.")

        params = {
            "query": " ".join(watch.value.split())[:400],
            "max_results": str(max(10, min(self.platform.max_items_per_poll, 100))),
            "tweet.fields": "created_at,lang,author_id",
            "expansions": "author_id",
            "user.fields": "username,name",
        }
        try:
            result = self.client.get(
                f"{self.SEARCH}?{urlencode(params)}",
                accept="application/json",
                skip_robots=True,
                extra_headers={"Authorization": f"Bearer {token}"},
            )
        except FetchError as exc:
            return CollectionOutcome(status="failed", note=f"fetch failed: {exc}"[:400])

        refused = self._guard(result, "X")
        if refused is not None:
            return refused

        payload = _json(result)
        users = {
            user.get("id"): user
            for user in ((payload.get("includes") or {}).get("users") or [])
            if isinstance(user, dict)
        }
        items: list[CollectedItem] = []
        for post in payload.get("data") or []:
            if not isinstance(post, dict) or not post.get("id"):
                continue
            author = users.get(post.get("author_id")) or {}
            handle = author.get("username")
            items.append(
                CollectedItem(
                    url=f"https://x.com/{handle or 'i'}/status/{post['id']}",
                    title=None,
                    excerpt=post.get("text"),
                    author_name=author.get("name"),
                    author_handle=handle,
                    source_name="X",
                    external_id=str(post["id"]),
                    language=post.get("lang"),
                    posted_at=parse_timestamp(post.get("created_at")),
                )
            )
        return self.finish(items)


class MetaGraphConnector(_CredentialedConnector):
    """Facebook Page posts and Instagram Business media, via the Graph API.

    Worth being blunt about what this can and cannot do: a Page access token
    is granted by that Page's administrator. So this monitors **your own**
    pages well and a competitor's not at all, unless they grant you a token.
    The registry says so, the UI repeats it, and nobody should discover it
    after wiring up an integration.
    """

    platform_key = "facebook"

    def supports(self, watch: SocialWatch) -> bool:
        return watch.kind.value == "channel"

    def collect(self, watch: SocialWatch) -> CollectionOutcome:
        token = get_settings().social_meta_access_token
        if not token:
            raise Refused("no Meta access token is configured.")

        node = watch.value.strip()
        instagram = self.platform.key == "instagram"
        edge = "media" if instagram else "posts"
        fields = (
            "id,caption,permalink,timestamp,media_type,username"
            if instagram
            else "id,message,permalink_url,created_time"
        )
        params = {
            "fields": fields,
            "limit": str(min(self.platform.max_items_per_poll, 25)),
            "access_token": token,
        }
        url = (
            f"https://{self.platform.host}/{GRAPH_VERSION}/{quote(node)}/{edge}?{urlencode(params)}"
        )

        try:
            result = self.client.get(url, accept="application/json", skip_robots=True)
        except FetchError as exc:
            return CollectionOutcome(status="failed", note=f"fetch failed: {exc}"[:400])

        refused = self._guard(result, self.platform.label)
        if refused is not None:
            return refused

        payload = _json(result)
        items: list[CollectedItem] = []
        for post in payload.get("data") or []:
            if not isinstance(post, dict):
                continue
            link = post.get("permalink") or post.get("permalink_url")
            if not link:
                continue
            items.append(
                CollectedItem(
                    url=str(link),
                    title=None,
                    excerpt=post.get("caption") or post.get("message"),
                    author_handle=post.get("username"),
                    author_name=watch.label,
                    source_name=self.platform.label,
                    external_id=str(post.get("id") or "") or None,
                    posted_at=parse_timestamp(post.get("timestamp") or post.get("created_time")),
                )
            )
        return self.finish(items)


class InstagramConnector(MetaGraphConnector):
    """Instagram Business media. Same token and same caveat as Facebook."""

    platform_key = "instagram"


class LinkedInConnector(_CredentialedConnector):
    """Posts for an organisation the token administers.

    Marketing Developer Platform approval is discretionary and slow, and the
    scope covers organisations you administer. Like Meta, this is a route to
    your own page rather than to a competitor's.
    """

    platform_key = "linkedin"
    POSTS = "https://api.linkedin.com/rest/posts"

    def supports(self, watch: SocialWatch) -> bool:
        return watch.kind.value == "channel"

    def collect(self, watch: SocialWatch) -> CollectionOutcome:
        settings = get_settings()
        token = settings.social_linkedin_access_token
        if not token:
            raise Refused("no LinkedIn access token is configured.")

        organisation = watch.value.strip() or (settings.social_linkedin_organisation_id or "")
        if not organisation:
            raise Refused(
                "LinkedIn needs an organisation URN, for example "
                "urn:li:organization:12345, as the watch value."
            )
        params = {
            "author": organisation,
            "q": "author",
            "count": str(min(self.platform.max_items_per_poll, 20)),
            "sortBy": "LAST_MODIFIED",
        }
        try:
            result = self.client.get(
                f"{self.POSTS}?{urlencode(params)}",
                accept="application/json",
                skip_robots=True,
                extra_headers={
                    "Authorization": f"Bearer {token}",
                    "LinkedIn-Version": LINKEDIN_VERSION,
                    "X-Restli-Protocol-Version": "2.0.0",
                },
            )
        except FetchError as exc:
            return CollectionOutcome(status="failed", note=f"fetch failed: {exc}"[:400])

        refused = self._guard(result, "LinkedIn")
        if refused is not None:
            return refused

        payload = _json(result)
        items: list[CollectedItem] = []
        for post in payload.get("elements") or []:
            if not isinstance(post, dict):
                continue
            urn = str(post.get("id") or "")
            if not urn:
                continue
            items.append(
                CollectedItem(
                    url=f"https://www.linkedin.com/feed/update/{quote(urn)}",
                    title=None,
                    excerpt=post.get("commentary"),
                    author_name=watch.label,
                    source_name="LinkedIn",
                    external_id=urn,
                    posted_at=parse_timestamp(post.get("publishedAt") or post.get("createdAt")),
                )
            )
        return self.finish(items)


class TikTokConnector(_CredentialedConnector):
    """Public videos via the Research API.

    The eligibility is the limitation: approval is for independent and
    academic researchers at non-profit institutions, who must apply and
    clear an ethics committee. A commercial business almost certainly does
    not qualify, which the registry and the UI both say before anyone
    invests time in the application.
    """

    platform_key = "tiktok"
    TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"  # noqa: S105
    QUERY = "https://open.tiktokapis.com/v2/research/video/query/"

    def supports(self, watch: SocialWatch) -> bool:
        return watch.kind.value in {"query", "hashtag"}

    def _token(self) -> str:
        settings = get_settings()
        key = settings.social_tiktok_client_key
        secret = settings.social_tiktok_client_secret
        if not key or not secret:
            raise Refused(
                "TikTok needs both SOCIAL_TIKTOK_CLIENT_KEY and "
                "SOCIAL_TIKTOK_CLIENT_SECRET; one of them is missing."
            )
        try:
            result = self.client.post_form(
                self.TOKEN_URL,
                data={
                    "client_key": key,
                    "client_secret": secret,
                    "grant_type": "client_credentials",
                },
            )
        except FetchError as exc:
            raise Refused(f"could not reach TikTok for a token: {exc}") from exc
        if result.status_code in (401, 403):
            raise Refused("TikTok rejected the client credentials.")
        if not result.ok:
            raise Refused(f"TikTok token request returned HTTP {result.status_code}.")
        token = _json(result).get("access_token")
        if not token:
            raise Refused("TikTok returned no access token.")
        return str(token)

    def collect(self, watch: SocialWatch) -> CollectionOutcome:
        token = self._token()
        term = " ".join(watch.value.split())[:100]
        field = "hashtag_name" if watch.kind.value == "hashtag" else "keyword"
        body = {
            "query": {
                "and": [
                    {"operation": "IN", "field_name": field, "field_values": [term.lstrip("#")]}
                ]
            },
            "max_count": min(self.platform.max_items_per_poll, 20),
        }

        try:
            result = self.client.post_json(
                f"{self.QUERY}?fields=id,video_description,create_time,username,region_code",
                payload=body,
                extra_headers={"Authorization": f"Bearer {token}"},
            )
        except FetchError as exc:
            return CollectionOutcome(status="failed", note=f"fetch failed: {exc}"[:400])

        refused = self._guard(result, "TikTok")
        if refused is not None:
            return refused

        payload = _json(result)
        videos = ((payload.get("data") or {}).get("videos")) or []
        items: list[CollectedItem] = []
        for video in videos:
            if not isinstance(video, dict) or not video.get("id"):
                continue
            handle = video.get("username")
            items.append(
                CollectedItem(
                    url=f"https://www.tiktok.com/@{handle or 'i'}/video/{video['id']}",
                    title=None,
                    excerpt=video.get("video_description"),
                    author_handle=handle,
                    source_name="TikTok",
                    external_id=str(video["id"]),
                    posted_at=_from_epoch(video.get("create_time")),
                )
            )
        return self.finish(items)


def _from_epoch(value: Any) -> Any:
    """POSIX seconds to an aware datetime. None rather than a guess."""
    from datetime import UTC, datetime

    try:
        return datetime.fromtimestamp(float(value), tz=UTC)
    except (TypeError, ValueError, OSError):
        return None


OFFICIAL_CONNECTORS: dict[str, type[SocialConnector]] = {
    YouTubeDataConnector.platform_key: YouTubeDataConnector,
    RedditConnector.platform_key: RedditConnector,
    TwitterConnector.platform_key: TwitterConnector,
    MetaGraphConnector.platform_key: MetaGraphConnector,
    InstagramConnector.platform_key: InstagramConnector,
    LinkedInConnector.platform_key: LinkedInConnector,
    TikTokConnector.platform_key: TikTokConnector,
}


__all__ = [
    "GRAPH_VERSION",
    "OFFICIAL_CONNECTORS",
    "InstagramConnector",
    "LinkedInConnector",
    "MetaGraphConnector",
    "RedditConnector",
    "TikTokConnector",
    "TwitterConnector",
    "YouTubeDataConnector",
]
