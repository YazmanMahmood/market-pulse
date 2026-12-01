"""The intelligence endpoints: feed, opportunities, risks, market, dashboard.

Tenant isolation
----------------
Every personalised read goes through `InsightMatch`, joined on the business
resolved from the access token. No endpoint accepts a business id, and no
query filters on anything the caller supplied, so one owner cannot address
another's feed even by guessing ids.

`Insight` rows themselves are market-wide and shared between tenants — a
petrol price notification is the same fact for everyone. What is private is
*which* insights reached a business and why, and that is exactly what the
match table holds.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser, DbDep
from app.core.errors import NotFoundError
from app.db.models import Business
from app.db.models.enums import InsightCategory
from app.db.models.intelligence import (
    IndicatorValue,
    Insight,
    InsightMatch,
    MarketIndicator,
)
from app.db.models.source import Article, Source
from app.intelligence import search
from app.matching import credibility
from app.schemas.intelligence import (
    CategoryCountOut,
    DashboardOut,
    FacetValueOut,
    FeedItemOut,
    FeedPageOut,
    IndicatorOut,
    IndicatorPointOut,
    InsightOut,
    SearchHitOut,
    SearchPageOut,
    SourceStatusOut,
)

router = APIRouter(prefix="/intelligence", tags=["intelligence"])

# How many points of history a chart gets by default.
DEFAULT_SERIES_DAYS = 90
MAX_LIMIT = 100


def current_business(db: DbDep, user: CurrentUser) -> Business:
    """The caller's business, resolved from the token and nothing else."""
    business = db.scalar(select(Business).where(Business.owner_user_id == user.id))
    if business is None:
        raise NotFoundError("Complete onboarding before reading intelligence")
    return business


CurrentOwnedBusiness = Annotated[Business, Depends(current_business)]


def _feed_query(business_id: uuid.UUID) -> Select[InsightMatch, Insight]:
    return (
        select(InsightMatch, Insight)
        .join(Insight, Insight.id == InsightMatch.insight_id)
        .where(InsightMatch.business_id == business_id)
    )


def _to_feed_item(match: InsightMatch, insight: Insight) -> FeedItemOut:
    return FeedItemOut(
        insight=InsightOut.model_validate(insight),
        relevance=match.relevance,
        reasons=match.reasons,
        read_at=match.read_at,
        dismissed_at=match.dismissed_at,
    )


def _paginate(
    db: Session,
    query: Select[InsightMatch, Insight],
    *,
    limit: int,
    offset: int,
) -> FeedPageOut:
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(
            InsightMatch.relevance.desc(),
            Insight.published_at.desc().nullslast(),
        )
        .limit(limit)
        .offset(offset)
    ).all()
    return FeedPageOut(
        items=[_to_feed_item(match, insight) for match, insight in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/feed", response_model=FeedPageOut)
def read_feed(
    db: DbDep,
    business: CurrentOwnedBusiness,
    category: Annotated[InsightCategory | None, Query()] = None,
    include_dismissed: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> FeedPageOut:
    """Everything matched to this business, most relevant first."""
    query = _feed_query(business.id)
    if category is not None:
        query = query.where(Insight.category == category)
    if not include_dismissed:
        query = query.where(InsightMatch.dismissed_at.is_(None))
    return _paginate(db, query, limit=limit, offset=offset)


@router.get("/opportunities", response_model=FeedPageOut)
def read_opportunities(
    db: DbDep,
    business: CurrentOwnedBusiness,
    region: Annotated[str | None, Query()] = None,
    open_only: Annotated[bool, Query()] = True,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> FeedPageOut:
    """Procurement and other opportunities matched to this business."""
    query = (
        _feed_query(business.id)
        .where(Insight.category == InsightCategory.OPPORTUNITY)
        .where(InsightMatch.dismissed_at.is_(None))
    )
    if open_only:
        # A closed tender is not an opportunity. Items with no published
        # deadline are kept: absence of a date is not evidence it has passed.
        today = datetime.now(tz=None).date()
        query = query.where(
            (Insight.opportunity_deadline.is_(None)) | (Insight.opportunity_deadline >= today)
        )
    if region is None:
        return _paginate(db, query, limit=limit, offset=offset)

    # `region_keys` is a JSON array, and the containment operator differs
    # between PostgreSQL (`?`/`@>`) and SQLite (`json_each`). Rather than
    # branch on the dialect, the matched rows are filtered in Python and
    # paginated afterwards — so `total` describes the filtered set rather
    # than the unfiltered one, which filtering a page in place would break.
    rows = db.execute(
        query.order_by(InsightMatch.relevance.desc(), Insight.published_at.desc().nullslast())
    ).all()
    filtered = [
        (match, insight) for match, insight in rows if region in (insight.region_keys or [])
    ]
    window = filtered[offset : offset + limit]
    return FeedPageOut(
        items=[_to_feed_item(match, insight) for match, insight in window],
        total=len(filtered),
        limit=limit,
        offset=offset,
    )


@router.get("/risks", response_model=FeedPageOut)
def read_risks(
    db: DbDep,
    business: CurrentOwnedBusiness,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> FeedPageOut:
    """Risks and cost pressures, which read as one list to an owner."""
    query = (
        _feed_query(business.id)
        .where(Insight.category.in_([InsightCategory.RISK, InsightCategory.COST_CHANGE]))
        .where(InsightMatch.dismissed_at.is_(None))
    )
    return _paginate(db, query, limit=limit, offset=offset)


@router.get("/insights/{insight_id}", response_model=FeedItemOut)
def read_insight(insight_id: uuid.UUID, db: DbDep, business: CurrentOwnedBusiness) -> FeedItemOut:
    """One insight, only if it reached this business."""
    row = db.execute(_feed_query(business.id).where(Insight.id == insight_id)).first()
    if row is None:
        # 404 rather than 403: confirming the id exists would leak that
        # another tenant has it.
        raise NotFoundError("Insight not found")
    match, insight = row
    if match.read_at is None:
        match.read_at = datetime.now(tz=None)
    return _to_feed_item(match, insight)


@router.post("/insights/{insight_id}/dismiss", response_model=FeedItemOut)
def dismiss_insight(
    insight_id: uuid.UUID, db: DbDep, business: CurrentOwnedBusiness
) -> FeedItemOut:
    row = db.execute(_feed_query(business.id).where(Insight.id == insight_id)).first()
    if row is None:
        raise NotFoundError("Insight not found")
    match, insight = row
    match.dismissed_at = datetime.now(tz=None)
    return _to_feed_item(match, insight)


def _indicator_out(db: Session, indicator: MarketIndicator) -> IndicatorOut:
    values = db.scalars(
        select(IndicatorValue)
        .where(IndicatorValue.indicator_id == indicator.id)
        .order_by(IndicatorValue.observed_on.desc())
        .limit(DEFAULT_SERIES_DAYS)
    ).all()

    points = [
        IndicatorPointOut(
            observed_on=value.observed_on, value=float(value.value), origin=value.origin
        )
        for value in values
    ]
    latest = points[0] if points else None
    previous = points[1] if len(points) > 1 else None

    change_absolute: float | None = None
    change_percent: float | None = None
    if latest is not None and previous is not None:
        change_absolute = round(latest.value - previous.value, 4)
        if previous.value:
            change_percent = round(change_absolute / previous.value * 100, 4)

    return IndicatorOut(
        key=indicator.key,
        label=indicator.label,
        label_ur=indicator.label_ur,
        kind=indicator.kind,
        unit=indicator.unit,
        source_name=indicator.source_name,
        source_url=indicator.source_url,
        is_live=indicator.is_live,
        latest=latest,
        previous=previous,
        change_absolute=change_absolute,
        change_percent=change_percent,
        # Oldest first so a chart can plot it directly.
        series=list(reversed(points)),
        last_updated=latest.observed_on if latest else None,
    )


def _indicators_for(db: Session, business: Business) -> list[IndicatorOut]:
    """Indicators relevant to this industry, plus the economy-wide ones.

    An indicator with no `category_keys` applies to every business (the
    exchange rate, the policy rate); one that lists categories is only shown
    to those industries.
    """
    indicators = db.scalars(select(MarketIndicator).order_by(MarketIndicator.key)).all()
    relevant = [
        indicator
        for indicator in indicators
        if not indicator.category_keys or business.category_key in indicator.category_keys
    ]
    return [_indicator_out(db, indicator) for indicator in relevant]


@router.get("/market/indicators", response_model=list[IndicatorOut])
def read_indicators(db: DbDep, business: CurrentOwnedBusiness) -> list[IndicatorOut]:
    return _indicators_for(db, business)


@router.get("/sources", response_model=list[SourceStatusOut])
def read_sources(db: DbDep, business: CurrentOwnedBusiness) -> list[SourceStatusOut]:
    """Where the intelligence comes from, and whether collection is working.

    Visible to every signed-in user on purpose: a product that claims to
    monitor the market should be able to show what it is monitoring and when
    it last succeeded.
    """
    rows = db.execute(
        select(Source, func.count(Article.id))
        .outerjoin(Article, Article.source_id == Source.id)
        .group_by(Source.id)
        .order_by(Source.key)
    ).all()
    out: list[SourceStatusOut] = []
    for source, count in rows:
        standing = credibility.assess(
            tier=source.tier,
            consecutive_failures=source.consecutive_failures,
            last_fetched_at=source.last_fetched_at,
            last_status=source.last_status,
            enabled=source.enabled,
        )
        out.append(
            SourceStatusOut(
                key=source.key,
                name=source.name,
                domain=source.domain,
                enabled=source.enabled,
                last_fetched_at=source.last_fetched_at,
                last_status=source.last_status,
                consecutive_failures=source.consecutive_failures,
                article_count=count,
                tier=standing.tier,
                authority=standing.authority,
                reliability=standing.reliability,
                credibility=standing.score,
                credibility_reason=standing.reason,
            )
        )
    return out


@router.get("/dashboard", response_model=DashboardOut)
def read_dashboard(db: DbDep, business: CurrentOwnedBusiness) -> DashboardOut:
    """One round trip for the landing page."""
    base = _feed_query(business.id).where(InsightMatch.dismissed_at.is_(None))

    unread = (
        db.scalar(
            select(func.count()).select_from(base.where(InsightMatch.read_at.is_(None)).subquery())
        )
        or 0
    )

    counts = db.execute(
        select(Insight.category, func.count())
        .join(InsightMatch, InsightMatch.insight_id == Insight.id)
        .where(InsightMatch.business_id == business.id, InsightMatch.dismissed_at.is_(None))
        .group_by(Insight.category)
    ).all()

    top_rows = db.execute(
        base.order_by(InsightMatch.relevance.desc(), Insight.published_at.desc().nullslast()).limit(
            5
        )
    ).all()

    indicators = _indicators_for(db, business)

    return DashboardOut(
        business_name=business.name,
        category_key=business.category_key,
        city_key=business.city_key,
        unread_count=unread,
        counts_by_category=[
            CategoryCountOut(category=category, count=count) for category, count in counts
        ],
        top_items=[_to_feed_item(match, insight) for match, insight in top_rows],
        indicators=indicators,
        articles_collected=db.scalar(select(func.count()).select_from(Article)) or 0,
        insights_available=db.scalar(select(func.count()).select_from(Insight)) or 0,
        last_collection_at=db.scalar(select(func.max(Source.last_fetched_at))),
        live_indicator_count=sum(1 for indicator in indicators if indicator.is_live),
        pending_indicator_count=sum(1 for indicator in indicators if not indicator.is_live),
    )


# ---------------------------------------------------------------------------
# Historical search
# ---------------------------------------------------------------------------


def _hit_out(hit: search.SearchHit) -> SearchHitOut:
    match = hit.match
    return SearchHitOut(
        insight=InsightOut.model_validate(hit.insight),
        relevance=match.relevance if match else None,
        reasons=match.reasons if match else [],
        read_at=match.read_at if match else None,
        dismissed_at=match.dismissed_at if match else None,
        source_tier=hit.source_tier,
        source_credibility=hit.source_credibility,
        source_credibility_reason=hit.source_credibility_reason,
    )


@router.get("/search", response_model=SearchPageOut)
def search_archive(
    db: DbDep,
    business: CurrentOwnedBusiness,
    q: Annotated[str | None, Query(max_length=200)] = None,
    scope: Annotated[search.Scope, Query()] = "mine",
    event_type: Annotated[list[str] | None, Query()] = None,
    category: Annotated[list[InsightCategory] | None, Query()] = None,
    category_key: Annotated[list[str] | None, Query()] = None,
    region: Annotated[list[str] | None, Query()] = None,
    input_key: Annotated[list[str] | None, Query()] = None,
    source_tier: Annotated[list[str] | None, Query()] = None,
    published_from: Annotated[date | None, Query()] = None,
    published_to: Annotated[date | None, Query()] = None,
    include_dismissed: Annotated[bool, Query()] = False,
    sort: Annotated[search.Sort, Query()] = "relevance",
    limit: Annotated[int, Query(ge=1, le=search.MAX_LIMIT)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SearchPageOut:
    """Search everything collected, on both classification axes.

    `scope=mine` searches what reached this business and carries the match
    reasons; `scope=market` searches the whole market-wide archive. Neither
    accepts a business id -- `mine` is resolved from the token like every
    other personalised read, and `market` returns only rows with no owner,
    so there is no scope in which one tenant can read another's private
    insights.

    An unknown `event_type` or `source_tier` is not rejected. A filter value
    that matches nothing returns nothing, which is the same answer a reader
    gets for a real key with no rows behind it, and 422-ing on a key that
    was valid last week would break saved links after a taxonomy edit.
    """
    query = search.SearchQuery(
        scope=scope,
        text=q,
        event_types=tuple(event_type or ()),
        categories=tuple(category or ()),
        category_keys=tuple(category_key or ()),
        region_keys=tuple(region or ()),
        input_keys=tuple(input_key or ()),
        source_tiers=tuple(source_tier or ()),
        published_from=published_from,
        published_to=published_to,
        include_dismissed=include_dismissed,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    result = search.search(db, business.id, query)
    return SearchPageOut(
        items=[_hit_out(hit) for hit in result.hits],
        total=result.total,
        limit=limit,
        offset=offset,
        scope=result.scope,
        facets={
            name: [
                FacetValueOut(key=value.key, label=value.label, count=value.count)
                for value in values
            ]
            for name, values in result.facets.items()
        },
        truncated_by_relevance=result.truncated_by_relevance,
        pool_exhausted=result.pool_exhausted,
        market_total=result.market_total,
    )
