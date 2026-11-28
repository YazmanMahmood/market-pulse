"""Construction price collection.

The registry below is the whole list of sources that publish machine-readable
rates. A source that is reachable but publishes nothing usable is listed
`enabled=False` with the reason, rather than dropped — a silent absence would
leave someone re-investigating it next quarter.
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.ingest.http import PoliteClient
from app.ingest.prices.base import CollectorResult, PriceCollectorSpec, PriceObservation
from app.ingest.prices.sources import (
    APNAGHAR_URL,
    FINISHES_URL,
    GREYHISAAB_URL,
    KAMRAN_URL,
    collect_apnaghar,
    collect_finishes,
    collect_greyhisaab,
    collect_kamran_steel,
)
from app.ingest.prices.store import StoreStats, store_many

logger = logging.getLogger(__name__)


def _unavailable(_: PoliteClient) -> CollectorResult:
    return CollectorResult(note="collector disabled")


PRICE_COLLECTORS: tuple[PriceCollectorSpec, ...] = (
    PriceCollectorSpec(
        key="apnaghar",
        description="Apna Ghar Builders — ten material tables with ranges and checked dates",
        url=APNAGHAR_URL,
        collect=collect_apnaghar,
    ),
    PriceCollectorSpec(
        key="greyhisaab",
        description="Grey Hisaab — material rates carrying an explicit city column",
        url=GREYHISAAB_URL,
        collect=collect_greyhisaab,
    ),
    PriceCollectorSpec(
        key="finishes",
        description="Finishes.pk — headline rate plus the band behind it",
        url=FINISHES_URL,
        collect=collect_finishes,
    ),
    PriceCollectorSpec(
        key="kamran_steel",
        description="Kamran Steel — the mill's own grade rates, a primary source",
        url=KAMRAN_URL,
        collect=collect_kamran_steel,
    ),
    PriceCollectorSpec(
        key="garmala",
        description="Garmala — machinery rental listings",
        url="https://www.garmala.com/equipment",
        collect=_unavailable,
        enabled=False,
        unavailable_reason=(
            "The page's JSON-LD carries ten Offer objects whose `name` is the shop, not the "
            "machine, and all ten quote the identical 'Rs. 25,000 / day'. That is a template "
            "default, not a per-machine rental rate, so ingesting it would put a fabricated "
            "number in the database under a real source's name."
        ),
    ),
)


def collect_prices(
    session: Session,
    *,
    client: PoliteClient | None = None,
    only: str | None = None,
) -> tuple[StoreStats, dict[str, str]]:
    """Run every enabled collector and store what they return.

    Returns the aggregate stats and a per-source note for anything that came
    back empty, so a layout change surfaces instead of reading as "no prices
    changed today".
    """
    owns_client = client is None
    active = client or PoliteClient()
    gathered: list[PriceObservation] = []
    notes: dict[str, str] = {}

    try:
        for spec in PRICE_COLLECTORS:
            if only and spec.key != only:
                continue
            if not spec.enabled:
                notes[spec.key] = spec.unavailable_reason or "disabled"
                logger.info("price collector %s disabled: %s", spec.key, notes[spec.key])
                continue
            try:
                result = spec.collect(active)
            except Exception as exc:  # pragma: no cover - defensive
                logger.exception("price collector %s failed", spec.key)
                notes[spec.key] = f"{type(exc).__name__}: {exc}"
                continue
            if result.note:
                notes[spec.key] = result.note
            logger.info("price collector %s: %d observations", spec.key, len(result.observations))
            gathered.extend(result.observations)
    finally:
        if owns_client:
            active.close()

    stats = store_many(session, gathered)
    return stats, notes


__all__ = [
    "PRICE_COLLECTORS",
    "PriceCollectorSpec",
    "PriceObservation",
    "StoreStats",
    "collect_prices",
]
