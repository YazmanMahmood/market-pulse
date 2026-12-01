"""Scoring forecasts against what was later collected.

A dashboard that only ever shows its own predictions is unfalsifiable. This
module is the other half: it writes down what was predicted, waits for the
horizon to elapse, and then compares the prediction to an observation nobody
involved in making it could influence.

What is checkable, and what is not
----------------------------------
Only a claim this product can independently verify is scored. That is a
narrow set, deliberately:

* **Material price moves are checkable.** When an estimate says a named
  input will move by a percentage, `material_prices` is an append-only
  series of that input's price, each row carrying a source URL and a
  collection timestamp. The prediction is scored against the same series it
  was made from.
* **Revenue effects are not.** Nobody reports a business's actual turnover
  to us. Asking the owner to grade the forecast would turn the accuracy
  figure into a satisfaction survey, and inferring it from the events we
  already used to make the prediction would be circular. So the revenue
  percentages are shown with their uncertainty and never scored.

Reporting a hit rate over the narrow set while being explicit that it covers
the narrow set is honest. Reporting one over everything by quietly grading
the unverifiable parts would not be.

How a check is resolved
-----------------------
`record_checks` writes a pending row at estimate time, pinned to the last
price observed *before* the estimate -- the baseline the forecast was made
against. `resolve_due_checks` later finds the first observation collected
after `due_at` and computes the move from that baseline. The error is stored,
not recomputed on read, so a resolved check is a permanent record of a
judgement made at a point in time and cannot drift as new prices arrive.

A prediction whose material was never observed again becomes `UNVERIFIABLE`
once the grace period passes. It is counted and shown, never deleted: "we
could not check this one" is a fact about the forecast's quality, and
dropping those rows would flatter every number on this page.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.catalog.loader import get_category
from app.db.models.business import Business
from app.db.models.enums import HORIZON_DAYS, ForecastCheckStatus, ImpactHorizon
from app.db.models.impact import EventImpact, ForecastCheck
from app.db.models.materials import MaterialPrice, MaterialProduct
from app.impact.aggregate import DEFAULT_WINDOW, window_start
from app.text.normalize import normalise_text

logger = logging.getLogger(__name__)

#: The metric a stored check scores. One today; the column exists so a
#: second checkable quantity does not need a new table.
METRIC_MATERIAL_PRICE = "material_price_pct"

#: How long after `due_at` a check keeps waiting for an observation before it
#: is written off as unverifiable. Price sources republish on their own
#: cadence and a week of slack avoids writing off a forecast because a
#: weekly page had not refreshed yet.
GRACE_DAYS = 14

#: A prediction is only scored against a baseline price collected within this
#: many days before the estimate. An older one is not the price the forecast
#: was made against, and diffing against it would attribute months of drift
#: to a single event.
MAX_BASELINE_AGE_DAYS = 120

#: Below this the match is noise: a two-character material name matches half
#: the catalog.
MIN_SUBJECT_CHARS = 3

#: Shown verbatim beside every accuracy figure. The hit rate covers
#: input-price forecasts only, and letting a reader take it for the accuracy
#: of the revenue estimates would overstate what was actually measured.
SCOPE_NOTE = (
    "Accuracy is measured on forecast input-price moves, which are the "
    "predictions that can be checked against independently collected prices. "
    "Revenue and profit estimates are not scored, because no actual figures "
    "are collected for them."
)


def _as_utc(value: datetime) -> datetime:
    """Read a stored timestamp back as an aware UTC one.

    PostgreSQL hands these back with a timezone; SQLite, which backs the
    local development database and the test suite, does not. Comparing the
    two kinds raises, so every stored timestamp is normalised on the way in
    rather than each comparison guarding for itself. Naive values are UTC by
    construction -- everything written here is `datetime.now(UTC)`.
    """
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


# ---------------------------------------------------------------------------
# Recording
# ---------------------------------------------------------------------------


def _price_categories(business: Business) -> list[str]:
    """The price categories this business's industry actually tracks.

    Resolved from the catalog, exactly as the prices API and the chart series
    do. An industry with no price collectors yields an empty list -- which
    means no checks, rather than checks against somebody else's commodities.
    """
    if business.category_key == "unmapped":
        return []
    try:
        return list(get_category(business.category_key).price_categories)
    except (KeyError, LookupError, ValueError):
        return []


def _matches(subject: str, product: MaterialProduct) -> bool:
    """Is this catalog product the thing the estimate named?

    Token containment against the product's own words, the same test the
    service applies to supply-link names. "Diesel" matches "Diesel (HSD)";
    "cement" does not match "Cement Bag Lucky" only by the word "bag".
    """
    tokens = [token for token in normalise_text(subject).split() if len(token) > 2]
    if not tokens:
        return False
    haystack = normalise_text(
        " ".join(part for part in (product.name, product.brand, product.specification) if part)
    )
    return all(token in haystack for token in tokens)


def _baseline_for(
    session: Session, product_id: uuid.UUID, before: datetime
) -> MaterialPrice | None:
    """The last observation of this product before the estimate was made.

    This is the price the forecast was implicitly made against, so it is what
    the later move is measured from. Nothing collected after `before` is
    eligible: using a later reading would score the prediction against a
    baseline that did not exist when it was made.
    """
    cutoff = before - timedelta(days=MAX_BASELINE_AGE_DAYS)
    return session.scalar(
        select(MaterialPrice)
        .where(
            MaterialPrice.product_id == product_id,
            MaterialPrice.collected_at <= before,
            MaterialPrice.collected_at >= cutoff,
        )
        .order_by(MaterialPrice.collected_at.desc())
        .limit(1)
    )


def _candidate_products(session: Session, categories: list[str]) -> list[MaterialProduct]:
    if not categories:
        return []
    return list(
        session.scalars(select(MaterialProduct).where(MaterialProduct.category.in_(categories)))
    )


def record_checks(session: Session, business: Business, impact: EventImpact) -> int:
    """Write a pending check for each of this estimate's checkable claims.

    Called at estimate time. A supply link is checkable when it carries a
    signed percentage, names a product in one of the industry's price
    categories, and that product has a recent observation to measure from.
    Links failing any of those are simply not scored -- recording a check
    with no baseline would create a row that can only ever go unverifiable.

    Returns how many checks were written.
    """
    categories = _price_categories(business)
    if not categories:
        return 0

    links = [
        link
        for link in impact.supply_links
        if link.change_pct is not None and len(link.name.strip()) >= MIN_SUBJECT_CHARS
    ]
    if not links:
        return 0

    products = _candidate_products(session, categories)
    if not products:
        return 0

    predicted_at = _as_utc(impact.analysed_at or datetime.now(UTC))
    horizon = (
        impact.horizon if isinstance(impact.horizon, ImpactHorizon) else ImpactHorizon.SHORT_TERM
    )
    due_at = predicted_at + timedelta(days=HORIZON_DAYS.get(horizon.value, 30))

    written = 0
    for link in links:
        product = next((item for item in products if _matches(link.name, item)), None)
        if product is None:
            continue
        baseline = _baseline_for(session, product.id, predicted_at)
        if baseline is None:
            # Nothing recent to measure the move from. The claim stands in
            # the UI as an estimate; it just cannot be scored.
            continue

        # Look the claim up by what it is about, not by the link row that
        # expressed it: `_write_impact` deletes and recreates every link on
        # a re-analysis, so a link-keyed lookup would miss the check already
        # tracking this material and file a duplicate beside it.
        existing = session.scalar(
            select(ForecastCheck).where(
                ForecastCheck.impact_id == impact.id,
                ForecastCheck.product_id == product.id,
                ForecastCheck.metric == METRIC_MATERIAL_PRICE,
            )
        )
        check = existing or ForecastCheck(
            business_id=business.id,
            impact_id=impact.id,
            metric=METRIC_MATERIAL_PRICE,
        )
        # A resolved check is a record of a judgement already scored. Leave
        # it alone: overwriting it on a re-analysis would let a later,
        # better-informed estimate quietly replace a forecast that was
        # already marked wrong.
        if existing is not None and existing.status is ForecastCheckStatus.RESOLVED:
            continue

        # Re-point at the live link row so the UI can still get from a
        # pending check back to the estimate text that made the claim.
        check.supply_link_id = link.id
        check.product_id = product.id
        check.subject = link.name.strip()[:200]
        check.predicted_pct = float(link.change_pct) if link.change_pct is not None else 0.0
        check.predicted_at = predicted_at
        check.horizon = horizon
        check.due_at = due_at
        check.baseline_price = float(baseline.price)
        check.baseline_observed_at = baseline.collected_at
        check.status = ForecastCheckStatus.PENDING
        check.note = f"Measured against {baseline.source_name}"[:300]

        if existing is None:
            session.add(check)
        written += 1

    if written:
        session.flush()
    return written


# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------


def _first_observation_after(
    session: Session, product_id: uuid.UUID, after: datetime
) -> MaterialPrice | None:
    """The first price collected once the prediction came due."""
    return session.scalar(
        select(MaterialPrice)
        .where(MaterialPrice.product_id == product_id, MaterialPrice.collected_at >= after)
        .order_by(MaterialPrice.collected_at)
        .limit(1)
    )


def _due_checks(business_id: uuid.UUID | None, now: datetime) -> Select[ForecastCheck]:
    statement = select(ForecastCheck).where(
        ForecastCheck.status == ForecastCheckStatus.PENDING,
        ForecastCheck.due_at <= now,
    )
    if business_id is not None:
        statement = statement.where(ForecastCheck.business_id == business_id)
    return statement.order_by(ForecastCheck.due_at)


@dataclass(frozen=True, slots=True)
class ResolveResult:
    checked: int = 0
    resolved: int = 0
    unverifiable: int = 0
    still_waiting: int = 0

    def summary(self) -> str:
        return (
            f"{self.resolved} resolved, {self.unverifiable} unverifiable, "
            f"{self.still_waiting} still waiting of {self.checked} due"
        )


def resolve_due_checks(
    session: Session,
    *,
    business_id: uuid.UUID | None = None,
    now: datetime | None = None,
    limit: int = 500,
) -> ResolveResult:
    """Score every prediction whose horizon has elapsed.

    Deterministic and free: it reads collected price rows and does
    arithmetic. There is no model call here, which is what makes it safe to
    run on a schedule and safe to re-run -- a resolved check is never
    rescored, so the result does not drift with later prices.
    """
    now = now or datetime.now(UTC)
    checks = list(session.scalars(_due_checks(business_id, now).limit(limit)))
    if not checks:
        return ResolveResult()

    resolved = unverifiable = waiting = 0
    for check in checks:
        if check.product_id is None or check.baseline_price is None:
            check.status = ForecastCheckStatus.UNVERIFIABLE
            check.resolved_at = now
            check.note = "The material this referred to is no longer tracked."
            unverifiable += 1
            continue

        due_at = _as_utc(check.due_at)
        observation = _first_observation_after(session, check.product_id, due_at)
        if observation is None:
            if now >= due_at + timedelta(days=GRACE_DAYS):
                check.status = ForecastCheckStatus.UNVERIFIABLE
                check.resolved_at = now
                check.note = (
                    "No price was collected for this input after the forecast came due, "
                    "so it could not be checked."
                )
                unverifiable += 1
            else:
                waiting += 1
            continue

        baseline = float(check.baseline_price)
        if baseline == 0:
            check.status = ForecastCheckStatus.UNVERIFIABLE
            check.resolved_at = now
            check.note = "The baseline price was zero, so a percentage move is undefined."
            unverifiable += 1
            continue

        observed_price = float(observation.price)
        observed_pct = (observed_price - baseline) / baseline * 100.0

        check.observed_price = observed_price
        check.observed_pct = round(observed_pct, 4)
        check.observed_at = observation.collected_at
        check.absolute_error = round(abs(check.predicted_pct - observed_pct), 4)
        # "Called the direction" means both moved the same way. A prediction
        # of no change is scored as correct only when the observation also
        # rounded to no change, which the sign comparison gives for free.
        check.direction_correct = _same_direction(check.predicted_pct, observed_pct)
        check.status = ForecastCheckStatus.RESOLVED
        check.resolved_at = now
        check.note = f"Checked against {observation.source_name}"[:300]
        resolved += 1

    session.flush()
    result = ResolveResult(
        checked=len(checks),
        resolved=resolved,
        unverifiable=unverifiable,
        still_waiting=waiting,
    )
    logger.info("impact accuracy: %s", result.summary())
    return result


#: Moves smaller than this are treated as "no change" when scoring direction.
#: Without a dead band, a 0.01% drift would count as a confident call.
FLAT_PCT = 0.5


def _same_direction(predicted: float, observed: float) -> bool:
    def sign(value: float) -> int:
        if value > FLAT_PCT:
            return 1
        if value < -FLAT_PCT:
            return -1
        return 0

    return sign(predicted) == sign(observed)


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class AccuracyReport:
    """How the forecasts have actually done, and over what.

    `scored` is the denominator for every rate here, and it counts only
    resolved checks. `pending` and `unverifiable` sit beside it so a hit rate
    computed over three checks cannot be read as a track record.
    """

    window: str
    #: False when nothing has been scored yet. The UI shows an explanation
    #: rather than a 0% hit rate, which would read as "always wrong".
    has_data: bool = False

    scored: int = 0
    pending: int = 0
    unverifiable: int = 0

    #: Mean |predicted - observed|, in percentage points.
    mean_absolute_error: float | None = None
    median_absolute_error: float | None = None
    #: Share of scored checks that called the direction right, 0..1.
    direction_hit_rate: float | None = None
    #: Mean signed error. Positive means the forecasts ran optimistic
    #: relative to what happened; a mean error near zero with a large
    #: absolute error means they were noisy rather than biased.
    mean_signed_error: float | None = None

    #: Error broken down by how far ahead the forecast looked.
    by_horizon: dict[str, dict[str, float | int]] = field(default_factory=dict)
    #: What the accuracy figure does and does not cover, shown verbatim.
    scope_note: str = SCOPE_NOTE


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _window_scoped(business_id: uuid.UUID, window: str) -> Select[ForecastCheck]:
    """Checks for this business, scoped by when the forecast was made.

    Scoped on `predicted_at` rather than `resolved_at`: the question the
    dashboard asks is "how good were the forecasts made in this period",
    and scoping by resolution date would move a forecast between windows
    depending on when a price page happened to refresh.
    """
    statement = select(ForecastCheck).where(ForecastCheck.business_id == business_id)
    start = window_start(window)
    if start is not None:
        statement = statement.where(ForecastCheck.predicted_at >= start)
    return statement


def accuracy_report(
    session: Session, business: Business, window: str = DEFAULT_WINDOW
) -> AccuracyReport:
    """Roll resolved checks up into a track record."""
    checks = list(session.scalars(_window_scoped(business.id, window)))
    report = AccuracyReport(window=window)
    if not checks:
        # Distinguish "nothing has been forecast yet" from "nothing this
        # industry forecasts can be checked". The second is a property of
        # which price collectors exist, not of the forecasts, and saying so
        # is the difference between an empty panel and a broken-looking one.
        if not _price_categories(business):
            report.scope_note = (
                "No input prices are collected for this industry yet, so there is "
                "nothing to score its forecasts against. Accuracy tracking starts "
                "once a price source covers one of its inputs."
            )
        return report

    report.pending = sum(1 for c in checks if c.status is ForecastCheckStatus.PENDING)
    report.unverifiable = sum(1 for c in checks if c.status is ForecastCheckStatus.UNVERIFIABLE)

    scored = [
        c
        for c in checks
        if c.status is ForecastCheckStatus.RESOLVED
        and c.absolute_error is not None
        and c.observed_pct is not None
    ]
    report.scored = len(scored)
    if not scored:
        # Predictions exist but none has come due. That is a real state and
        # not the same as having no forecasts, so the counts above are still
        # returned while `has_data` stays false.
        return report

    report.has_data = True
    errors = [float(c.absolute_error) for c in scored if c.absolute_error is not None]
    report.mean_absolute_error = round(sum(errors) / len(errors), 3)
    report.median_absolute_error = round(_median(errors) or 0.0, 3)
    signed = [
        float(c.predicted_pct) - float(c.observed_pct) for c in scored if c.observed_pct is not None
    ]
    report.mean_signed_error = round(sum(signed) / len(signed), 3)
    hits = sum(1 for c in scored if c.direction_correct)
    report.direction_hit_rate = round(hits / len(scored), 4)

    by_horizon: dict[str, list[float]] = {}
    for check in scored:
        key = check.horizon.value if hasattr(check.horizon, "value") else str(check.horizon)
        by_horizon.setdefault(key, []).append(float(check.absolute_error or 0.0))
    report.by_horizon = {
        key: {
            "scored": len(values),
            "mean_absolute_error": round(sum(values) / len(values), 3),
        }
        for key, values in sorted(by_horizon.items())
    }
    return report


def resolved_checks(
    session: Session, business_id: uuid.UUID, window: str = DEFAULT_WINDOW, *, limit: int = 50
) -> list[ForecastCheck]:
    """The individual scorecards, most recently resolved first."""
    return list(
        session.scalars(
            _window_scoped(business_id, window)
            .where(ForecastCheck.status == ForecastCheckStatus.RESOLVED)
            .order_by(ForecastCheck.resolved_at.desc())
            .limit(limit)
        )
    )


def predicted_vs_observed(
    session: Session, business_id: uuid.UUID, window: str = DEFAULT_WINDOW
) -> list[tuple[ForecastCheck, float, float]]:
    """(check, predicted, observed) for every scored forecast, oldest first.

    The data behind the "predicted against actual" chart. Returned as pairs
    rather than as two independent series so the two values for one forecast
    cannot drift apart in the caller.
    """
    checks = list(
        session.scalars(
            _window_scoped(business_id, window)
            .where(ForecastCheck.status == ForecastCheckStatus.RESOLVED)
            .order_by(ForecastCheck.resolved_at)
        )
    )
    return [
        (check, float(check.predicted_pct), float(check.observed_pct))
        for check in checks
        if check.observed_pct is not None
    ]


__all__ = [
    "GRACE_DAYS",
    "METRIC_MATERIAL_PRICE",
    "SCOPE_NOTE",
    "AccuracyReport",
    "ResolveResult",
    "accuracy_report",
    "predicted_vs_observed",
    "record_checks",
    "resolve_due_checks",
    "resolved_checks",
]
