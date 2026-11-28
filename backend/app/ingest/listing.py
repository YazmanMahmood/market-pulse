"""HTML notice boards -> the same `FeedItem`s an RSS feed produces.

Pakistani government sites publish the things this product cares about most --
SRO notifications, price orders, procurement notices, statistical releases --
as a dated list of links on a page. None of them publish a feed. So a
`kind: listing` source points at that page and carries the XPath needed to
read it, and everything downstream (dedupe, tagging, consolidation, the
analyst) is shared with the RSS path because this returns the same shape.

It is config, not code, for the same reason sources.yaml is: a ministry
redesigning its page should be a YAML edit, not a deploy. Nothing here knows
the name of any particular ministry.

What is deliberately *not* done:

* **No full text, and no following links.** Only the anchor text, the href
  and a date next to it are read -- the same restraint the RSS path shows.
  Government notifications are usually PDFs, and fetching every one would
  multiply request volume against sites that are frequently slow already.
* **No invented dates.** A listing with no parseable date yields an item with
  `published_at=None` rather than today's date. Stamping "now" on an
  undated notice would make a 2019 circular look like this morning's news.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin

from lxml import html as lxml_html

from app.ingest.rss import FeedItem, ParsedFeed

logger = logging.getLogger(__name__)

# A notice board with more rows than this is a search result page, not a
# "latest notifications" list; reading all of it would bury the recent items.
MAX_ITEMS = 60
MIN_TITLE_CHARS = 12

# Government pages write dates every way imaginable. Each pattern is tried in
# order against the row's text; the first that parses wins.
_DATE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # 17.06.2026 / 17-06-2026 / 17/06/2026
    (re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](20\d{2})\b"), "dmy"),
    # 2026-06-17
    (re.compile(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b"), "ymd"),
    # 17 June 2026 / 17 Jun 2026
    (
        re.compile(
            r"\b(\d{1,2})\s+"
            r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+"
            r"(20\d{2})\b",
            re.IGNORECASE,
        ),
        "dMy",
    ),
    # June 17, 2026
    (
        re.compile(
            r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+"
            r"(\d{1,2}),?\s+(20\d{2})\b",
            re.IGNORECASE,
        ),
        "Mdy",
    ),
)

_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}


@dataclass(frozen=True, slots=True)
class ListingSelectors:
    """Where the rows are on the page, and what to read from each one.

    `row` selects one notification. `link` and `title` are evaluated relative
    to it; when they are omitted the first anchor in the row supplies both,
    which is what most of these pages amount to.
    """

    row: str
    link: str | None = None
    title: str | None = None
    date: str | None = None


def _text(node: object) -> str:
    # An XPath can return an element or a bare string (a text() or @attr
    # match), so both are handled rather than assumed.
    getter = getattr(node, "text_content", None)
    raw = getter() if callable(getter) else str(node)
    return " ".join(str(raw).split())


def parse_date(text: str) -> datetime | None:
    """Pull the first date out of a row's text, or return None.

    Returning None is a real answer: see the module docstring on why an
    undated notice must not be stamped with today.
    """
    for pattern, order in _DATE_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        try:
            if order == "dmy":
                day, month, year = (int(match.group(i)) for i in (1, 2, 3))
            elif order == "ymd":
                year, month, day = (int(match.group(i)) for i in (1, 2, 3))
            elif order == "dMy":
                day = int(match.group(1))
                month = _MONTHS[match.group(2)[:3].lower()]
                year = int(match.group(3))
            else:  # Mdy
                month = _MONTHS[match.group(1)[:3].lower()]
                day = int(match.group(2))
                year = int(match.group(3))
            return datetime(year, month, day, tzinfo=UTC)
        except (ValueError, KeyError):
            # A real date-shaped string that is not a valid date (31.02.2026).
            # Try the next pattern rather than failing the whole row.
            continue
    return None


def _first(node: object, xpath: str | None) -> object | None:
    if not xpath:
        return None
    try:
        found = node.xpath(xpath)  # type: ignore[attr-defined]
    except Exception as exc:  # lxml raises on a bad expression
        logger.warning("listing: bad xpath %r: %s", xpath, exc)
        return None
    return found[0] if found else None


def parse_listing(
    payload: bytes | str,
    *,
    base_url: str,
    selectors: ListingSelectors,
) -> ParsedFeed:
    """Read a notice board. Never raises for malformed input."""
    try:
        document = lxml_html.fromstring(payload)
    except Exception as exc:
        return ParsedFeed(items=(), feed_title=None, bozo_reason=f"unparseable HTML: {exc}")

    try:
        rows = document.xpath(selectors.row)
    except Exception as exc:
        return ParsedFeed(items=(), feed_title=None, bozo_reason=f"bad row xpath: {exc}")

    if not rows:
        # A silent empty result here means a redesign went unnoticed, so this
        # is reported the same way a malformed feed is.
        return ParsedFeed(
            items=(),
            feed_title=None,
            bozo_reason=f"row selector {selectors.row!r} matched nothing",
        )

    items: list[FeedItem] = []
    seen: set[str] = set()

    for row in rows[:MAX_ITEMS]:
        anchor = _first(row, selectors.link) if selectors.link else _first(row, ".//a[@href]")
        if anchor is None:
            continue
        href = anchor.get("href") if hasattr(anchor, "get") else None
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        link = urljoin(base_url, href.strip())

        title_node = _first(row, selectors.title) if selectors.title else anchor
        title = _text(title_node) if title_node is not None else ""
        if len(title) < MIN_TITLE_CHARS:
            # Pagination links, "Read more", icon-only anchors.
            continue

        date_node = _first(row, selectors.date) if selectors.date else None
        published = parse_date(_text(date_node) if date_node is not None else _text(row))

        if link in seen:
            continue
        seen.add(link)

        items.append(
            FeedItem(
                title=title,
                link=link,
                # The row's own text is the nearest thing to a standfirst these
                # pages have. It is the publisher's text, not generated.
                summary=_text(row)[:600] or None,
                author=None,
                published_at=published,
                guid=link,
            )
        )

    title_node = document.xpath("//title/text()")
    return ParsedFeed(
        items=tuple(items),
        feed_title=_text(title_node[0]) if title_node else None,
        bozo_reason=None if items else "no rows yielded a usable link and title",
    )


__all__ = ["ListingSelectors", "parse_date", "parse_listing"]
