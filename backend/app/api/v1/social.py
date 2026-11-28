"""Social intelligence endpoints.

Tenant isolation is the same rule as everywhere else: the business comes from
the access token, no route accepts a business id, and a watch or finding
addressed by an id belonging to someone else returns 404 rather than 403.

`GET /social/platforms` is the honesty endpoint. It returns every platform in
the registry, including the ones that cannot be collected, with the basis and
the limitation, so the UI can show "LinkedIn: unavailable, and here is why"
instead of an empty panel that looks like a quiet week.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.catalog.social import (
    PlatformNotCollectableError,
    assert_collectable,
    available_credentials,
    get_platform,
    load_platforms,
    platform_keys,
)
from app.core.config import get_settings
from app.core.deps import CurrentUser, DbDep, RateLimit
from app.core.errors import AppError, ConflictError, NotFoundError
from app.db.models.business import Business
from app.db.models.competitor import Competitor
from app.db.models.enums import SocialWatchKind, SocialWatchOrigin
from app.db.models.social import (
    SocialCollectionRun,
    SocialEvent,
    SocialFinding,
    SocialPost,
    SocialWatch,
)
from app.providers.llm import get_llm_client
from app.schemas.social import (
    CollectionRunOut,
    CompetitorActivityOut,
    CountOut,
    PlatformOut,
    SentimentPointOut,
    SocialEventOut,
    SocialFactsOut,
    SocialFeedOut,
    SocialFindingOut,
    SocialInterpretationOut,
    SocialRunResultOut,
    SocialStatusOut,
    SocialTrendsOut,
    WatchCreateIn,
    WatchOut,
)
from app.social.analyse import analyse_for_business
from app.social.collect import collect_for_business
from app.social.events import group_findings, recent_events

router = APIRouter(prefix="/social", tags=["social"])

MAX_LIMIT = 100
TREND_WINDOW_DAYS = 30


def current_business(db: DbDep, user: CurrentUser) -> Business:
    business = db.scalar(select(Business).where(Business.owner_user_id == user.id))
    if business is None:
        raise NotFoundError("Complete onboarding first")
    return business


OwnedBusiness = Annotated[Business, Depends(current_business)]


# ---------------------------------------------------------------------------
# Platforms
# ---------------------------------------------------------------------------


@router.get("/platforms", response_model=list[PlatformOut])
def read_platforms(db: DbDep, business: OwnedBusiness) -> list[PlatformOut]:
    """Every platform, collectable or not, with the reason either way."""
    credentials = available_credentials()

    counts = dict(
        db.execute(
            select(SocialWatch.platform, func.count())
            .where(SocialWatch.business_id == business.id)
            .group_by(SocialWatch.platform)
        ).all()
    )

    out: list[PlatformOut] = []
    for platform in load_platforms():
        reason: str | None = None
        try:
            assert_collectable(platform.key, credentials=credentials)
            collectable = True
        except PlatformNotCollectableError as exc:
            collectable = False
            reason = exc.reason
        out.append(
            PlatformOut(
                key=platform.key,
                label=platform.label,
                status=platform.status,
                method=platform.method,
                checked_on=platform.checked_on,
                basis=platform.basis,
                limitations=platform.limitations,
                stores=list(platform.stores),
                never_stores=list(platform.never_stores),
                collectable=collectable,
                unavailable_reason=reason,
                watch_count=counts.get(platform.key, 0),
            )
        )
    return out


# ---------------------------------------------------------------------------
# Watches
# ---------------------------------------------------------------------------


@router.get("/watches", response_model=list[WatchOut])
def read_watches(
    db: DbDep,
    business: OwnedBusiness,
    include_disabled: Annotated[bool, Query()] = True,
) -> list[WatchOut]:
    query = select(SocialWatch).where(SocialWatch.business_id == business.id)
    if not include_disabled:
        query = query.where(SocialWatch.enabled.is_(True))
    rows = db.scalars(query.order_by(SocialWatch.platform, SocialWatch.label)).all()
    return [WatchOut.model_validate(row) for row in rows]


@router.post("/watches", response_model=WatchOut, status_code=status.HTTP_201_CREATED)
def add_watch(payload: WatchCreateIn, db: DbDep, business: OwnedBusiness) -> WatchOut:
    """Add a watch by hand. Manual watches survive a config regeneration.

    A watch on a platform we may not collect from is allowed *only* as a
    `link`: that is the manual fallback, and it is never fetched on a timer.
    Anything else is refused with the platform's own reason, so the user
    learns why rather than watching a row never return anything.
    """
    if payload.platform not in platform_keys():
        raise NotFoundError(f"unknown platform: {payload.platform}")
    platform = get_platform(payload.platform)

    if payload.kind is not SocialWatchKind.LINK:
        try:
            assert_collectable(payload.platform, credentials=available_credentials())
        except PlatformNotCollectableError as exc:
            raise AppError(
                f"{exc.reason} You can still add an individual public link from "
                f"{platform.label} as a manual entry."
            ) from exc

    value = " ".join(payload.value.split())
    watch = SocialWatch(
        business_id=business.id,
        platform=payload.platform,
        kind=payload.kind,
        value=value,
        label=payload.label or value[:200],
        reason=payload.reason or "added by you",
        subject=payload.subject,
        origin=SocialWatchOrigin.MANUAL,
    )
    db.add(watch)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("You are already watching that on this platform") from exc
    return WatchOut.model_validate(watch)


def _owned_watch(db: Session, business: Business, watch_id: uuid.UUID) -> SocialWatch:
    watch = db.scalar(
        select(SocialWatch).where(
            SocialWatch.id == watch_id, SocialWatch.business_id == business.id
        )
    )
    if watch is None:
        # 404 rather than 403: confirming the id exists would leak it.
        raise NotFoundError("Watch not found")
    return watch


@router.delete("/watches/{watch_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_watch(watch_id: uuid.UUID, db: DbDep, business: OwnedBusiness) -> None:
    db.delete(_owned_watch(db, business, watch_id))


@router.post("/watches/{watch_id}/enable", response_model=WatchOut)
def enable_watch(watch_id: uuid.UUID, db: DbDep, business: OwnedBusiness) -> WatchOut:
    """Re-enable a watch that failed. Refuses one a platform declined.

    A watch disabled because the platform refused us stays disabled: turning
    it back on would be asking again after being told no, which is the thing
    the compliance rules forbid.
    """
    watch = _owned_watch(db, business, watch_id)
    try:
        assert_collectable(watch.platform, credentials=available_credentials())
    except PlatformNotCollectableError as exc:
        raise AppError(f"{exc.reason} This watch cannot be re-enabled.") from exc

    watch.enabled = True
    watch.disabled_reason = None
    watch.consecutive_failures = 0
    db.flush()
    return WatchOut.model_validate(watch)


# ---------------------------------------------------------------------------
# Feed
# ---------------------------------------------------------------------------


def _finding_out(finding: SocialFinding, post: SocialPost | None) -> SocialFindingOut:
    return SocialFindingOut(
        id=finding.id,
        facts=SocialFactsOut(
            title=finding.title,
            platform=finding.platform,
            source_url=finding.source_url,
            posted_at=finding.posted_at,
            collected_at=finding.collected_at,
            author_name=post.author_name if post else None,
            author_handle=post.author_handle if post else None,
            source_name=post.source_name if post else None,
            excerpt=post.excerpt if post else None,
            method=post.method if post else None,
        ),
        interpretation=SocialInterpretationOut(
            summary=finding.summary,
            category=finding.category,
            sentiment=finding.sentiment,
            stance=finding.stance,
            importance=finding.importance,
            confidence=finding.confidence,
            impact_level=finding.impact_level,
            business_impact=finding.business_impact,
            recommended_action=finding.recommended_action,
            assumptions=list(finding.assumptions or []),
            subject=finding.subject,
            location=finding.location,
            producer=finding.producer,
            model=finding.model,
        ),
        created_at=finding.created_at,
        read_at=finding.read_at,
        dismissed_at=finding.dismissed_at,
    )


@router.get("/feed", response_model=SocialFeedOut)
def read_feed(
    db: DbDep,
    business: OwnedBusiness,
    platform: Annotated[str | None, Query()] = None,
    category: Annotated[str | None, Query()] = None,
    sentiment: Annotated[str | None, Query()] = None,
    subject: Annotated[str | None, Query()] = None,
    location: Annotated[str | None, Query()] = None,
    competitor_id: Annotated[uuid.UUID | None, Query()] = None,
    impact_level: Annotated[str | None, Query()] = None,
    keyword: Annotated[str | None, Query(max_length=120)] = None,
    since_days: Annotated[int | None, Query(ge=1, le=365)] = None,
    include_dismissed: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SocialFeedOut:
    """The social feed, filtered. Every filter is an exact match on a stored
    column -- nothing here interpolates user text into a query."""
    query = (
        select(SocialFinding, SocialPost)
        .join(SocialPost, SocialPost.id == SocialFinding.post_id)
        .where(SocialFinding.business_id == business.id)
    )
    if not include_dismissed:
        query = query.where(SocialFinding.dismissed_at.is_(None))
    if platform:
        query = query.where(SocialFinding.platform == platform)
    if category:
        query = query.where(SocialFinding.category == category)
    if sentiment:
        query = query.where(SocialFinding.sentiment == sentiment)
    if subject:
        query = query.where(SocialFinding.subject == subject)
    if location:
        query = query.where(SocialFinding.location == location)
    if competitor_id:
        # The id is still scoped by the business predicate above, so a
        # competitor id from another tenant simply matches nothing.
        query = query.where(SocialFinding.competitor_id == competitor_id)
    if impact_level:
        query = query.where(SocialFinding.impact_level == impact_level)
    if keyword:
        # Matched against what we stored, with the term bound as a
        # parameter: `ilike` escapes nothing itself, so a user typing `%`
        # would otherwise widen their own search rather than narrow it.
        term = keyword.replace("\\", "\\\\").replace("%", "\%").replace("_", "\_")
        pattern = f"%{term}%"
        query = query.where(
            SocialFinding.title.ilike(pattern, escape="\\")
            | SocialFinding.summary.ilike(pattern, escape="\\")
            | SocialPost.excerpt.ilike(pattern, escape="\\")
        )
    if since_days:
        query = query.where(
            SocialFinding.created_at >= datetime.now(UTC) - timedelta(days=since_days)
        )

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(
            SocialFinding.importance.desc(),
            SocialFinding.created_at.desc(),
        )
        .limit(limit)
        .offset(offset)
    ).all()
    return SocialFeedOut(
        items=[_finding_out(finding, post) for finding, post in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def _owned_finding(db: Session, business: Business, finding_id: uuid.UUID) -> SocialFinding:
    finding = db.scalar(
        select(SocialFinding).where(
            SocialFinding.id == finding_id, SocialFinding.business_id == business.id
        )
    )
    if finding is None:
        raise NotFoundError("Finding not found")
    return finding


@router.get("/feed/{finding_id}", response_model=SocialFindingOut)
def read_finding(finding_id: uuid.UUID, db: DbDep, business: OwnedBusiness) -> SocialFindingOut:
    finding = _owned_finding(db, business, finding_id)
    if finding.read_at is None:
        finding.read_at = datetime.now(UTC)
    return _finding_out(finding, db.get(SocialPost, finding.post_id))


@router.post("/feed/{finding_id}/dismiss", response_model=SocialFindingOut)
def dismiss_finding(finding_id: uuid.UUID, db: DbDep, business: OwnedBusiness) -> SocialFindingOut:
    finding = _owned_finding(db, business, finding_id)
    finding.dismissed_at = datetime.now(UTC)
    return _finding_out(finding, db.get(SocialPost, finding.post_id))


# ---------------------------------------------------------------------------
# Reports and competitor activity
# ---------------------------------------------------------------------------


def _event_out(event: SocialEvent, names: dict[uuid.UUID, str] | None = None) -> SocialEventOut:
    return SocialEventOut(
        id=event.id,
        subject=event.subject,
        category=event.category,
        title=event.title,
        summary=event.summary,
        stance=event.stance,
        impact_level=event.impact_level,
        importance=event.importance,
        finding_count=event.finding_count,
        first_seen=event.first_seen,
        last_seen=event.last_seen,
        alerted_at=event.alerted_at,
        competitor_id=event.competitor_id,
        competitor_name=(names or {}).get(event.competitor_id) if event.competitor_id else None,
    )


@router.get("/events", response_model=list[SocialEventOut])
def read_events(
    db: DbDep,
    business: OwnedBusiness,
    include_dismissed: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 20,
) -> list[SocialEventOut]:
    """Grouped reports, strongest first.

    The unit a person should read. Several posts about one competitor
    announcement are one development, and alerting on each would train the
    reader to ignore alerts.
    """
    events = recent_events(db, business.id, limit=limit, include_dismissed=include_dismissed)
    names = {
        row.id: row.name
        for row in db.scalars(select(Competitor).where(Competitor.business_id == business.id))
    }
    return [_event_out(event, names) for event in events]


@router.post("/events/{event_id}/dismiss", response_model=SocialEventOut)
def dismiss_event(event_id: uuid.UUID, db: DbDep, business: OwnedBusiness) -> SocialEventOut:
    event = db.scalar(
        select(SocialEvent).where(
            SocialEvent.id == event_id, SocialEvent.business_id == business.id
        )
    )
    if event is None:
        raise NotFoundError("Report not found")
    event.dismissed_at = datetime.now(UTC)
    db.flush()
    return _event_out(event)


@router.get("/competitors", response_model=list[CompetitorActivityOut])
def read_competitor_activity(
    db: DbDep,
    business: OwnedBusiness,
    weeks: Annotated[int, Query(ge=2, le=26)] = 8,
) -> list[CompetitorActivityOut]:
    """Each tracked competitor's activity over time.

    Counts per week rather than a list of posts, because the question a
    reader actually has is "is this rival getting louder?", which a feed
    cannot answer. A competitor with no findings is still listed at zero --
    absence of noise is information, and dropping the row would look like we
    had stopped watching.
    """
    competitors = list(
        db.scalars(
            select(Competitor).where(
                Competitor.business_id == business.id, Competitor.dismissed.is_(False)
            )
        )
    )
    since = datetime.now(UTC) - timedelta(weeks=weeks)
    findings = list(
        db.scalars(
            select(SocialFinding).where(
                SocialFinding.business_id == business.id,
                SocialFinding.dismissed_at.is_(None),
                SocialFinding.created_at >= since,
            )
        )
    )
    reports = Counter(
        event.competitor_id
        for event in recent_events(db, business.id, limit=200)
        if event.competitor_id
    )

    grouped: dict[uuid.UUID | None, list[SocialFinding]] = defaultdict(list)
    for finding in findings:
        grouped[finding.competitor_id].append(finding)

    out: list[CompetitorActivityOut] = []
    for competitor in competitors:
        rows = grouped.get(competitor.id, [])
        buckets = [0] * weeks
        last: datetime | None = None
        categories: Counter[str] = Counter()
        for finding in rows:
            created = finding.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=UTC)
            index = max(0, min(int((created - since).days // 7), weeks - 1))
            buckets[index] += 1
            categories[finding.category] += 1
            if last is None or created > last:
                last = created
        out.append(
            CompetitorActivityOut(
                competitor_id=competitor.id,
                name=competitor.name,
                confirmed=competitor.confirmed,
                findings=len(rows),
                reports=reports.get(competitor.id, 0),
                last_seen=last,
                weekly=buckets,
                top_category=categories.most_common(1)[0][0] if categories else None,
            )
        )
    out.sort(key=lambda item: (item.findings, item.reports), reverse=True)
    return out


# ---------------------------------------------------------------------------
# Trends
# ---------------------------------------------------------------------------


@router.get("/trends", response_model=SocialTrendsOut)
def read_trends(
    db: DbDep,
    business: OwnedBusiness,
    window_days: Annotated[int, Query(ge=7, le=180)] = TREND_WINDOW_DAYS,
) -> SocialTrendsOut:
    """Counts over the findings written for this business.

    Everything here counts *findings*, not reactions. No platform in the
    registry supplies engagement data, so a "trend" is a trend in how many
    posts read a given way -- which is what the labels say.
    """
    since = datetime.now(UTC) - timedelta(days=window_days)
    rows = list(
        db.scalars(
            select(SocialFinding).where(
                SocialFinding.business_id == business.id,
                SocialFinding.dismissed_at.is_(None),
                SocialFinding.created_at >= since,
            )
        )
    )

    platforms: Counter[str] = Counter()
    categories: Counter[str] = Counter()
    subjects: Counter[str] = Counter()
    by_day: dict[str, Counter[str]] = defaultdict(Counter)

    half = datetime.now(UTC) - timedelta(days=window_days // 2)
    recent: Counter[str] = Counter()
    earlier: Counter[str] = Counter()

    for finding in rows:
        platforms[finding.platform] += 1
        categories[finding.category] += 1
        if finding.subject:
            subjects[finding.subject] += 1
            created = finding.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=UTC)
            (recent if created >= half else earlier)[finding.subject] += 1
        day = finding.created_at.date().isoformat()
        by_day[day][finding.sentiment.value] += 1

    # Only call something emerging when there is a before to compare with.
    # One day of data is not a trend, and presenting it as one would be the
    # fabrication this product avoids elsewhere.
    emerging: list[CountOut] = []
    if earlier:
        for name, count in recent.most_common(10):
            if count > earlier.get(name, 0):
                emerging.append(CountOut(key=name, label=name, count=count - earlier.get(name, 0)))

    return SocialTrendsOut(
        by_platform=[
            CountOut(
                key=key,
                label=get_platform(key).label if key in platform_keys() else key,
                count=count,
            )
            for key, count in platforms.most_common()
        ],
        by_category=[
            CountOut(key=key, label=key.replace("_", " "), count=count)
            for key, count in categories.most_common()
        ],
        by_subject=[
            CountOut(key=key, label=key, count=count) for key, count in subjects.most_common(12)
        ],
        sentiment_by_day=[
            SentimentPointOut(
                day=datetime.fromisoformat(day).date(),
                positive=counts.get("positive", 0),
                negative=counts.get("negative", 0),
                mixed=counts.get("mixed", 0),
                neutral=counts.get("neutral", 0),
                unclear=counts.get("unclear", 0),
            )
            for day, counts in sorted(by_day.items())
        ],
        emerging_subjects=emerging[:8],
        window_days=window_days,
    )


# ---------------------------------------------------------------------------
# Runs and status
# ---------------------------------------------------------------------------


@router.get("/runs", response_model=list[CollectionRunOut])
def read_runs(
    db: DbDep,
    business: OwnedBusiness,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 25,
) -> list[CollectionRunOut]:
    """What collection did, including the passes that were refused."""
    rows = db.scalars(
        select(SocialCollectionRun)
        .where(SocialCollectionRun.business_id == business.id)
        .order_by(SocialCollectionRun.started_at.desc())
        .limit(limit)
    ).all()
    return [CollectionRunOut.model_validate(row) for row in rows]


@router.post("/collect", response_model=SocialRunResultOut)
def trigger_collection(
    db: DbDep,
    business: OwnedBusiness,
    _: Annotated[None, Depends(RateLimit("upload"))],
) -> SocialRunResultOut:
    """Collect now, then analyse what came back. Rate limited."""
    stats = collect_for_business(db, business)
    analysis = analyse_for_business(db, business)
    grouped = group_findings(db, business)

    note: str | None = None
    if stats.watches == 0:
        note = (
            "No watches are set up yet. They are created from your intelligence "
            "configuration, or you can add one by hand."
        )
    elif stats.refused:
        note = f"{stats.refused} watch(es) were disabled because a platform declined."
    elif stats.collected == 0:
        note = "Nothing new was published on the sources you watch."

    return SocialRunResultOut(
        watches=stats.watches,
        collected=stats.collected,
        new_posts=stats.new_posts,
        duplicates=stats.duplicates,
        refused=stats.refused,
        failed=stats.failed,
        skipped=stats.skipped,
        findings_written=analysis.written,
        note=note,
        detail={
            "posts_considered": analysis.considered,
            "filtered_before_the_model": analysis.skipped_prefilter,
            "judged_irrelevant": analysis.skipped_irrelevant,
            "reports_created": grouped.events_created,
            "reports_updated": grouped.events_updated,
            "alerts_raised": grouped.alerts_raised,
            "prompt_tokens": analysis.prompt_tokens,
            "completion_tokens": analysis.completion_tokens,
        },
    )


@router.get("/status", response_model=SocialStatusOut)
def read_status(db: DbDep, business: OwnedBusiness) -> SocialStatusOut:
    settings = get_settings()
    watch_rows = list(db.scalars(select(SocialWatch).where(SocialWatch.business_id == business.id)))
    watch_ids = [watch.id for watch in watch_rows]

    findings_total = (
        db.scalar(
            select(func.count())
            .select_from(SocialFinding)
            .where(
                SocialFinding.business_id == business.id,
                SocialFinding.dismissed_at.is_(None),
            )
        )
        or 0
    )
    unread = (
        db.scalar(
            select(func.count())
            .select_from(SocialFinding)
            .where(
                SocialFinding.business_id == business.id,
                SocialFinding.dismissed_at.is_(None),
                SocialFinding.read_at.is_(None),
            )
        )
        or 0
    )
    posts = 0
    if watch_ids:
        posts = (
            db.scalar(
                select(func.count())
                .select_from(SocialPost)
                .where(SocialPost.discovered_by_watch_id.in_(watch_ids))
            )
            or 0
        )

    return SocialStatusOut(
        llm_enabled=get_llm_client().is_enabled,
        search_provider_configured=bool(settings.social_search_api_key),
        platforms=read_platforms(db, business),
        watches_enabled=sum(1 for watch in watch_rows if watch.enabled),
        watches_disabled=sum(1 for watch in watch_rows if not watch.enabled),
        findings_total=findings_total,
        unread_findings=unread,
        posts_collected=posts,
        last_collection_at=db.scalar(
            select(func.max(SocialWatch.last_collected_at)).where(
                SocialWatch.business_id == business.id
            )
        ),
    )
