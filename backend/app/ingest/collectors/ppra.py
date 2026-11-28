"""Public procurement opportunities from PPRA.

Source: https://epms.ppra.gov.pk/public/tenders/active-tenders

PPRA is the federal procurement regulator; this is the public notice board
every government tender is required to appear on, published so that suppliers
can find and bid on it. Reading it is the intended use. The host publishes no
robots.txt (404, so no restrictions under RFC 9309) and the listing is
server-rendered HTML, so no browser automation is needed.

Relevance, not volume
---------------------
There are ~1,900 active tenders at any time, almost none of which matter to a
given business. Each one is scored with the same catalog matcher used for news
and only those that match a configured industry become opportunities. A
cement tender reaches a construction business; a hospital's MRI contract
reaches nobody here, and is simply not stored.

Nothing about a tender is inferred. Title, organisation, reference number and
closing date are copied from the notice, and the value is left null because
PPRA's listing does not publish one — an estimated contract value would be
fabrication.
"""

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import urljoin

from app.ingest.http import PoliteClient

logger = logging.getLogger(__name__)

BASE_URL = "https://epms.ppra.gov.pk"
LISTING_URL = f"{BASE_URL}/public/tenders/active-tenders"
SOURCE_NAME = "PPRA e-Publish & Monitoring System"

_ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL_RE = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.S | re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_DETAIL_HREF_RE = re.compile(r'href="([^"]*tender-details/[^"]+)"', re.I)

# "Dec 28, 2026 02:30 PM" and "Nov 24, 2026"
_DATETIME_FORMATS = ("%b %d, %Y %I:%M %p", "%b %d, %Y")

# Pulled out of the detail row that follows each tender row.
_FIELD_RE = re.compile(
    r"Organization\s*(?P<org>.*?)\s*Tender Type\s*(?P<ttype>.*?)\s*"
    r"Procurement Category\s*(?P<pcat>.*?)\s*Sector\s*(?P<sector>.*?)\s*"
    r"Tender Nature\s*(?P<nature>.*?)\s*Advertised",
    re.S | re.I,
)


@dataclass(frozen=True, slots=True)
class Tender:
    """One public tender notice, exactly as published."""

    reference: str
    title: str
    organisation: str | None
    sector: str | None
    procurement_category: str | None
    status: str | None
    advertised_on: date | None
    closing_at: datetime | None
    detail_url: str

    @property
    def search_text(self) -> str:
        """What the catalog matcher scores, for relevance."""
        return " ".join(filter(None, (self.title, self.organisation, self.sector)))


def _text(fragment: str) -> str:
    return _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", fragment))).strip()


def _parse_moment(raw: str) -> datetime | None:
    cleaned = _WS_RE.sub(" ", raw).strip()
    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def parse(page: str) -> list[Tender]:
    """Extract tenders from a listing page. Never raises.

    The listing alternates a summary row with a detail row, so rows are walked
    in order and a detail row is attached to the tender above it.
    """
    tenders: list[Tender] = []
    pending: dict[str, object] | None = None

    for row in _ROW_RE.findall(page):
        cells = _CELL_RE.findall(row)

        # Detail row: one wide cell holding the labelled fields.
        if len(cells) == 1:
            if pending is not None:
                _attach_details(pending, _text(cells[0]))
                tender = _finalise(pending)
                if tender is not None:
                    tenders.append(tender)
                pending = None
            continue

        # Summary row: reference, title, status, dates, links.
        if len(cells) < 7:
            continue

        href_match = _DETAIL_HREF_RE.search(row)
        if href_match is None:
            continue

        # "TS0000080831E Procurement" -> the reference is the first token.
        reference = _text(cells[2]).split(" ", 1)[0]
        if not reference:
            continue

        # A tender already waiting means its detail row never arrived; keep it.
        if pending is not None:
            tender = _finalise(pending)
            if tender is not None:
                tenders.append(tender)

        pending = {
            "reference": reference,
            "title": _text(cells[3]),
            "status": _text(cells[4]) or None,
            "advertised_on": _parse_moment(_text(cells[5])),
            "closing_at": _parse_moment(_text(cells[6])),
            "detail_url": urljoin(BASE_URL, html.unescape(href_match.group(1))),
        }

    if pending is not None:
        tender = _finalise(pending)
        if tender is not None:
            tenders.append(tender)

    logger.info("parsed %s tenders from PPRA listing", len(tenders))
    return tenders


def _attach_details(pending: dict[str, object], detail_text: str) -> None:
    match = _FIELD_RE.search(detail_text)
    if match is None:
        return
    pending["organisation"] = match.group("org").strip() or None
    pending["sector"] = match.group("sector").strip() or None
    pending["procurement_category"] = match.group("pcat").strip() or None


def _finalise(pending: dict[str, object]) -> Tender | None:
    title = str(pending.get("title") or "").strip()
    if not title:
        return None
    advertised = pending.get("advertised_on")
    closing = pending.get("closing_at")
    return Tender(
        reference=str(pending["reference"]),
        title=title,
        organisation=pending.get("organisation"),  # type: ignore[arg-type]
        sector=pending.get("sector"),  # type: ignore[arg-type]
        procurement_category=pending.get("procurement_category"),  # type: ignore[arg-type]
        status=pending.get("status"),  # type: ignore[arg-type]
        advertised_on=advertised.date() if isinstance(advertised, datetime) else None,
        closing_at=closing if isinstance(closing, datetime) else None,
        detail_url=str(pending["detail_url"]),
    )


def fetch(client: PoliteClient, *, pages: int = 1) -> list[Tender]:
    """Fetch and parse `pages` of the active-tender listing."""
    tenders: list[Tender] = []
    for page_number in range(1, pages + 1):
        url = LISTING_URL if page_number == 1 else f"{LISTING_URL}?page={page_number}"
        try:
            result = client.get(url, accept="text/html,*/*")
        except Exception as exc:
            logger.warning("PPRA fetch failed for page %s: %s", page_number, exc)
            break
        if not result.ok:
            logger.warning("PPRA returned HTTP %s for page %s", result.status_code, page_number)
            break
        page_tenders = parse(result.text())
        if not page_tenders:
            break
        tenders.extend(page_tenders)
    return tenders
