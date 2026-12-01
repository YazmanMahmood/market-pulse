"""Wire shapes for the impact dashboard.

Every response here keeps the product's central distinction visible on the
wire, not only in the UI:

* `facts` on an event report holds what was collected -- the headline, the
  publisher, the URL, the date. `estimate` holds what was projected.
* Money fields are `float | None`, and a `null` is not a zero: it means
  there was no turnover to compute from, and `money_available` plus
  `money_unavailable_reason` say so in words the UI renders verbatim.
* `confidence`, the percentage band and the scenarios travel with every
  estimate, so a client cannot show a figure without its uncertainty.
* `analysed_at` is the timestamp of the estimate and `happened_on` is the
  event's own date. They are separate fields because they are separate
  facts, and collapsing them is how a week-old estimate looks fresh.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import Field

from app.schemas.common import ApiModel


class SeriesPointOut(ApiModel):
    at: str
    value: float | None = None


class SeriesOut(ApiModel):
    key: str
    label: str
    points: list[SeriesPointOut] = Field(default_factory=list)
    unit: str | None = None
    #: "observed" or "estimated". The client labels and styles the two
    #: differently; it is not decoration.
    kind: str = "observed"
    source: str | None = None


class MoneyTotalOut(ApiModel):
    """A PKR total, plus what it does not cover.

    `priced_events` and `unpriced_events` exist so a client can say "across
    4 of 7 events" rather than presenting a partial sum as a complete one.
    """

    amount: float | None = None
    low: float | None = None
    high: float | None = None
    priced_events: int = 0
    unpriced_events: int = 0
    complete: bool = False


class SupplyLinkOut(ApiModel):
    id: uuid.UUID
    kind: str
    name: str
    change_pct: float | None = None
    availability: str | None = None
    delay_days: float | None = None
    alternative: str | None = None
    note: str | None = None
    #: True when the figure came from a stored price observation rather than
    #: from the model, which the UI badges as observed.
    observed: bool = False


class ScenarioOut(ApiModel):
    name: str
    revenue_pct: float | None = None
    probability: float | None = None
    narrative: str | None = None


class EventFactsOut(ApiModel):
    """Collected. Copied from stored rows; nothing here was written by a model."""

    finding_id: uuid.UUID
    what_happened: str
    who_announced: str | None = None
    happened_on: date | None = None
    source_name: str
    source_url: str
    industry: str | None = None


class EventEstimateOut(ApiModel):
    """Projected. Every field here is an estimate and is labelled as one."""

    direction: str
    severity: str
    horizon: str
    duration_note: str | None = None

    revenue_pct: float | None = None
    revenue_pct_low: float | None = None
    revenue_pct_high: float | None = None
    profit_pct: float | None = None
    operating_cost_pct: float | None = None
    supply_chain_pct: float | None = None

    revenue_amount_pkr: float | None = None
    revenue_amount_low_pkr: float | None = None
    revenue_amount_high_pkr: float | None = None
    cost_amount_pkr: float | None = None
    #: "owner_revenue" | "no_revenue_baseline" | "model_only". A client must
    #: not render a money figure unless this is "owner_revenue".
    estimate_basis: str
    baseline_annual_revenue_pkr: float | None = None
    baseline_note: str | None = None

    supply_status: str
    delivery_delay_days: float | None = None
    supply_note: str | None = None

    scenarios: list[ScenarioOut] = Field(default_factory=list)
    reasoning: str
    assumptions: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    data_gaps: list[str] = Field(default_factory=list)
    confidence: float
    #: When the estimate was made. Not the event's date.
    analysed_at: datetime
    producer: str
    model: str | None = None


class EventImpactOut(ApiModel):
    id: uuid.UUID
    facts: EventFactsOut
    estimate: EventEstimateOut
    supply_links: list[SupplyLinkOut] = Field(default_factory=list)


class CoverageOut(ApiModel):
    """How much of what is known has been estimated."""

    findings: int = 0
    analysed: int = 0
    pending: int = 0


class ImpactSummaryOut(ApiModel):
    window: str
    #: False means no analysed events in this window. The client shows an
    #: empty state, never a row of zeros.
    has_data: bool = False
    events: int = 0

    positive_events: int = 0
    negative_events: int = 0
    neutral_events: int = 0

    gains: MoneyTotalOut = Field(default_factory=MoneyTotalOut)
    losses: MoneyTotalOut = Field(default_factory=MoneyTotalOut)
    net: MoneyTotalOut = Field(default_factory=MoneyTotalOut)
    money_available: bool = False
    money_unavailable_reason: str | None = None

    average_revenue_pct: float | None = None
    worst_revenue_pct: float | None = None
    best_revenue_pct: float | None = None
    average_confidence: float | None = None

    severity_counts: dict[str, int] = Field(default_factory=dict)
    horizon_counts: dict[str, int] = Field(default_factory=dict)

    supply_status: str = "unknown"
    supply_score: float | None = None
    supply_links_affected: int = 0
    max_delivery_delay_days: float | None = None

    coverage: CoverageOut = Field(default_factory=CoverageOut)


class ForecastCheckOut(ApiModel):
    """One scored forecast: what was predicted, and what was then collected.

    `predicted_pct` is an estimate and `observed_pct` is an observation, and
    they are deliberately adjacent here so a client cannot show one without
    the other. `source_note` names the price source the check was settled
    against, which is what makes the score auditable.
    """

    id: uuid.UUID
    subject: str
    metric: str
    status: str
    horizon: str

    predicted_pct: float
    observed_pct: float | None = None
    absolute_error: float | None = None
    direction_correct: bool | None = None

    baseline_price: float | None = None
    observed_price: float | None = None

    predicted_at: datetime
    due_at: datetime
    observed_at: datetime | None = None
    resolved_at: datetime | None = None
    source_note: str | None = None


class AccuracyOut(ApiModel):
    """The forecasting track record, and the limits of it.

    `has_data` false with a non-zero `pending` means forecasts exist but none
    has come due: a real state, and not the same as having no track record.
    A client must not render a 0% hit rate in that case.

    `scope_note` is shown verbatim. The hit rate covers input-price forecasts
    only -- the predictions that can be checked against independently
    collected data -- and presenting it as the accuracy of the revenue
    estimates would overstate what was measured.
    """

    window: str
    has_data: bool = False

    scored: int = 0
    pending: int = 0
    unverifiable: int = 0

    mean_absolute_error: float | None = None
    median_absolute_error: float | None = None
    direction_hit_rate: float | None = None
    mean_signed_error: float | None = None

    by_horizon: dict[str, dict[str, float]] = Field(default_factory=dict)
    scope_note: str
    checks: list[ForecastCheckOut] = Field(default_factory=list)


class ImpactChartsOut(ApiModel):
    """Chart data, with observed and estimated kept in separate buckets.

    Separate fields rather than one list with a flag, so a client cannot
    concatenate them into a single line by accident -- which would draw a
    forecast as though it had been measured.
    """

    commodities: list[SeriesOut] = Field(default_factory=list)
    events: list[SeriesOut] = Field(default_factory=list)
    projection: list[SeriesOut] = Field(default_factory=list)
    #: The running total of estimated effect, in the order estimated. All
    #: estimate; it is a history of the outlook, not of outcomes.
    cumulative_estimate: list[SeriesOut] = Field(default_factory=list)
    #: Forecast against collected outcome. The one chart where an observed
    #: and an estimated series legitimately share an axis, because comparing
    #: them is the point. Empty until a forecast has been scored.
    realised_vs_projected: list[SeriesOut] = Field(default_factory=list)


class ImpactDashboardOut(ApiModel):
    summary: ImpactSummaryOut
    accuracy: AccuracyOut
    charts: ImpactChartsOut
    events: list[EventImpactOut] = Field(default_factory=list)
    supply: list[SupplyLinkOut] = Field(default_factory=list)
    #: Present when the feature cannot run at all for this business -- no
    #: configuration, no model. The UI shows it instead of empty charts.
    note: str | None = None


class AnalyseRequest(ApiModel):
    #: Re-estimate events that already have an impact row. Off by default:
    #: a re-analysis costs tokens and replaces a stored estimate.
    force: bool = False
    limit: int = Field(default=12, ge=1, le=24)


class AnalyseResultOut(ApiModel):
    analysed: int = 0
    stored: int = 0
    skipped_irrelevant: int = 0
    rejected: int = 0
    note: str | None = None


__all__ = [
    "AccuracyOut",
    "AnalyseRequest",
    "AnalyseResultOut",
    "CoverageOut",
    "EventEstimateOut",
    "EventFactsOut",
    "EventImpactOut",
    "ForecastCheckOut",
    "ImpactChartsOut",
    "ImpactDashboardOut",
    "ImpactSummaryOut",
    "MoneyTotalOut",
    "ScenarioOut",
    "SeriesOut",
    "SeriesPointOut",
    "SupplyLinkOut",
]
