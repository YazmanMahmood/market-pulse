"""Business impact and forecasting endpoints.

Tenant isolation
----------------
No endpoint here accepts a business id. The business is resolved from the
access token by `current_business`, and every query filters on the id that
resolution returned -- the same chokepoint the intelligence routes use. An
impact row is the most sensitive thing this product stores (it is derived
from a turnover figure), so addressing one across tenants must be impossible
rather than merely unlikely.

Reads versus the model
----------------------
Everything under GET reads stored rows and makes no model call: opening the
dashboard is free and deterministic. `POST /impact/analyse` is the only
endpoint that spends tokens, and it is rate limited on the upload bucket
because it is the expensive one.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.core.deps import CurrentUser, DbDep, RateLimit
from app.core.errors import NotFoundError
from app.db.models import Business
from app.db.models.ai import IntelligenceFinding
from app.db.models.enums import EventDirection
from app.db.models.impact import EventImpact, ForecastCheck, SupplyLink
from app.impact import accuracy, aggregate, series
from app.impact.service import analyse_findings, unanalysed_findings
from app.providers.llm import get_llm_client
from app.schemas.impact import (
    AccuracyOut,
    AnalyseRequest,
    AnalyseResultOut,
    CoverageOut,
    EventEstimateOut,
    EventFactsOut,
    EventImpactOut,
    ForecastCheckOut,
    ImpactChartsOut,
    ImpactDashboardOut,
    ImpactSummaryOut,
    MoneyTotalOut,
    ScenarioOut,
    SeriesOut,
    SeriesPointOut,
    SupplyLinkOut,
)

router = APIRouter(prefix="/impact", tags=["impact"])

#: Event reports returned with the dashboard. More than this and the payload
#: outgrows what the page shows before the reader scrolls; the list endpoint
#: pages properly.
DASHBOARD_EVENTS = 12
MAX_LIMIT = 100


def current_business(db: DbDep, user: CurrentUser) -> Business:
    """The caller's business, resolved from the token and nothing else."""
    business = db.scalar(select(Business).where(Business.owner_user_id == user.id))
    if business is None:
        raise NotFoundError("Complete onboarding before reading impact analysis")
    return business


OwnedBusiness = Annotated[Business, Depends(current_business)]
WindowQuery = Annotated[str, Query(pattern="^(7d|30d|3m|6m|1y|all)$")]


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------


def _series_out(item: series.Series) -> SeriesOut:
    return SeriesOut(
        key=item.key,
        label=item.label,
        unit=item.unit,
        kind=item.kind,
        source=item.source,
        points=[SeriesPointOut(at=point.at, value=point.value) for point in item.points],
    )


def _money_out(total: aggregate.MoneyTotal) -> MoneyTotalOut:
    return MoneyTotalOut(
        amount=total.amount,
        low=total.low,
        high=total.high,
        priced_events=total.priced_events,
        unpriced_events=total.unpriced_events,
        complete=total.complete,
    )


def _link_out(link: SupplyLink) -> SupplyLinkOut:
    return SupplyLinkOut(
        id=link.id,
        kind=link.kind,
        name=link.name,
        change_pct=link.change_pct,
        availability=link.availability,
        delay_days=link.delay_days,
        alternative=link.alternative,
        note=link.note,
        observed=link.observed_price_id is not None,
    )


def _float(value: object) -> float | None:
    """Numeric columns come back as Decimal; the wire wants a float."""
    return None if value is None else float(value)  # type: ignore[arg-type]


def _event_out(impact: EventImpact, finding: IntelligenceFinding) -> EventImpactOut:
    return EventImpactOut(
        id=impact.id,
        facts=EventFactsOut(
            finding_id=finding.id,
            what_happened=finding.what_happened,
            who_announced=finding.who_announced,
            happened_on=finding.happened_on,
            source_name=finding.source_name,
            source_url=finding.source_url,
            industry=finding.industry,
        ),
        estimate=EventEstimateOut(
            direction=impact.direction.value,
            severity=impact.severity.value,
            horizon=impact.horizon.value,
            duration_note=impact.duration_note,
            revenue_pct=impact.revenue_pct,
            revenue_pct_low=impact.revenue_pct_low,
            revenue_pct_high=impact.revenue_pct_high,
            profit_pct=impact.profit_pct,
            operating_cost_pct=impact.operating_cost_pct,
            supply_chain_pct=impact.supply_chain_pct,
            revenue_amount_pkr=_float(impact.revenue_amount_pkr),
            revenue_amount_low_pkr=_float(impact.revenue_amount_low_pkr),
            revenue_amount_high_pkr=_float(impact.revenue_amount_high_pkr),
            cost_amount_pkr=_float(impact.cost_amount_pkr),
            estimate_basis=impact.estimate_basis.value,
            baseline_annual_revenue_pkr=_float(impact.baseline_annual_revenue_pkr),
            baseline_note=impact.baseline_note,
            supply_status=impact.supply_status.value,
            delivery_delay_days=impact.delivery_delay_days,
            supply_note=impact.supply_note,
            scenarios=[
                ScenarioOut(
                    name=str(entry.get("name", "")),
                    revenue_pct=entry.get("revenue_pct"),
                    probability=entry.get("probability"),
                    narrative=entry.get("narrative"),
                )
                for entry in (impact.scenarios or [])
                if isinstance(entry, dict)
            ],
            reasoning=impact.reasoning,
            assumptions=[str(item) for item in (impact.assumptions or [])],
            recommended_actions=[str(item) for item in (impact.recommended_actions or [])],
            data_gaps=[str(item) for item in (impact.data_gaps or [])],
            confidence=impact.confidence,
            analysed_at=impact.analysed_at,
            producer=impact.producer,
            model=impact.model,
        ),
        supply_links=[_link_out(link) for link in impact.supply_links],
    )


def _summary_out(
    summary: aggregate.ImpactSummary, coverage: dict[str, int], money_available: bool
) -> ImpactSummaryOut:
    return ImpactSummaryOut(
        window=summary.window,
        has_data=summary.has_data,
        events=summary.events,
        positive_events=summary.positive_events,
        negative_events=summary.negative_events,
        neutral_events=summary.neutral_events,
        gains=_money_out(summary.gains),
        losses=_money_out(summary.losses),
        net=_money_out(summary.net),
        money_available=money_available,
        money_unavailable_reason=summary.money_unavailable_reason,
        average_revenue_pct=summary.average_revenue_pct,
        worst_revenue_pct=summary.worst_revenue_pct,
        best_revenue_pct=summary.best_revenue_pct,
        average_confidence=summary.average_confidence,
        severity_counts=summary.severity_counts,
        horizon_counts=summary.horizon_counts,
        supply_status=summary.supply_status.value,
        supply_score=summary.supply_score,
        supply_links_affected=summary.supply_links_affected,
        max_delivery_delay_days=summary.max_delivery_delay_days,
        coverage=CoverageOut(**coverage),
    )


def _check_out(check: ForecastCheck) -> ForecastCheckOut:
    return ForecastCheckOut(
        id=check.id,
        subject=check.subject,
        metric=check.metric,
        status=check.status.value,
        horizon=check.horizon.value,
        predicted_pct=check.predicted_pct,
        observed_pct=check.observed_pct,
        absolute_error=check.absolute_error,
        direction_correct=check.direction_correct,
        baseline_price=_float(check.baseline_price),
        observed_price=_float(check.observed_price),
        predicted_at=check.predicted_at,
        due_at=check.due_at,
        observed_at=check.observed_at,
        resolved_at=check.resolved_at,
        source_note=check.note,
    )


def _accuracy_out(report: accuracy.AccuracyReport, checks: list[ForecastCheck]) -> AccuracyOut:
    return AccuracyOut(
        window=report.window,
        has_data=report.has_data,
        scored=report.scored,
        pending=report.pending,
        unverifiable=report.unverifiable,
        mean_absolute_error=report.mean_absolute_error,
        median_absolute_error=report.median_absolute_error,
        direction_hit_rate=report.direction_hit_rate,
        mean_signed_error=report.mean_signed_error,
        by_horizon={
            key: {name: float(value) for name, value in values.items()}
            for key, values in report.by_horizon.items()
        },
        scope_note=report.scope_note,
        checks=[_check_out(check) for check in checks],
    )


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


@router.get("/dashboard", response_model=ImpactDashboardOut)
def dashboard(
    db: DbDep, business: OwnedBusiness, window: WindowQuery = aggregate.DEFAULT_WINDOW
) -> ImpactDashboardOut:
    """Everything the dashboard draws, in one round trip.

    One endpoint rather than six because the tiles, the charts and the event
    list must agree about the window: fetched separately they would be read
    at slightly different moments and a reader would see a total that does
    not match the list beneath it.
    """
    summary = aggregate.summarise(db, business.id, window)
    coverage = aggregate.coverage(db, business.id)
    events = aggregate.top_events(db, business.id, window, limit=DASHBOARD_EVENTS)
    links = aggregate.affected_supply_links(db, business.id, window)

    note: str | None = None
    if not summary.has_data:
        if coverage["findings"] == 0:
            note = (
                "No events have been collected for this business yet. Once the "
                "monitoring pipeline finds something relevant, its estimated "
                "impact appears here."
            )
        elif not get_llm_client().is_enabled:
            note = (
                f"{coverage['findings']} events are stored but no model is configured, "
                "so their impact has not been estimated."
            )
        else:
            note = (
                f"{coverage['pending']} collected events have not been analysed yet. "
                "Run an analysis to estimate their impact."
            )

    return ImpactDashboardOut(
        summary=_summary_out(summary, coverage, series.money_available(db, business.id)),
        accuracy=_accuracy_out(
            accuracy.accuracy_report(db, business, window),
            accuracy.resolved_checks(db, business.id, window, limit=20),
        ),
        charts=ImpactChartsOut(
            commodities=[
                _series_out(item) for item in series.commodity_series(db, business, window)
            ],
            events=[_series_out(item) for item in series.event_series(db, business.id, window)],
            projection=[
                _series_out(item) for item in series.projection_series(db, business.id, window)
            ],
            cumulative_estimate=[
                _series_out(item)
                for item in series.cumulative_estimate_series(db, business.id, window)
            ],
            realised_vs_projected=[
                _series_out(item) for item in series.realised_vs_projected(db, business.id, window)
            ],
        ),
        events=[_event_out(impact, finding) for impact, finding in events],
        supply=[_link_out(link) for link, _ in links],
        note=note,
    )


@router.get("/events", response_model=list[EventImpactOut])
def list_events(
    db: DbDep,
    business: OwnedBusiness,
    window: WindowQuery = aggregate.DEFAULT_WINDOW,
    direction: Annotated[str | None, Query(pattern="^(positive|negative|neutral)$")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 25,
) -> list[EventImpactOut]:
    """Event-by-event impact reports, largest estimated effect first."""
    wanted = EventDirection(direction) if direction else None
    rows = aggregate.top_events(db, business.id, window, limit=limit, direction=wanted)
    return [_event_out(impact, finding) for impact, finding in rows]


@router.get("/events/{impact_id}", response_model=EventImpactOut)
def read_event(db: DbDep, business: OwnedBusiness, impact_id: uuid.UUID) -> EventImpactOut:
    """One report. 404 for another tenant's id: a 403 would confirm it exists."""
    row = db.execute(
        select(EventImpact, IntelligenceFinding)
        .join(IntelligenceFinding, EventImpact.finding_id == IntelligenceFinding.id)
        .where(EventImpact.id == impact_id, EventImpact.business_id == business.id)
    ).first()
    if row is None:
        raise NotFoundError("Impact report not found")
    impact, finding = row
    return _event_out(impact, finding)


@router.get("/charts", response_model=ImpactChartsOut)
def charts(
    db: DbDep, business: OwnedBusiness, window: WindowQuery = aggregate.DEFAULT_WINDOW
) -> ImpactChartsOut:
    """Chart series alone, for a client changing the time filter."""
    return ImpactChartsOut(
        commodities=[_series_out(item) for item in series.commodity_series(db, business, window)],
        events=[_series_out(item) for item in series.event_series(db, business.id, window)],
        projection=[
            _series_out(item) for item in series.projection_series(db, business.id, window)
        ],
        cumulative_estimate=[
            _series_out(item) for item in series.cumulative_estimate_series(db, business.id, window)
        ],
        realised_vs_projected=[
            _series_out(item) for item in series.realised_vs_projected(db, business.id, window)
        ],
    )


@router.get("/supply", response_model=list[SupplyLinkOut])
def supply(
    db: DbDep, business: OwnedBusiness, window: WindowQuery = aggregate.DEFAULT_WINDOW
) -> list[SupplyLinkOut]:
    """Suppliers, routes and materials reported as affected in the window."""
    return [_link_out(link) for link, _ in aggregate.affected_supply_links(db, business.id, window)]


@router.get("/accuracy", response_model=AccuracyOut)
def forecast_accuracy(
    db: DbDep,
    business: OwnedBusiness,
    window: WindowQuery = aggregate.DEFAULT_WINDOW,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 50,
) -> AccuracyOut:
    """How the forecasts made in this window have actually done.

    Reads stored scorecards and makes no model call. Scoring itself happens
    on the scheduler, not here: resolving on read would make a GET write, and
    a dashboard that scored its own forecasts the moment someone looked at
    them would produce different numbers depending on who visited and when.
    """
    return _accuracy_out(
        accuracy.accuracy_report(db, business, window),
        accuracy.resolved_checks(db, business.id, window, limit=limit),
    )


# ---------------------------------------------------------------------------
# The one write
# ---------------------------------------------------------------------------


@router.post("/analyse", response_model=AnalyseResultOut)
def analyse(
    payload: AnalyseRequest,
    db: DbDep,
    business: OwnedBusiness,
    _: Annotated[None, Depends(RateLimit("upload"))],
) -> AnalyseResultOut:
    """Estimate impacts for events that do not have one yet.

    Rate limited on the upload bucket because this is the endpoint that
    spends tokens; every other route here reads stored rows.
    """
    client = get_llm_client()
    if not client.is_enabled:
        return AnalyseResultOut(
            note=(
                "Impact estimation needs a configured model. Collected events are "
                "still listed under Market Intelligence."
            )
        )

    if payload.force:
        # Re-analyse the most recent events whether or not they already have
        # an estimate. `_write_impact` replaces in place, so this updates
        # rather than duplicating.
        findings = list(
            db.scalars(
                select(IntelligenceFinding)
                .where(
                    IntelligenceFinding.business_id == business.id,
                    IntelligenceFinding.dismissed_at.is_(None),
                )
                .order_by(IntelligenceFinding.created_at.desc())
                .limit(payload.limit)
            )
        )
    else:
        findings = unanalysed_findings(db, business.id, limit=payload.limit)

    if not findings:
        return AnalyseResultOut(note="Every collected event has already been analysed.")

    result = analyse_findings(db, business, findings, client=client)
    return AnalyseResultOut(
        analysed=result.analysed,
        stored=result.stored,
        skipped_irrelevant=result.skipped_irrelevant,
        rejected=result.rejected,
        note=result.note,
    )


__all__ = ["router"]
