"""What a price collector returns.

A collector fetches one page and yields `PriceObservation`s. It never touches
the database — `store.py` does that, so the comparison rules and the
"never overwrite history" guarantee live in exactly one place.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from app.db.models.enums import PriceType, PriceVerification
from app.ingest.http import PoliteClient


@dataclass(frozen=True, slots=True)
class PriceObservation:
    """One price as a source published it."""

    category: str
    name: str
    unit: str
    price: float
    source_name: str
    source_url: str
    price_type: PriceType
    verification: PriceVerification

    brand: str | None = None
    specification: str | None = None
    city: str = "national"
    price_low: float | None = None
    price_high: float | None = None
    supplier: str | None = None
    # Who the page itself credits for the figure. Kept because most of these
    # sites republish each other and the chain matters.
    upstream_attribution: str | None = None
    published_on: date | None = None
    published_text: str | None = None
    currency: str = "PKR"


@dataclass(frozen=True, slots=True)
class CollectorResult:
    observations: list[PriceObservation] = field(default_factory=list)
    # Set when the page was reached but yielded nothing usable, so a layout
    # change is visible instead of looking like "no prices today".
    note: str | None = None


@dataclass(frozen=True, slots=True)
class PriceCollectorSpec:
    key: str
    description: str
    url: str
    collect: Callable[[PoliteClient], CollectorResult]
    enabled: bool = True
    unavailable_reason: str | None = None


__all__ = ["CollectorResult", "PriceCollectorSpec", "PriceObservation"]
