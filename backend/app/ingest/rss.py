"""RSS / Atom parsing into a shape the pipeline can store.

feedparser handles the dialect differences (RSS 2.0, Atom, CDATA, Dublin Core
dates). What it does not do is decide which of several overlapping fields is
the summary, strip the markup publishers put inside it, or reject an item that
has no usable link — so that happens here.
"""

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import feedparser

from app.text.normalize import excerpt_from, normalise_text

logger = logging.getLogger(__name__)

_TAG_RE = re.compile(r"<[^>]+>")

# Clock skew between us and a publisher is normal; a day ahead is not.
_FUTURE_TOLERANCE = timedelta(hours=26)
_ENTITY_WS_RE = re.compile(r"(&nbsp;| )+")  # noqa: RUF001 - nbsp is the character being matched

# Publishers routinely append this to the RSS summary.
_BOILERPLATE_RE = re.compile(
    r"(the post .{0,120} appeared first on .{0,80}\.?$"
    r"|continue reading\.{0,3}$"
    r"|read more\.{0,3}$"
    r"|click here to read.{0,80}$)",
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True, slots=True)
class FeedItem:
    title: str
    link: str
    summary: str | None
    author: str | None
    published_at: datetime | None
    guid: str | None


@dataclass(frozen=True, slots=True)
class ParsedFeed:
    items: tuple[FeedItem, ...]
    feed_title: str | None
    bozo_reason: str | None

    def __len__(self) -> int:
        return len(self.items)


def parse_feed(payload: bytes | str) -> ParsedFeed:
    """Parse feed bytes. Never raises for malformed input.

    A feed that is partly broken usually still yields good items, so a parse
    problem is reported alongside whatever was recovered rather than thrown.
    """
    parsed = feedparser.parse(payload)

    bozo_reason: str | None = None
    if parsed.get("bozo"):
        exception = parsed.get("bozo_exception")
        bozo_reason = f"{type(exception).__name__}: {exception}" if exception else "malformed feed"

    items: list[FeedItem] = []
    for entry in parsed.get("entries", []):
        item = _build_item(entry)
        if item is not None:
            items.append(item)

    feed_title = _clean(parsed.get("feed", {}).get("title")) or None
    return ParsedFeed(items=tuple(items), feed_title=feed_title, bozo_reason=bozo_reason)


def _build_item(entry: Any) -> FeedItem | None:
    link = _first_link(entry)
    title = _clean(entry.get("title"))
    if not link or not title:
        # Without a link there is nothing to attribute or link back to, and
        # without a title there is nothing to show. Skip rather than store a
        # row the UI cannot render.
        logger.debug("skipping feed entry with no usable link/title")
        return None

    return FeedItem(
        title=title,
        link=link,
        summary=_summary_of(entry, title),
        author=_clean(entry.get("author")) or None,
        published_at=_published_at(entry),
        guid=_clean(entry.get("id")) or None,
    )


def _first_link(entry: Any) -> str | None:
    candidate = _clean(entry.get("link"))
    if candidate.startswith(("http://", "https://")):
        return candidate
    for link in entry.get("links", []) or []:
        href = _clean(link.get("href"))
        if link.get("rel") in (None, "alternate") and href.startswith(("http://", "https://")):
            return href
    return None


def _summary_of(entry: Any, title: str) -> str | None:
    """Pick the richest usable summary and reduce it to plain text.

    Real feeds supply three kinds of unusable summary, all seen in the sources
    this project polls, and all of which would otherwise be stored and shown
    to a user as if they said something:

    * a bare URL (Dawn sometimes syndicates the canonical link as the summary)
    * a verbatim copy of the headline (The News does this on every item)
    * a few words of truncated stub

    Each is dropped in favour of None, and the UI renders the title alone.
    """
    candidates: list[str] = []
    for block in entry.get("content", []) or []:
        candidates.append(_clean_markup(block.get("value")))
    candidates.append(_clean_markup(entry.get("summary")))
    candidates.append(_clean_markup(entry.get("description")))

    usable = [_strip_title_prefix(text, title) for text in candidates if text]
    usable = [text for text in usable if text and not _is_bare_url(text)]
    best = max(usable, key=len, default="")
    best = _BOILERPLATE_RE.sub("", best).strip()

    if _is_bare_url(best) or _repeats_title(best, title):
        return None
    # A handful of characters is a stub, not a summary.
    return excerpt_from(best) if len(best) >= 40 else None


def _strip_title_prefix(text: str, title: str) -> str:
    """Remove a leading copy of the headline from a summary.

    The News International emits `<description>` as the headline immediately
    followed by the standfirst, frequently with no separator at all, so the
    raw field reads "...sweeping in UK and JapanThe European Union will...".
    Comparison ignores whitespace and case so the run-together form is still
    recognised; anything that is not a clean prefix is returned untouched.
    """
    stripped_title = title.strip()
    if not stripped_title:
        return text

    lower_title = stripped_title.lower()
    lower_text = text.lower()
    title_index = 0
    text_index = 0

    while title_index < len(lower_title) and text_index < len(lower_text):
        if lower_title[title_index].isspace():
            title_index += 1
            continue
        if lower_text[text_index].isspace():
            text_index += 1
            continue
        if lower_title[title_index] != lower_text[text_index]:
            return text
        title_index += 1
        text_index += 1

    if title_index < len(lower_title):
        # The summary ran out before the headline did, so it was never a
        # prefix — it is a truncated echo, which _repeats_title then drops.
        return text

    return text[text_index:].lstrip(" \t—–-:.…|")  # noqa: RUF001 - dashes/ellipsis are separators being stripped


def _is_bare_url(text: str) -> bool:
    """True when the summary is just a link, with no prose around it."""
    stripped = text.strip()
    if not stripped.startswith(("http://", "https://")):
        return False
    # A link followed by real sentences is a usable summary; a link alone, or
    # a link plus a word or two, is not.
    return len(stripped.split()) <= 3


def _repeats_title(text: str, title: str) -> bool:
    folded_title = normalise_text(title)
    if not folded_title:
        return False
    folded = normalise_text(text)
    # Equal, or the summary is the headline with a trailing ellipsis.
    return folded == folded_title or folded.rstrip(". …") == folded_title.rstrip(". …")


def _published_at(entry: Any) -> datetime | None:
    """Return a timezone-aware UTC timestamp, or None.

    A publication date in the future is a feed bug (wrong timezone handling is
    the usual cause). It is dropped rather than stored, because the whole feed
    sorts by this column.
    """
    for field in ("published_parsed", "updated_parsed", "created_parsed"):
        struct = entry.get(field)
        if not struct:
            continue
        try:
            moment = datetime(
                struct[0], struct[1], struct[2], struct[3], struct[4], struct[5], tzinfo=UTC
            )
        except (TypeError, ValueError):
            continue
        if moment > datetime.now(UTC).replace(microsecond=0) + _FUTURE_TOLERANCE:
            logger.debug("ignoring future publication date %s", moment)
            return None
        return moment
    return None


def _clean(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split()).strip()


def _clean_markup(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    text = _ENTITY_WS_RE.sub(" ", value)
    text = _TAG_RE.sub(" ", text)
    return " ".join(html.unescape(text).split()).strip()
