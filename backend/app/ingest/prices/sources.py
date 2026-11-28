"""Parsers for the construction-rate pages that actually publish prices.

Four of the fifty-eight supplied sources carry machine-readable rates. The
rest are brochure sites, dead hosts, anti-bot walls or robots-disallowed;
`docs/CONSTRUCTION_PRICES.md` records every one and why.

Each parser is deliberately literal about what it is reading. Two of these
sites are **aggregators** that republish figures they credit to other sites,
so their observations are typed `AGGREGATED_RANGE` / `AGGREGATOR` and carry
the upstream name. Kamran Steel publishes its own mill rates, so it is
`MANUFACTURER_LIST` / `PRIMARY`. Collapsing those into one "price" would
present a republished range as a mill quotation.
"""

from __future__ import annotations

import logging
import re

from lxml import html as lxml_html

from app.db.models.enums import PriceType, PriceVerification
from app.ingest.http import PoliteClient
from app.ingest.prices.base import CollectorResult, PriceObservation
from app.ingest.prices.normalise import (
    NATIONAL,
    normalise_city,
    parse_price,
    parse_published,
    split_unit_and_city,
)

logger = logging.getLogger(__name__)

# A footnote some pages glue onto the product cell with no separator.
_FOOTNOTE = re.compile(r"(?i)\s*Not recommended\s*$")
# "Kohat (White cement)" -> brand "Kohat", spec "White cement".
_BRAND_SPEC = re.compile(r"^(.*?)\s*\(([^)]+)\)\s*$")


def _clean(text: str) -> str:
    return " ".join((text or "").split())


def _split_brand_spec(product: str) -> tuple[str, str | None, str | None]:
    """(display name, brand, specification)."""
    name = _FOOTNOTE.sub("", _clean(product)).strip()
    match = _BRAND_SPEC.match(name)
    if match:
        brand = match.group(1).strip() or None
        spec = match.group(2).strip() or None
        return name, brand, spec
    return name, None, None


def _rows(table: object) -> list[list[str]]:
    out: list[list[str]] = []
    for tr in table.xpath(".//tr"):  # type: ignore[attr-defined]
        cells = [_clean(c.text_content()) for c in tr.xpath("./th|./td")]
        if cells:
            out.append(cells)
    return out


def _fetch(client: PoliteClient, url: str) -> tuple[object | None, str | None]:
    result = client.get(url, accept="text/html,application/xhtml+xml")
    if not result.ok:
        return None, f"HTTP {result.status_code}"
    try:
        return lxml_html.fromstring(result.content), None
    except Exception as exc:  # pragma: no cover - malformed HTML
        return None, f"unparseable HTML: {type(exc).__name__}"


# --------------------------------------------------------------------------
# apnagharbuilders.com/material-rates
# --------------------------------------------------------------------------

APNAGHAR_URL = "https://apnagharbuilders.com/material-rates/"

# The page heads each table with the material group. Mapped to the canonical
# category keys the dashboard filters on.
APNAGHAR_CATEGORIES: dict[str, str] = {
    "steel bars": "steel",
    "cement": "cement",
    "bricks and blocks": "bricks",
    "sand and crush": "aggregate",
    "electrical cables": "cables",
    "water pipes": "pipes",
    "tiles": "tiles",
    "marble and stone": "marble",
    "paint": "paint",
    "glass": "glass",
}


def _category_for(heading: str) -> str | None:
    lowered = heading.lower()
    for prefix, key in APNAGHAR_CATEGORIES.items():
        if lowered.startswith(prefix):
            return key
    return None


def collect_apnaghar(client: PoliteClient) -> CollectorResult:
    document, error = _fetch(client, APNAGHAR_URL)
    if document is None:
        return CollectorResult(note=error)

    observations: list[PriceObservation] = []
    for table in document.xpath("//table"):  # type: ignore[attr-defined]
        heading_nodes = table.xpath("preceding::*[self::h1 or self::h2 or self::h3 or self::h4][1]")
        heading = _clean(heading_nodes[0].text_content()) if heading_nodes else ""
        category = _category_for(heading)
        if category is None:
            continue

        for cells in _rows(table):
            if len(cells) < 4 or cells[0].lower() == "product":
                continue
            product, price_text, unit_text, checked = cells[0], cells[1], cells[2], cells[3]
            attribution = cells[4] if len(cells) > 4 else None

            parsed = parse_price(price_text)
            if parsed is None:
                continue
            unit, city = split_unit_and_city(unit_text)
            published_on, published_text = parse_published(checked)
            name, brand, spec = _split_brand_spec(product)

            observations.append(
                PriceObservation(
                    category=category,
                    name=name,
                    brand=brand,
                    specification=spec,
                    unit=unit,
                    city=city,
                    price=parsed.value,
                    price_low=parsed.low,
                    price_high=parsed.high,
                    source_name="Apna Ghar Builders",
                    source_url=APNAGHAR_URL,
                    # The page states a band it observed across sellers.
                    price_type=(
                        PriceType.AGGREGATED_RANGE if parsed.is_range else PriceType.MARKET_RATE
                    ),
                    verification=PriceVerification.AGGREGATOR,
                    upstream_attribution=_clean(attribution)[:300] if attribution else None,
                    published_on=published_on,
                    published_text=published_text,
                )
            )

    note = None if observations else "no rate tables matched a known heading"
    return CollectorResult(observations=observations, note=note)


# --------------------------------------------------------------------------
# greyhisaab.com
# --------------------------------------------------------------------------

GREYHISAAB_URL = "https://greyhisaab.com/construction-material-rates-pakistan/"

# "Cement, OPC" / "Steel, Grade 60 deformed bar" -> (category, specification)
GREYHISAAB_PREFIXES: dict[str, str] = {
    "cement": "cement",
    "steel": "steel",
    "bricks": "bricks",
    "brick": "bricks",
    "sand": "aggregate",
    "crush": "aggregate",
    "gravel": "aggregate",
    "bajri": "aggregate",
    "tiles": "tiles",
    "tile": "tiles",
    "marble": "marble",
    "granite": "marble",
    "paint": "paint",
    "glass": "glass",
    "pipe": "pipes",
    "pipes": "pipes",
    "cable": "cables",
    "cables": "cables",
    "wood": "wood",
    "timber": "wood",
    "labour": "labour",
    "labor": "labour",
    "sanitary": "sanitary",
}


def _category_from_name(name: str) -> str | None:
    head = name.split(",")[0].strip().lower()
    if head in GREYHISAAB_PREFIXES:
        return GREYHISAAB_PREFIXES[head]
    first = head.split()[0] if head.split() else ""
    return GREYHISAAB_PREFIXES.get(first)


def collect_greyhisaab(client: PoliteClient) -> CollectorResult:
    document, error = _fetch(client, GREYHISAAB_URL)
    if document is None:
        return CollectorResult(note=error)

    observations: list[PriceObservation] = []
    for table in document.xpath("//table"):  # type: ignore[attr-defined]
        rows = _rows(table)
        if not rows:
            continue
        header = [c.lower() for c in rows[0]]
        if "material" not in header[0]:
            continue

        for cells in rows[1:]:
            if len(cells) < 4:
                continue
            material, unit_text, rate_text, city_text = cells[0], cells[1], cells[2], cells[3]
            checked = cells[4] if len(cells) > 4 else None
            attribution = cells[5] if len(cells) > 5 else None

            category = _category_from_name(material)
            if category is None:
                continue
            parsed = parse_price(rate_text)
            if parsed is None:
                continue

            published_on, published_text = parse_published(checked)
            # "Cement, OPC" -> name "Cement", specification "OPC"
            parts = [p.strip() for p in material.split(",", 1)]
            name = parts[0]
            spec = parts[1] if len(parts) > 1 else None

            observations.append(
                PriceObservation(
                    category=category,
                    name=name,
                    specification=spec,
                    unit=_clean(unit_text),
                    city=normalise_city(city_text),
                    price=parsed.value,
                    price_low=parsed.low,
                    price_high=parsed.high,
                    source_name="Grey Hisaab",
                    source_url=GREYHISAAB_URL,
                    price_type=(
                        PriceType.AGGREGATED_RANGE if parsed.is_range else PriceType.MARKET_RATE
                    ),
                    verification=PriceVerification.AGGREGATOR,
                    upstream_attribution=_clean(attribution)[:300] if attribution else None,
                    published_on=published_on,
                    published_text=published_text,
                )
            )

    note = None if observations else "rate table not found or header changed"
    return CollectorResult(observations=observations, note=note)


# --------------------------------------------------------------------------
# finishes.pk
# --------------------------------------------------------------------------

FINISHES_URL = "https://finishes.pk/construction-rates-pakistan/"


def collect_finishes(client: PoliteClient) -> CollectorResult:
    document, error = _fetch(client, FINISHES_URL)
    if document is None:
        return CollectorResult(note=error)

    observations: list[PriceObservation] = []
    for table in document.xpath("//table"):  # type: ignore[attr-defined]
        rows = _rows(table)
        if not rows:
            continue
        header = [c.lower() for c in rows[0]]
        if not header or "material" not in header[0]:
            continue
        has_range = any("range" in c for c in header)

        for cells in rows[1:]:
            if len(cells) < 3:
                continue
            material, rate_text, unit_text = cells[0], cells[1], cells[2]
            range_text = cells[3] if has_range and len(cells) > 3 else None

            category = _category_from_name(material)
            if category is None:
                continue
            point = parse_price(rate_text)
            if point is None:
                continue

            # The page gives a headline rate *and* the band behind it. Keep
            # the band; it is the honest width of the figure.
            band = parse_price(range_text) if range_text else None
            low = band.low if band and band.is_range else None
            high = band.high if band and band.is_range else None

            name = material.split("/")[0].strip()
            observations.append(
                PriceObservation(
                    category=category,
                    name=name,
                    unit=_clean(unit_text),
                    city=NATIONAL,
                    price=point.value,
                    price_low=low,
                    price_high=high,
                    source_name="Finishes.pk",
                    source_url=FINISHES_URL,
                    price_type=PriceType.MARKET_RATE,
                    verification=PriceVerification.AGGREGATOR,
                    published_on=None,
                    published_text=None,
                )
            )

    note = None if observations else "rate table not found or header changed"
    return CollectorResult(observations=observations, note=note)


# --------------------------------------------------------------------------
# kamransteel.com  (a manufacturer publishing its own rates)
# --------------------------------------------------------------------------

KAMRAN_URL = "https://kamransteel.com/"

# The table is wide: one row per grade, one column per selling unit. Each
# cell is its own observation, because a per-kg rate and a per-tonne rate are
# different products under the identity rule.
_KAMRAN_UNITS = re.compile(r"(?i)^per\s+(.+)$")


def collect_kamran_steel(client: PoliteClient) -> CollectorResult:
    document, error = _fetch(client, KAMRAN_URL)
    if document is None:
        return CollectorResult(note=error)

    observations: list[PriceObservation] = []
    for table in document.xpath("//table"):  # type: ignore[attr-defined]
        rows = _rows(table)
        if len(rows) < 2:
            continue
        header = rows[0]
        unit_columns: list[tuple[int, str]] = []
        for index, cell in enumerate(header[1:], start=1):
            match = _KAMRAN_UNITS.match(cell)
            if match:
                unit_columns.append((index, f"per {match.group(1).strip()}"))
        if not unit_columns:
            continue

        for cells in rows[1:]:
            if not cells or len(cells) < 2:
                continue
            grade = cells[0]
            if not grade or grade.lower().startswith("deformed"):
                continue
            for index, unit in unit_columns:
                if index >= len(cells):
                    continue
                parsed = parse_price(cells[index])
                if parsed is None:
                    continue
                observations.append(
                    PriceObservation(
                        category="steel",
                        name=grade,
                        brand="Kamran Steel",
                        specification=grade,
                        unit=unit,
                        city=NATIONAL,
                        price=parsed.value,
                        price_low=parsed.low,
                        price_high=parsed.high,
                        source_name="Kamran Steel",
                        source_url=KAMRAN_URL,
                        # The mill's own published rate, not a market survey.
                        price_type=PriceType.MANUFACTURER_LIST,
                        verification=PriceVerification.PRIMARY,
                        published_on=None,
                        published_text=None,
                    )
                )

    note = None if observations else "rate table not found or header changed"
    return CollectorResult(observations=observations, note=note)


__all__ = [
    "collect_apnaghar",
    "collect_finishes",
    "collect_greyhisaab",
    "collect_kamran_steel",
]
