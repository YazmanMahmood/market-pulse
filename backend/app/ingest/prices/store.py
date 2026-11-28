"""Persisting an observation and comparing it with the last one.

The rules the brief is strictest about all live here:

* **History is never overwritten.** Every accepted observation is a new row.
  Nothing updates `price` on an existing row, ever.
* **Like is compared only with like.** The previous observation is looked up
  by `identity_key`, which already encodes brand, specification, unit and
  city, so a tonne rate is never diffed against a per-kg rate.
* **Re-reading an unchanged page is not a new observation.** The content
  hash covers the figure, its range and the source's own "checked" date; a
  repeat insert is dropped rather than recorded as UNCHANGED, which would
  otherwise manufacture a movement every time the poller ran.
* **UNCHANGED is a real answer.** When the source restates the same price
  under a *new* checked date, that is a genuine observation and is stored
  with `movement = unchanged` and a percent change of zero.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models.enums import DataOrigin, PriceMovement
from app.db.models.materials import MaterialPrice, MaterialProduct
from app.ingest.prices.base import PriceObservation
from app.ingest.prices.normalise import (
    content_hash,
    identity_key,
    normalise_city,
)

logger = logging.getLogger(__name__)

# Below this the movement is noise from rounding a published range, not a
# real change. 0.01% of the price.
UNCHANGED_EPSILON = 0.0001


@dataclass(slots=True)
class StoreStats:
    seen: int = 0
    stored: int = 0
    duplicate: int = 0
    new_products: int = 0
    increased: int = 0
    decreased: int = 0
    unchanged: int = 0
    new_record: int = 0
    rejected: int = 0

    def summary(self) -> str:
        return (
            f"{self.seen} seen, {self.stored} stored "
            f"({self.new_record} new, {self.increased} up, {self.decreased} down, "
            f"{self.unchanged} unchanged), {self.duplicate} unchanged-duplicates skipped, "
            f"{self.rejected} rejected"
        )


def _get_or_create_product(
    session: Session, observation: PriceObservation, stats: StoreStats
) -> MaterialProduct:
    city = normalise_city(observation.city)
    key = identity_key(
        category=observation.category,
        name=observation.name,
        brand=observation.brand,
        specification=observation.specification,
        unit=observation.unit,
        city=city,
    )
    product = session.scalar(select(MaterialProduct).where(MaterialProduct.identity_key == key))
    if product is not None:
        return product

    product = MaterialProduct(
        category=observation.category,
        name=observation.name[:200],
        brand=(observation.brand or None),
        specification=(observation.specification or None),
        unit=observation.unit[:64],
        city=city,
        identity_key=key,
    )
    session.add(product)
    session.flush()
    stats.new_products += 1
    return product


def _latest_price(session: Session, product_id: object) -> MaterialPrice | None:
    return session.scalar(
        select(MaterialPrice)
        .where(MaterialPrice.product_id == product_id)
        .order_by(MaterialPrice.collected_at.desc())
        .limit(1)
    )


def _movement(
    new: float, previous: float | None
) -> tuple[PriceMovement, float | None, float | None]:
    """(movement, absolute difference, percent change)."""
    if previous is None:
        return PriceMovement.NEW_RECORD, None, None
    difference = new - previous
    if previous == 0:
        # Cannot express a percentage against zero; the difference still holds.
        return (
            PriceMovement.INCREASED if difference > 0 else PriceMovement.UNCHANGED,
            round(difference, 4),
            None,
        )
    percent = (difference / previous) * 100
    if abs(percent) < UNCHANGED_EPSILON:
        return PriceMovement.UNCHANGED, 0.0, 0.0
    movement = PriceMovement.INCREASED if difference > 0 else PriceMovement.DECREASED
    return movement, round(difference, 4), round(percent, 4)


def store_observation(
    session: Session, observation: PriceObservation, stats: StoreStats
) -> MaterialPrice | None:
    """Store one observation, or return None if it is a repeat."""
    stats.seen += 1

    if observation.price <= 0:
        stats.rejected += 1
        return None

    product = _get_or_create_product(session, observation, stats)
    digest = content_hash(
        identity=product.identity_key,
        price=observation.price,
        low=observation.price_low,
        high=observation.price_high,
        source_url=observation.source_url,
        published_text=observation.published_text,
    )

    existing = session.scalar(
        select(MaterialPrice).where(
            MaterialPrice.product_id == product.id,
            MaterialPrice.content_hash == digest,
        )
    )
    if existing is not None:
        # The page has not changed since the last run.
        stats.duplicate += 1
        return None

    previous = _latest_price(session, product.id)
    previous_value = float(previous.price) if previous is not None else None
    movement, difference, percent = _movement(observation.price, previous_value)

    row = MaterialPrice(
        product_id=product.id,
        price=observation.price,
        price_low=observation.price_low,
        price_high=observation.price_high,
        currency=observation.currency,
        price_type=observation.price_type,
        verification=observation.verification,
        supplier=observation.supplier,
        source_name=observation.source_name,
        source_url=observation.source_url,
        upstream_attribution=observation.upstream_attribution,
        published_on=observation.published_on,
        published_text=observation.published_text,
        collected_at=datetime.now(UTC),
        previous_price=previous_value,
        previous_observed_at=previous.collected_at if previous is not None else None,
        price_difference=difference,
        percent_change=percent,
        movement=movement,
        content_hash=digest,
        origin=DataOrigin.LIVE,
    )
    session.add(row)

    try:
        session.flush()
    except IntegrityError:
        # Two parsers on one run produced the same figure for the same
        # product. Harmless; the first one is already stored.
        session.rollback()
        stats.duplicate += 1
        return None

    stats.stored += 1
    if movement is PriceMovement.INCREASED:
        stats.increased += 1
    elif movement is PriceMovement.DECREASED:
        stats.decreased += 1
    elif movement is PriceMovement.UNCHANGED:
        stats.unchanged += 1
    else:
        stats.new_record += 1
    return row


def store_many(session: Session, observations: list[PriceObservation]) -> StoreStats:
    stats = StoreStats()
    for observation in observations:
        store_observation(session, observation, stats)
    logger.info("price store complete: %s", stats.summary())
    return stats


__all__ = ["StoreStats", "store_many", "store_observation"]
