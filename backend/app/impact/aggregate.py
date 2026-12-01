"""Dashboard rollups. Reads stored rows; estimates nothing.

Every number this module returns is a sum, a count or an average over rows
that `service.py` already wrote and that each carry their own citation. There
is no model call here and no second-guessing of what was stored, which is
what makes the dashboard reproducible: the same rows always produce the same
tiles.

Two rules shape the shapes returned.

**A total that mixes bases is a lie.** Only impacts whose `estimate_basis` is
`OWNER_REVENUE` have a PKR figure; the rest have percentages alone. Summing
across them would quietly count the second group as zero, so the money
totals carry `priced_events` and `unpriced_events` beside them and the UI is
expected to say how many events the total does *not* cover.

**Empty is a state, not a zero.** A business with no analysed events gets
`has_data = False` rather than a row of confident-looking zeros.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, selectinload

from app.db.models.ai import IntelligenceFinding
from app.db.models.enums import (
    EstimateBasis,
    EventDirection,
    ImpactLevel,
    SupplyChainStatus,
)
from app.db.models.impact import EventImpact, SupplyLink

#: The time filters the dashboard offers, in days. Mirrored by the frontend's
#: range selector; `None` means every stored row.
WINDOW_DAYS: dict[str, int | None] = {
    "7d": 7,
    "30d": 30,
    "3m": 90,
    "6m": 182,
    "1y": 365,
    "all": None,
}
DEFAULT_WINDOW = "30d"

#: How a severity translates into the supply-chain health score. The score is
#: a weighted count, not a measurement: it says "several strained links were
#: reported recently", which is what the indicator is for.
_SUPPLY_WEIGHTS: dict[SupplyChainStatus, float] = {
    SupplyChainStatus.HEALTHY: 0.0,
    SupplyChainStatus.WATCH: 0.3,
    SupplyChainStatus.STRAINED: 0.7,
    SupplyChainStatus.DISRUPTED: 1.0,
    SupplyChainStatus.UNKNOWN: 0.0,
}


def window_start(window: str) -> datetime | None:
    """The oldest `analysed_at` a window admits, or None for all time."""
    days = WINDOW_DAYS.get(window, WINDOW_DAYS[DEFAULT_WINDOW])
    if days is None:
        return None
    return datetime.now(UTC) - timedelta(days=days)


def _scoped(business_id: uuid.UUID, window: str) -> Select[EventImpact]:
    """Every impact for this business inside the window.

    Scoped on `business_id` in the query rather than filtered afterwards:
    this is tenant-isolated data and the isolation belongs in the predicate.
    """
    statement = select(EventImpact).where(EventImpact.business_id == business_id)
    start = window_start(window)
    if start is not None:
        statement = statement.where(EventImpact.analysed_at >= start)
    return statement


@dataclass(frozen=True, slots=True)
class MoneyTotal:
    """A PKR total and an honest account of what it leaves out."""

    amount: float | None = None
    low: float | None = None
    high: float | None = None
    priced_events: int = 0
    unpriced_events: int = 0

    @property
    def complete(self) -> bool:
        """True when every event in the window carried a money figure."""
        return self.priced_events > 0 and self.unpriced_events == 0


@dataclass(slots=True)
class ImpactSummary:
    """Everything the dashboard header needs, from stored rows only."""

    window: str
    has_data: bool = False
    events: int = 0

    positive_events: int = 0
    negative_events: int = 0
    neutral_events: int = 0

    gains: MoneyTotal = field(default_factory=MoneyTotal)
    losses: MoneyTotal = field(default_factory=MoneyTotal)
    net: MoneyTotal = field(default_factory=MoneyTotal)

    #: Average of the per-event revenue percentages. Averaged, not summed:
    #: two events each estimated at -2% do not make a -4% business.
    average_revenue_pct: float | None = None
    worst_revenue_pct: float | None = None
    best_revenue_pct: float | None = None

    average_confidence: float | None = None
    severity_counts: dict[str, int] = field(default_factory=dict)
    horizon_counts: dict[str, int] = field(default_factory=dict)

    supply_status: SupplyChainStatus = SupplyChainStatus.UNKNOWN
    supply_score: float | None = None
    supply_links_affected: int = 0
    max_delivery_delay_days: float | None = None

    #: Set when no event in the window had a turnover to price against, which
    #: the UI turns into "Insufficient data" rather than a zero.
    money_unavailable_reason: str | None = None


def _money_total(values: list[tuple[float | None, float | None, float | None]]) -> MoneyTotal:
    priced = [row for row in values if row[0] is not None]
    if not priced:
        return MoneyTotal(priced_events=0, unpriced_events=len(values))

    def _sum(index: int) -> float | None:
        parts = [value for row in priced if (value := row[index]) is not None]
        return float(sum(parts)) if parts else None

    return MoneyTotal(
        amount=_sum(0),
        low=_sum(1),
        high=_sum(2),
        priced_events=len(priced),
        unpriced_events=len(values) - len(priced),
    )


def summarise(
    session: Session, business_id: uuid.UUID, window: str = DEFAULT_WINDOW
) -> ImpactSummary:
    """Roll the window's stored impacts up into the dashboard header."""
    impacts = list(
        session.scalars(
            _scoped(business_id, window)
            .options(selectinload(EventImpact.supply_links))
            .order_by(EventImpact.analysed_at.desc())
        )
    )
    summary = ImpactSummary(window=window, events=len(impacts))
    if not impacts:
        return summary

    summary.has_data = True

    for impact in impacts:
        if impact.direction is EventDirection.POSITIVE:
            summary.positive_events += 1
        elif impact.direction is EventDirection.NEGATIVE:
            summary.negative_events += 1
        else:
            summary.neutral_events += 1

        key = impact.severity.value
        summary.severity_counts[key] = summary.severity_counts.get(key, 0) + 1
        horizon = impact.horizon.value
        summary.horizon_counts[horizon] = summary.horizon_counts.get(horizon, 0) + 1

    def _amounts(rows: list[EventImpact]) -> list[tuple[float | None, float | None, float | None]]:
        return [
            (
                float(row.revenue_amount_pkr) if row.revenue_amount_pkr is not None else None,
                float(row.revenue_amount_low_pkr)
                if row.revenue_amount_low_pkr is not None
                else None,
                float(row.revenue_amount_high_pkr)
                if row.revenue_amount_high_pkr is not None
                else None,
            )
            for row in rows
        ]

    gains = [row for row in impacts if (row.revenue_amount_pkr or 0) > 0]
    losses = [row for row in impacts if (row.revenue_amount_pkr or 0) < 0]
    summary.gains = _money_total(_amounts(gains)) if gains else MoneyTotal()
    summary.losses = _money_total(_amounts(losses)) if losses else MoneyTotal()
    summary.net = _money_total(_amounts(impacts))

    if all(row.estimate_basis is not EstimateBasis.OWNER_REVENUE for row in impacts):
        summary.money_unavailable_reason = (
            "No annual turnover is on file, so these events are shown as percentages "
            "only. Add a revenue range in your profile to see rupee estimates."
        )

    percentages = [row.revenue_pct for row in impacts if row.revenue_pct is not None]
    if percentages:
        summary.average_revenue_pct = sum(percentages) / len(percentages)
        summary.worst_revenue_pct = min(percentages)
        summary.best_revenue_pct = max(percentages)

    confidences = [row.confidence for row in impacts if row.confidence is not None]
    if confidences:
        summary.average_confidence = sum(confidences) / len(confidences)

    summary.supply_score, summary.supply_status = _supply_health(impacts)
    summary.supply_links_affected = sum(len(row.supply_links) for row in impacts)
    delays = [row.delivery_delay_days for row in impacts if row.delivery_delay_days is not None]
    if delays:
        summary.max_delivery_delay_days = max(delays)

    return summary


def _supply_health(impacts: list[EventImpact]) -> tuple[float | None, SupplyChainStatus]:
    """A 0-100 health score and the band it falls in.

    100 is "nothing reported against it in this window", which is not the
    same as proven healthy -- and is why the status is `UNKNOWN` rather than
    `HEALTHY` when no event said anything about supply at all.
    """
    rated = [row for row in impacts if row.supply_status is not SupplyChainStatus.UNKNOWN]
    if not rated:
        return None, SupplyChainStatus.UNKNOWN

    # Recent and severe events weigh more. The weight is the status weight
    # scaled by confidence, so a tentative "disrupted" does not outrank a
    # confident "watch".
    weighted = sum(_SUPPLY_WEIGHTS[row.supply_status] * max(0.1, row.confidence) for row in rated)
    denominator = sum(max(0.1, row.confidence) for row in rated)
    strain = weighted / denominator if denominator else 0.0
    score = round(max(0.0, min(100.0, 100.0 * (1.0 - strain))), 1)

    if score >= 80:
        status = SupplyChainStatus.HEALTHY
    elif score >= 55:
        status = SupplyChainStatus.WATCH
    elif score >= 30:
        status = SupplyChainStatus.STRAINED
    else:
        status = SupplyChainStatus.DISRUPTED
    return score, status


def affected_supply_links(
    session: Session, business_id: uuid.UUID, window: str = DEFAULT_WINDOW, *, limit: int = 40
) -> list[tuple[SupplyLink, EventImpact]]:
    """Supply links reported in the window, worst first.

    Ordered by the size of the reported change so the reader meets the
    material that moved most, not the one whose supplier is alphabetically
    first.
    """
    statement = (
        select(SupplyLink, EventImpact)
        .join(EventImpact, SupplyLink.impact_id == EventImpact.id)
        .where(EventImpact.business_id == business_id)
    )
    start = window_start(window)
    if start is not None:
        statement = statement.where(EventImpact.analysed_at >= start)
    rows = list(session.execute(statement.limit(limit * 3)).all())
    rows.sort(
        key=lambda pair: (
            abs(pair[0].change_pct or 0.0),
            pair[0].delay_days or 0.0,
        ),
        reverse=True,
    )
    return [(link, impact) for link, impact in rows[:limit]]


def top_events(
    session: Session,
    business_id: uuid.UUID,
    window: str = DEFAULT_WINDOW,
    *,
    limit: int = 20,
    direction: EventDirection | None = None,
) -> list[tuple[EventImpact, IntelligenceFinding]]:
    """Event-by-event reports, largest absolute revenue effect first.

    Ranked by percentage rather than by rupees: a business with no turnover
    on file has no rupee figures at all, and it would otherwise see its list
    ordered arbitrarily.
    """
    statement = (
        select(EventImpact, IntelligenceFinding)
        .join(IntelligenceFinding, EventImpact.finding_id == IntelligenceFinding.id)
        .where(EventImpact.business_id == business_id)
        .options(selectinload(EventImpact.supply_links))
    )
    start = window_start(window)
    if start is not None:
        statement = statement.where(EventImpact.analysed_at >= start)
    if direction is not None:
        statement = statement.where(EventImpact.direction == direction)

    rows = list(session.execute(statement.limit(200)).all())
    rows.sort(
        key=lambda pair: (
            abs(pair[0].revenue_pct or 0.0),
            _SEVERITY_ORDER.get(pair[0].severity, 0),
        ),
        reverse=True,
    )
    return [(impact, finding) for impact, finding in rows[:limit]]


_SEVERITY_ORDER: dict[ImpactLevel, int] = {
    ImpactLevel.LOW: 1,
    ImpactLevel.MEDIUM: 2,
    ImpactLevel.HIGH: 3,
    ImpactLevel.CRITICAL: 4,
}


def coverage(session: Session, business_id: uuid.UUID) -> dict[str, Any]:
    """How much of what is known has actually been estimated.

    Shown on the dashboard so a thin set of impacts reads as "most events are
    still unanalysed" rather than as "little is happening".
    """
    findings = (
        session.scalar(
            select(func.count(IntelligenceFinding.id)).where(
                IntelligenceFinding.business_id == business_id,
                IntelligenceFinding.dismissed_at.is_(None),
            )
        )
        or 0
    )
    analysed = (
        session.scalar(
            select(func.count(EventImpact.id)).where(EventImpact.business_id == business_id)
        )
        or 0
    )
    return {
        "findings": int(findings),
        "analysed": int(analysed),
        "pending": max(0, int(findings) - int(analysed)),
    }


__all__ = [
    "DEFAULT_WINDOW",
    "WINDOW_DAYS",
    "ImpactSummary",
    "MoneyTotal",
    "affected_supply_links",
    "coverage",
    "summarise",
    "top_events",
    "window_start",
]
