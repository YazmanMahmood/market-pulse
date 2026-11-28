"""Response models for construction prices.

Three fields travel with every observation and are not decoration:

`price_type`    — a mill's list rate, an aggregator's observed band and a
                  government schedule rate are different claims; the UI
                  labels each rather than showing one "price".
`verification`  — how far the figure is from whoever set it.
`upstream_attribution` — who the source itself credits, since most Pakistani
                  rate sites republish each other.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.db.models.enums import PriceMovement, PriceType, PriceVerification


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PriceProductOut(ApiModel):
    id: uuid.UUID
    category: str
    name: str
    brand: str | None = None
    specification: str | None = None
    unit: str
    city: str


class PriceObservationOut(ApiModel):
    id: uuid.UUID
    price: float
    # Both ends of a published band. Null when the source quoted one figure;
    # `price` is then that figure, not a midpoint.
    price_low: float | None = None
    price_high: float | None = None
    currency: str

    price_type: PriceType
    verification: PriceVerification
    supplier: str | None = None
    source_name: str
    source_url: str
    upstream_attribution: str | None = None

    published_on: date | None = None
    # Exactly what the source printed, e.g. "Oct 2026" when it gave no day.
    published_text: str | None = None
    collected_at: datetime

    previous_price: float | None = None
    previous_observed_at: datetime | None = None
    price_difference: float | None = None
    percent_change: float | None = None
    movement: PriceMovement


class PriceRowOut(ApiModel):
    """A product with its most recent observation."""

    product: PriceProductOut
    latest: PriceObservationOut
    observation_count: int


class PricePageOut(ApiModel):
    items: list[PriceRowOut]
    total: int
    limit: int
    offset: int


class PriceHistoryOut(ApiModel):
    product: PriceProductOut
    observations: list[PriceObservationOut] = Field(default_factory=list)


class PriceFacetsOut(ApiModel):
    """What the filters can offer, derived from what is actually stored."""

    categories: list[str] = Field(default_factory=list)
    cities: list[str] = Field(default_factory=list)
    brands: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)


class PriceMovementSummaryOut(ApiModel):
    increased: int
    decreased: int
    unchanged: int
    new_record: int
    products: int
    observations: int
    last_collected_at: datetime | None = None


class PriceOverviewOut(ApiModel):
    summary: PriceMovementSummaryOut
    top_increases: list[PriceRowOut] = Field(default_factory=list)
    top_decreases: list[PriceRowOut] = Field(default_factory=list)
    recently_updated: list[PriceRowOut] = Field(default_factory=list)


class BrandComparisonOut(ApiModel):
    """Brands quoted for one category and unit, cheapest first."""

    category: str
    unit: str
    rows: list[PriceRowOut] = Field(default_factory=list)


class CityComparisonOut(ApiModel):
    city: str
    product_name: str
    unit: str
    price: float
    source_name: str
    collected_at: datetime
