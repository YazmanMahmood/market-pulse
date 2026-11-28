"""Turning what a rate page prints into something comparable.

Three jobs, all of which decide whether a comparison is honest:

* **Prices.** Pakistani rate pages quote ranges far more often than single
  figures ("Rs 202,000-222,000", "1,350 to 1,600"). A range is kept as a
  range; the midpoint is carried as the representative figure so a series can
  be plotted, and both ends travel with it so the UI never shows a midpoint
  as though the source had quoted it.
* **Units and cities.** Several sources fold the city into the unit
  ("per 1,000 (Islamabad)"). Left alone, that would make Islamabad bricks and
  national bricks look like two unrelated products with mangled units.
* **Identity.** `identity_key` is the thing that decides what gets compared
  with what. It is deliberately strict: a different unit, brand, grade or
  city is a different product, because diffing across any of those produces a
  percentage that means nothing.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import date

# Any dash a publisher might use between two figures, including the Urdu-page
# en/em dashes and the "to" spelling.
_RANGE = re.compile(
    r"(?i)^\s*(?:rs\.?|pkr|₨)?\s*([\d,]+(?:\.\d+)?)\s*(?:-|–|—|to|−)\s*"
    r"(?:rs\.?|pkr)?\s*([\d,]+(?:\.\d+)?)\s*$"
)
_SINGLE = re.compile(r"(?i)(?:rs\.?|pkr|₨)?\s*([\d,]+(?:\.\d+)?)")

_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}
_FULL_DATE = re.compile(
    r"(?i)\b(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(20\d{2})\b"
)
_ISO_DATE = re.compile(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b")

# A city in brackets at the end of a unit, or the word "national".
_CITY_IN_UNIT = re.compile(r"\s*\(([^)]+)\)\s*$")

KNOWN_CITIES = {
    "lahore",
    "karachi",
    "islamabad",
    "rawalpindi",
    "faisalabad",
    "multan",
    "peshawar",
    "quetta",
    "gujranwala",
    "sialkot",
    "hyderabad",
    "sukkur",
    "bahawalpur",
    "sargodha",
}

NATIONAL = "national"


@dataclass(frozen=True, slots=True)
class ParsedPrice:
    """A figure as published: a point, or a range with its midpoint."""

    value: float
    low: float | None
    high: float | None

    @property
    def is_range(self) -> bool:
        return self.low is not None and self.high is not None


def parse_price(raw: str) -> ParsedPrice | None:
    """Read a price cell. Returns None rather than guessing."""
    if not raw:
        return None
    text = unicodedata.normalize("NFKC", raw).strip()
    # Strip a trailing unit the publisher glued on ("Rs. 25,000 / day").
    text = re.split(r"[/]|\bper\b", text, maxsplit=1)[0].strip()

    match = _RANGE.match(text)
    if match:
        try:
            low = float(match.group(1).replace(",", ""))
            high = float(match.group(2).replace(",", ""))
        except ValueError:
            return None
        if low <= 0 or high <= 0:
            return None
        if low > high:
            low, high = high, low
        return ParsedPrice(value=round((low + high) / 2, 4), low=low, high=high)

    single = _SINGLE.search(text)
    if not single:
        return None
    try:
        value = float(single.group(1).replace(",", ""))
    except ValueError:
        return None
    return ParsedPrice(value=value, low=None, high=None) if value > 0 else None


def parse_published(raw: str | None) -> tuple[date | None, str | None]:
    """Return (full date or None, the raw text as printed).

    A month-only value such as "Oct 2026" yields no date. Choosing the 1st
    would state a day the publisher did not.
    """
    if not raw:
        return None, None
    text = " ".join(raw.split())[:64]
    if not text:
        return None, None

    iso = _ISO_DATE.search(text)
    if iso:
        try:
            return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3))), text
        except ValueError:
            return None, text

    full = _FULL_DATE.search(text)
    if full:
        try:
            return (
                date(int(full.group(3)), _MONTHS[full.group(2)[:3].lower()], int(full.group(1))),
                text,
            )
        except (ValueError, KeyError):
            return None, text
    return None, text


def split_unit_and_city(unit: str, default_city: str = NATIONAL) -> tuple[str, str]:
    """Pull a bracketed city out of a unit string.

    "per 1,000 (Islamabad)" -> ("per 1,000", "islamabad")
    "per 1,000 (national)"  -> ("per 1,000", "national")
    """
    cleaned = " ".join((unit or "").split())
    city = default_city
    match = _CITY_IN_UNIT.search(cleaned)
    if match:
        candidate = match.group(1).strip().lower()
        if candidate in KNOWN_CITIES or candidate in {NATIONAL, "pakistan", "pakistan-wide"}:
            city = NATIONAL if candidate in {NATIONAL, "pakistan", "pakistan-wide"} else candidate
            cleaned = cleaned[: match.start()].strip()
    return cleaned, city


def normalise_city(raw: str | None) -> str:
    if not raw:
        return NATIONAL
    value = " ".join(raw.split()).strip().lower()
    if value in {"", "pakistan", "pakistan-wide", "nationwide", "all", "-"}:
        return NATIONAL
    return value if value in KNOWN_CITIES else value[:64]


def _slug(value: str | None) -> str:
    if not value:
        return ""
    text = unicodedata.normalize("NFKD", value).lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def identity_key(
    *,
    category: str,
    name: str,
    brand: str | None,
    specification: str | None,
    unit: str,
    city: str,
) -> str:
    """The comparison key.

    Every dimension that would make a percentage meaningless if mixed is in
    here. Two observations are compared only when this matches exactly.
    """
    parts = [
        _slug(category),
        _slug(brand),
        _slug(name),
        _slug(specification),
        _slug(unit),
        _slug(city) or NATIONAL,
    ]
    return "|".join(parts)


def content_hash(
    *,
    identity: str,
    price: float,
    low: float | None,
    high: float | None,
    source_url: str,
    published_text: str | None,
) -> str:
    """Digest of the figure *as published*.

    Re-reading an unchanged page yields the same digest, and the unique
    constraint turns the second insert into a no-op. A changed price, a
    changed range or a newly stamped "checked" date all produce a new digest
    and therefore a new observation.
    """
    payload = "\x1f".join(
        [
            identity,
            f"{price:.4f}",
            f"{low:.4f}" if low is not None else "",
            f"{high:.4f}" if high is not None else "",
            source_url,
            published_text or "",
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


__all__ = [
    "NATIONAL",
    "ParsedPrice",
    "content_hash",
    "identity_key",
    "normalise_city",
    "parse_price",
    "parse_published",
    "split_unit_and_city",
]
