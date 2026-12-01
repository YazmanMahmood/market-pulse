"""Time series for the charts, assembled from rows that were actually observed.

Nothing here is interpolated, smoothed or back-filled. A day with no
observation produces no point, which is why `TimeSeriesChart` on the frontend
plots against real elapsed time and breaks the line on a gap: a chart that
joins two readings a month apart with a straight line is asserting
twenty-nine measurements nobody took.

Four kinds of series, and the difference between them is the whole point of
the "historical vs predicted" chart:

* `commodity_series` and `price_movement_series` are **observed**. They come
  from `material_prices`, each row of which carries a source URL and a
  collection timestamp.
* `event_series` is **observed**: a count of events by day and direction,
  from findings the pipeline stored.
* `projection_series` and `cumulative_estimate_series` are **estimated**.
  They lay the stored impacts out over their horizon, and along the order
  they were made. They are returned under their own keys, never concatenated
  onto an observed series, so the frontend cannot accidentally draw the two
  as one line.
* `realised_vs_projected` is **both, side by side and labelled** -- the one
  place the two legitimately share an axis, because comparing them is the
  point. It is built from scored forecasts (see `accuracy`), so each pair of
  points is one prediction and the observation that settled it.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.catalog.loader import get_category
from app.db.models.ai import IntelligenceFinding
from app.db.models.business import Business
from app.db.models.enums import HORIZON_DAYS, EstimateBasis, EventDirection
from app.db.models.impact import EventImpact
from app.db.models.materials import MaterialPrice, MaterialProduct
from app.impact import accuracy
from app.impact.aggregate import DEFAULT_WINDOW, WINDOW_DAYS, window_start

#: Series longer than this are thinned before they are sent: a year of daily
#: points is more than a 900px chart can show, and the wire payload matters
#: more than the invisible detail.
MAX_POINTS = 400


@dataclass(slots=True)
class Point:
    at: str
    value: float | None


@dataclass(slots=True)
class Series:
    key: str
    label: str
    points: list[Point] = field(default_factory=list)
    unit: str | None = None
    #: "observed" or "estimated". The frontend styles estimated series
    #: differently and labels them, so this is not decoration.
    kind: str = "observed"
    #: Where the numbers came from, for the citation line under the chart.
    source: str | None = None


def _window_days(window: str) -> int:
    days = WINDOW_DAYS.get(window, WINDOW_DAYS[DEFAULT_WINDOW])
    return days if days is not None else 365 * 3


def _thin(points: list[Point], limit: int = MAX_POINTS) -> list[Point]:
    """Drop every nth point when a series is longer than a chart can show.

    First and last are always kept, so the range the reader sees on the axis
    is the range the data actually covers.
    """
    if len(points) <= limit:
        return points
    step = len(points) / limit
    kept = [points[int(index * step)] for index in range(limit)]
    if kept[-1] is not points[-1]:
        kept[-1] = points[-1]
    return kept


def _business_price_categories(business: Business) -> list[str]:
    """Which price categories this business's industry covers.

    Same resolution as the prices API: from the catalog, so an industry with
    no collectors yet yields an empty list -- and an empty list means no
    series rather than somebody else's commodities.
    """
    if business.category_key == "unmapped":
        return []
    try:
        return list(get_category(business.category_key).price_categories)
    except (KeyError, LookupError, ValueError):
        return []


def _price_query(categories: list[str], since: datetime | None) -> Select[MaterialPrice]:
    statement = (
        select(MaterialPrice)
        .join(MaterialProduct, MaterialPrice.product_id == MaterialProduct.id)
        .where(MaterialProduct.category.in_(categories))
    )
    if since is not None:
        statement = statement.where(MaterialPrice.collected_at >= since)
    return statement.order_by(MaterialPrice.collected_at)


def commodity_series(
    session: Session,
    business: Business,
    window: str = DEFAULT_WINDOW,
    *,
    max_series: int = 5,
) -> list[Series]:
    """Observed price movements for the commodities this industry buys.

    One series per product, the most-observed products first: a product with
    three readings in a year draws a line that looks like a trend and is not.
    """
    categories = _business_price_categories(business)
    if not categories:
        return []

    since = window_start(window)
    rows = list(session.scalars(_price_query(categories, since)))
    if not rows:
        return []

    by_product: dict[uuid.UUID, list[MaterialPrice]] = defaultdict(list)
    for row in rows:
        by_product[row.product_id].append(row)

    # Rank by how much was actually observed, then take the busiest few.
    ranked = sorted(by_product.items(), key=lambda pair: len(pair[1]), reverse=True)
    products = {
        product.id: product
        for product in session.scalars(
            select(MaterialProduct).where(
                MaterialProduct.id.in_([product_id for product_id, _ in ranked[:max_series]])
            )
        )
    }

    series: list[Series] = []
    for product_id, observations in ranked[:max_series]:
        product = products.get(product_id)
        if product is None or len(observations) < 2:
            # A single reading is a fact, not a series. It belongs on the
            # prices table, which shows it with its date, not on a chart.
            continue
        label = product.name if not product.brand else f"{product.name} ({product.brand})"
        series.append(
            Series(
                key=str(product_id),
                label=f"{label} - {product.city}",
                unit=product.unit,
                kind="observed",
                source=observations[-1].source_name,
                points=_thin(
                    [
                        Point(at=row.collected_at.isoformat(), value=float(row.price))
                        for row in observations
                    ]
                ),
            )
        )
    return series


def event_series(
    session: Session, business_id: uuid.UUID, window: str = DEFAULT_WINDOW
) -> list[Series]:
    """Positive and negative events per day, counted from stored findings.

    Days with no event are emitted as zero rather than omitted: for a count,
    "none that day" is a real observation, which is not true of a price.
    """
    days = _window_days(window)
    start = (datetime.now(UTC) - timedelta(days=days)).date()

    rows = list(
        session.execute(
            select(IntelligenceFinding.created_at, EventImpact.direction)
            .join(EventImpact, EventImpact.finding_id == IntelligenceFinding.id)
            .where(
                EventImpact.business_id == business_id,
                EventImpact.analysed_at >= datetime.now(UTC) - timedelta(days=days),
            )
        ).all()
    )
    if not rows:
        return []

    positive: dict[date, int] = defaultdict(int)
    negative: dict[date, int] = defaultdict(int)
    for created_at, direction in rows:
        day = created_at.date() if isinstance(created_at, datetime) else created_at
        if direction is EventDirection.POSITIVE:
            positive[day] += 1
        elif direction is EventDirection.NEGATIVE:
            negative[day] += 1

    span = [start + timedelta(days=offset) for offset in range(days + 1)]
    return [
        Series(
            key="positive",
            label="Positive events",
            kind="observed",
            source="Analysed findings",
            points=_thin([Point(at=day.isoformat(), value=positive.get(day, 0)) for day in span]),
        ),
        Series(
            key="negative",
            label="Negative events",
            kind="observed",
            source="Analysed findings",
            points=_thin([Point(at=day.isoformat(), value=negative.get(day, 0)) for day in span]),
        ),
    ]


def projection_series(
    session: Session, business_id: uuid.UUID, window: str = DEFAULT_WINDOW
) -> list[Series]:
    """The cumulative estimated revenue effect, forward from today.

    Each impact contributes its percentage spread evenly across its horizon,
    starting from the day it was analysed. Spreading rather than applying it
    all on day one is itself an assumption, and a conservative one: it is why
    the series is labelled an estimate and carries the scenario band.

    Three lines come back -- worst, most likely and best -- built from the
    stored scenarios where the model gave them and from the percentage band
    where it did not. They are percentages, not rupees, because the chart has
    to work for a business with no turnover on file.
    """
    impacts = list(
        session.scalars(
            select(EventImpact).where(
                EventImpact.business_id == business_id,
                EventImpact.analysed_at
                >= (window_start(window) or datetime.min.replace(tzinfo=UTC)),
            )
        )
    )
    if not impacts:
        return []

    horizon_days = max(
        (HORIZON_DAYS.get(impact.horizon.value, 30) for impact in impacts),
        default=30,
    )
    today = datetime.now(UTC).date()
    span = [today + timedelta(days=offset) for offset in range(horizon_days + 1)]

    def _scenario_pct(impact: EventImpact, name: str) -> float | None:
        for entry in impact.scenarios or []:
            if isinstance(entry, dict) and entry.get("name") == name:
                value = entry.get("revenue_pct")
                if isinstance(value, int | float):
                    return float(value)
        return None

    def _build(key: str, label: str, pick: Callable[[EventImpact], float | None]) -> Series:
        daily: dict[date, float] = defaultdict(float)
        for impact in impacts:
            pct = pick(impact)
            if pct is None:
                continue
            # Spread the effect evenly across the horizon rather than
            # applying it on day one. Day zero stays at zero so every line
            # starts from today's actual position, which is no change yet.
            length = max(1, HORIZON_DAYS.get(impact.horizon.value, 30))
            per_day = pct / length
            for offset in range(1, length + 1):
                daily[today + timedelta(days=offset)] += per_day
        running = 0.0
        points: list[Point] = []
        for day in span:
            running += daily.get(day, 0.0)
            points.append(Point(at=day.isoformat(), value=round(running, 3)))
        return Series(
            key=key,
            label=label,
            unit="%",
            kind="estimated",
            source="AI estimate from analysed events",
            points=_thin(points),
        )

    return [
        _build(
            "worst",
            "Worst case",
            lambda impact: (
                _scenario_pct(impact, "worst")
                if _scenario_pct(impact, "worst") is not None
                else impact.revenue_pct_low
            ),
        ),
        _build(
            "most_likely",
            "Most likely",
            lambda impact: (
                _scenario_pct(impact, "most_likely")
                if _scenario_pct(impact, "most_likely") is not None
                else impact.revenue_pct
            ),
        ),
        _build(
            "best",
            "Best case",
            lambda impact: (
                _scenario_pct(impact, "best")
                if _scenario_pct(impact, "best") is not None
                else impact.revenue_pct_high
            ),
        ),
    ]


def cumulative_estimate_series(
    session: Session, business_id: uuid.UUID, window: str = DEFAULT_WINDOW
) -> list[Series]:
    """The running total of estimated revenue effect, in the order estimated.

    A history of the forecasts themselves, not of outcomes: each impact adds
    its revenue percentage at the moment it was analysed. It answers "how has
    the outlook moved this quarter", and it is labelled an estimate
    throughout because every point in it is one.
    """
    impacts = list(
        session.scalars(
            select(EventImpact)
            .where(
                EventImpact.business_id == business_id,
                EventImpact.analysed_at
                >= (window_start(window) or datetime.min.replace(tzinfo=UTC)),
            )
            .order_by(EventImpact.analysed_at)
        )
    )
    if not impacts:
        return []

    running = 0.0
    estimated: list[Point] = []
    for impact in impacts:
        if impact.revenue_pct is None:
            continue
        running += impact.revenue_pct
        estimated.append(Point(at=impact.analysed_at.isoformat(), value=round(running, 3)))

    if not estimated:
        return []

    return [
        Series(
            key="estimated",
            label="Cumulative estimated revenue effect",
            unit="%",
            kind="estimated",
            source="AI estimates, in the order they were made",
            points=_thin(estimated),
        )
    ]


def realised_vs_projected(
    session: Session, business_id: uuid.UUID, window: str = DEFAULT_WINDOW
) -> list[Series]:
    """What was forecast, against what was actually collected afterwards.

    The honest "historical vs predicted" chart, and the only one this product
    can draw. Both lines are input-price moves on the same materials: the
    forecast line is what the estimates said each named input would do, and
    the observed line is what `material_prices` recorded once the forecast
    came due. One point per scored forecast, in resolution order.

    Revenue is deliberately absent. Nobody reports a business's actual
    turnover to us, so a "realised revenue" line could only be modelled --
    and a modelled outcome plotted against a modelled forecast would compare
    the product to itself while looking like evidence.

    Nothing scored yet means no series at all, so the chart shows its empty
    state rather than a single line implying a comparison that was not made.
    """
    pairs = accuracy.predicted_vs_observed(session, business_id, window)
    if not pairs:
        return []

    predicted_points: list[Point] = []
    observed_points: list[Point] = []
    predicted_running = observed_running = 0.0
    for check, predicted, observed in pairs:
        at = (check.resolved_at or check.due_at).isoformat()
        predicted_running += predicted
        observed_running += observed
        predicted_points.append(Point(at=at, value=round(predicted_running, 3)))
        observed_points.append(Point(at=at, value=round(observed_running, 3)))

    return [
        Series(
            key="predicted",
            label="Forecast input-price move (cumulative)",
            unit="%",
            kind="estimated",
            source="AI estimates, scored once their horizon elapsed",
            points=_thin(predicted_points),
        ),
        Series(
            key="observed",
            label="Actual input-price move (cumulative)",
            unit="%",
            kind="observed",
            source="Collected price observations",
            points=_thin(observed_points),
        ),
    ]


def money_available(session: Session, business_id: uuid.UUID) -> bool:
    """Whether any stored impact for this business has a rupee figure.

    Drives the dashboard's choice between money tiles and percentage tiles,
    rather than each tile deciding for itself and disagreeing.
    """
    found = session.scalar(
        select(EventImpact.id)
        .where(
            EventImpact.business_id == business_id,
            EventImpact.estimate_basis == EstimateBasis.OWNER_REVENUE,
        )
        .limit(1)
    )
    return found is not None


__all__ = [
    "MAX_POINTS",
    "Point",
    "Series",
    "commodity_series",
    "cumulative_estimate_series",
    "event_series",
    "money_available",
    "projection_series",
    "realised_vs_projected",
]
