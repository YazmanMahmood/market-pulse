"""What every social connector must satisfy, and what none of them may do.

A connector's job is narrow on purpose: turn one watch into a list of
`CollectedItem`s and nothing else. It does not decide whether it is allowed
to run (the registry does, in `app.catalog.social.assert_collectable`), it
does not write to the database (`app.social.collect` does), and it does not
make its own HTTP requests (`app.ingest.http.PoliteClient` does, which is
what applies robots.txt, the per-host delay and the size cap).

That split is the compliance story. A new connector added later cannot
quietly grant itself permission, skip robots.txt, or store a whole post,
because none of those are things a connector does.

`CollectedItem.normalise` is where the storage limits bite: the excerpt is
truncated on a word boundary to the registry's `excerpt_chars`, and there is
nowhere to put an engagement metric even if a platform offered one.
"""

from __future__ import annotations

import abc
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.catalog.social import ResolvedPlatform
from app.db.models.social import SocialWatch
from app.ingest.http import PoliteClient

logger = logging.getLogger(__name__)

MAX_TITLE_CHARS = 500
MAX_AUTHOR_CHARS = 200


def _clean(value: str | None, limit: int) -> str | None:
    if not value:
        return None
    text = " ".join(str(value).split())
    return text[:limit] or None


def truncate_on_word(value: str | None, limit: int) -> str | None:
    """Cut to `limit`, backing up to the last word boundary.

    A hard cut mid-word reads as corruption and invites someone to "fix" it
    by raising the limit. Backing up to a space keeps the excerpt obviously
    an excerpt, which is what it has to stay.
    """
    if not value:
        return None
    text = " ".join(str(value).split())
    if len(text) <= limit:
        return text or None
    cut = text[:limit]
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,;:.-") + "…"


@dataclass(slots=True)
class CollectedItem:
    """One public item, in the only shape the store accepts.

    There is no `likes`, `shares`, `views` or `followers` field, and that is
    deliberate rather than an oversight: none of the compliant interfaces
    return them, so a field for them could only ever be filled by guessing.
    """

    url: str
    title: str | None = None
    excerpt: str | None = None
    author_name: str | None = None
    author_handle: str | None = None
    source_name: str | None = None
    external_id: str | None = None
    language: str | None = None
    # What the platform published. Left as None when it said nothing --
    # never defaulted to the collection time, which would date a six-month-old
    # post as today's news.
    posted_at: datetime | None = None

    def normalise(self, platform: ResolvedPlatform) -> CollectedItem:
        return CollectedItem(
            url=self.url.strip(),
            title=_clean(self.title, MAX_TITLE_CHARS),
            excerpt=truncate_on_word(self.excerpt, platform.excerpt_chars),
            author_name=_clean(self.author_name, MAX_AUTHOR_CHARS),
            author_handle=_clean(self.author_handle, MAX_AUTHOR_CHARS),
            source_name=_clean(self.source_name, MAX_AUTHOR_CHARS),
            external_id=_clean(self.external_id, 190),
            language=_clean(self.language, 8),
            posted_at=self.posted_at,
        )


@dataclass(slots=True)
class CollectionOutcome:
    """What one connector pass did, including the ways it did nothing."""

    items: list[CollectedItem] = field(default_factory=list)
    # "ok", "empty", "refused", "failed". `refused` is the important one: the
    # platform told us not to, and the caller disables the watch rather than
    # retrying it on a timer.
    status: str = "ok"
    note: str | None = None
    http_status: int | None = None

    @property
    def refused(self) -> bool:
        return self.status == "refused"


class ConnectorError(RuntimeError):
    """A connector could not collect. Carries prose for the run log."""


class Refused(ConnectorError):
    """The platform declined: robots.txt, 401/403, or a terms change.

    Distinct from a failure because the response is different. A failure is
    retried next pass; a refusal disables the watch and says why, because
    retrying something a platform has refused is the behaviour this product
    promises not to have.
    """


class SocialConnector(abc.ABC):
    """One platform's collection logic.

    Instantiated per pass with the shared `PoliteClient`, which is the only
    way it can reach the network.
    """

    #: Must match a `key` in config/social.yaml.
    platform_key: str

    def __init__(self, client: PoliteClient, platform: ResolvedPlatform) -> None:
        self.client = client
        self.platform = platform

    @abc.abstractmethod
    def supports(self, watch: SocialWatch) -> bool:
        """Whether this connector can act on this watch's `kind`."""

    @abc.abstractmethod
    def collect(self, watch: SocialWatch) -> CollectionOutcome:
        """Fetch public items for one watch. Raises `Refused` if declined."""

    def finish(self, items: Iterable[CollectedItem]) -> CollectionOutcome:
        """Normalise, drop anything without a URL, and cap the batch."""
        cleaned: list[CollectedItem] = []
        seen: set[str] = set()
        for item in items:
            if not item.url or not item.url.strip():
                continue
            normalised = item.normalise(self.platform)
            if normalised.url in seen:
                continue
            seen.add(normalised.url)
            cleaned.append(normalised)
            if len(cleaned) >= self.platform.max_items_per_poll:
                break
        return CollectionOutcome(
            items=cleaned, status="ok" if cleaned else "empty", note=None if cleaned else "no items"
        )


def parse_timestamp(value: Any) -> datetime | None:
    """Best-effort ISO-8601 parse, returning None rather than guessing.

    A platform that gives an unparseable date gets no date. The alternative
    -- substituting now() -- would make every old post look fresh, which is
    precisely the kind of quiet fabrication this layer exists to avoid.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


__all__ = [
    "CollectedItem",
    "CollectionOutcome",
    "ConnectorError",
    "Refused",
    "SocialConnector",
    "parse_timestamp",
    "truncate_on_word",
]
