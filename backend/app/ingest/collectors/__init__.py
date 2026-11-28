"""Market-indicator collectors and the code that stores what they return.

A collector is a function that fetches one public source and returns
`Observation`s. It never touches the database; `record` does that, so the
rules about what may be written live in one place:

* an indicator is only flipped to `is_live=True` once a real observation has
  been stored for it, so the UI never promises a chart it cannot draw;
* values are keyed `(indicator, day)` and re-running a collector updates that
  day rather than appending a second point;
* every stored value carries `origin=LIVE` and the indicator keeps the URL it
  was read from, so a number on a chart can be traced back to its page.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.enums import DataOrigin
from app.db.models.intelligence import IndicatorValue, MarketIndicator
from app.ingest.collectors import fx, sbp
from app.ingest.collectors.base import Observation
from app.ingest.http import PoliteClient

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class RecordStats:
    stored: int = 0
    updated: int = 0
    unknown_indicator: int = 0

    def summary(self) -> str:
        return (
            f"{self.stored} new observations, {self.updated} updated, "
            f"{self.unknown_indicator} for unknown indicators"
        )


def record(session: Session, observations: list[Observation]) -> RecordStats:
    """Persist observations, creating no rows for indicators we do not track."""
    stats = RecordStats()

    for observation in observations:
        indicator = session.scalar(
            select(MarketIndicator).where(MarketIndicator.key == observation.indicator_key)
        )
        if indicator is None:
            # Seeded definitions are the registry of what this product tracks.
            # A collector returning something else is a config mismatch, not a
            # reason to invent an indicator.
            logger.warning("no indicator definition for %r", observation.indicator_key)
            stats.unknown_indicator += 1
            continue

        existing = session.scalar(
            select(IndicatorValue).where(
                IndicatorValue.indicator_id == indicator.id,
                IndicatorValue.observed_on == observation.observed_on,
            )
        )
        if existing is None:
            session.add(
                IndicatorValue(
                    indicator_id=indicator.id,
                    observed_on=observation.observed_on,
                    value=observation.value,
                    origin=DataOrigin.LIVE,
                )
            )
            stats.stored += 1
        elif float(existing.value) != observation.value:
            existing.value = observation.value
            existing.origin = DataOrigin.LIVE
            stats.updated += 1

        # Only now is the series real.
        if not indicator.is_live:
            indicator.is_live = True
            logger.info("indicator %s is now live", indicator.key)
        indicator.source_url = observation.source_url
        indicator.source_name = observation.source_name

    session.commit()
    logger.info("indicator record complete: %s", stats.summary())
    return stats


@dataclass(frozen=True, slots=True)
class CollectorSpec:
    """A registered indicator source."""

    key: str
    description: str
    collect: Callable[[PoliteClient], list[Observation]]
    # False for a source that is implemented and tested but cannot currently
    # be reached. It is not run, and its indicators stay `is_live=False` so
    # the UI reports "integration pending" instead of drawing a stale chart.
    enabled: bool
    unavailable_reason: str | None = None


COLLECTORS: tuple[CollectorSpec, ...] = (
    CollectorSpec(
        key="fx",
        description="USD/PKR interbank reference rate",
        collect=fx.collect,
        enabled=True,
    ),
    CollectorSpec(
        key="sbp",
        description="SBP M2M revaluation rate and policy rate",
        collect=sbp.collect,
        enabled=False,
        unavailable_reason=(
            "www.sbp.org.pk answers 403 to this application's HTTP client while serving "
            "the same URL to curl, consistently and regardless of request headers, so the "
            "block is on the TLS fingerprint. The parser is implemented and unit-tested "
            "against a saved copy of the page; see docs/SOURCES.md."
        ),
    ),
)


def run_collectors(session: Session, *, client: PoliteClient | None = None) -> RecordStats:
    """Run every enabled collector and store what they return."""
    totals = RecordStats()
    owns_client = client is None
    active = client or PoliteClient()

    try:
        for spec in COLLECTORS:
            if not spec.enabled:
                logger.info("collector %s is disabled: %s", spec.key, spec.unavailable_reason)
                continue
            observations = spec.collect(active)
            stats = record(session, observations)
            totals.stored += stats.stored
            totals.updated += stats.updated
            totals.unknown_indicator += stats.unknown_indicator
    finally:
        if owns_client:
            active.close()

    return totals
