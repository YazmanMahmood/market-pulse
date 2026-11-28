"""Construction material and machinery prices, with their history.

Two tables rather than one, because a price observation and the thing it is
a price *of* have different lifetimes. `MaterialProduct` is the identity a
reader compares over time — brand, specification, unit and city together.
`MaterialPrice` is append-only: a new observation never updates an old one,
so the series behind "cement is up 4% since October" is always reconstructible.

Why not `MarketIndicator` / `IndicatorValue`? That pair is one scalar series
keyed by `(indicator, day)` — right for USD/PKR, wrong here. A cement price
is only meaningful with its brand, bag size and city attached, and the same
day can legitimately carry several observations of "cement" from different
sources and cities. Forcing that into a single daily scalar would silently
average away the dimensions that make the number usable.

**Identity is explicit.** `identity_key` is a normalised join of category,
brand, name, specification, unit and city. Two observations are compared only
when that key matches exactly, which is what stops "Grade 60 saria per kg in
Lahore" being diffed against "Grade 40 saria per tonne, national".
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, UUIDType, str_enum
from app.db.models.enums import DataOrigin, PriceMovement, PriceType, PriceVerification


class MaterialProduct(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One comparable thing: a brand+spec+unit+city combination."""

    __tablename__ = "material_products"

    # Config-driven like the rest of the catalog, so adding "insulation"
    # needs no migration.
    category: Mapped[str] = mapped_column(String(48), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    brand: Mapped[str | None] = mapped_column(String(120))
    specification: Mapped[str | None] = mapped_column(String(200))
    unit: Mapped[str] = mapped_column(String(64), nullable=False)
    # "national" when the source quotes a Pakistan-wide figure. Never null,
    # so the comparison key cannot differ by a null/'' distinction.
    city: Mapped[str] = mapped_column(String(64), nullable=False, default="national")

    # Normalised join of the five fields above. The comparison key.
    identity_key: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)

    prices: Mapped[list[MaterialPrice]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_material_products_category", "category"),
        Index("ix_material_products_city", "city"),
        Index("ix_material_products_brand", "brand"),
    )

    def __repr__(self) -> str:
        return f"MaterialProduct(key={self.identity_key!r})"


class MaterialPrice(UUIDPrimaryKeyMixin, Base):
    """One observation. Never updated once written."""

    __tablename__ = "material_prices"

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("material_products.id", ondelete="CASCADE"), nullable=False
    )

    # The representative figure. For a range this is the midpoint, with both
    # ends kept below -- a reader should never see a midpoint presented as if
    # the source had quoted a single number.
    price: Mapped[float] = mapped_column(Numeric(16, 4), nullable=False)
    price_low: Mapped[float | None] = mapped_column(Numeric(16, 4))
    price_high: Mapped[float | None] = mapped_column(Numeric(16, 4))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="PKR")

    price_type: Mapped[PriceType] = mapped_column(str_enum(PriceType, 32), nullable=False)
    verification: Mapped[PriceVerification] = mapped_column(
        str_enum(PriceVerification, 16),
        nullable=False,
        default=PriceVerification.UNVERIFIED,
    )

    supplier: Mapped[str | None] = mapped_column(String(200))
    source_name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    # Who the source itself credits. Most Pakistani rate sites republish each
    # other, and dropping this would present an aggregator as the origin.
    upstream_attribution: Mapped[str | None] = mapped_column(String(300))

    # The date the source says the figure was checked. Null when it says
    # nothing -- never backfilled with "today", which would date a stale
    # figure as fresh.
    published_on: Mapped[date | None] = mapped_column(Date)
    # Exactly what the source printed -- "29 Oct 2026", or just "Oct 2026".
    # `published_on` is set only for a full date, because turning "Oct 2026"
    # into the 1st would claim a precision the publisher did not give.
    published_text: Mapped[str | None] = mapped_column(String(64))
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # --- Comparison against the previous observation of the same product ---
    previous_price: Mapped[float | None] = mapped_column(Numeric(16, 4))
    previous_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    price_difference: Mapped[float | None] = mapped_column(Numeric(16, 4))
    percent_change: Mapped[float | None] = mapped_column(Numeric(10, 4))
    movement: Mapped[PriceMovement] = mapped_column(
        str_enum(PriceMovement, 16),
        nullable=False,
        default=PriceMovement.NEW_RECORD,
    )

    # Digest of the figure as published (price, range, source, checked date).
    # Re-scraping an unchanged page produces the same hash and is rejected by
    # the unique constraint, so a daily poll does not grow the table.
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    origin: Mapped[DataOrigin] = mapped_column(
        str_enum(DataOrigin, 16), nullable=False, default=DataOrigin.LIVE
    )

    product: Mapped[MaterialProduct] = relationship(back_populates="prices")

    __table_args__ = (
        UniqueConstraint("product_id", "content_hash", name="uq_material_prices_observation"),
        Index("ix_material_prices_product_time", "product_id", "collected_at"),
        Index("ix_material_prices_movement", "movement"),
        Index("ix_material_prices_collected", "collected_at"),
    )

    def __repr__(self) -> str:
        return f"MaterialPrice(product={self.product_id}, price={self.price})"
