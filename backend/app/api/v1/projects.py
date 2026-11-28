"""Project announcements, per-business impact, and competitor tracking.

Tenant isolation
----------------
`project_announcements` rows are public facts and are returned to every
signed-in business unchanged — the same motorway was announced for everyone.
What is private is the *impact*: every impact read is filtered on the
business resolved from the access token, and no endpoint accepts a business
id. Competitors are entirely private, so each competitor query is filtered
the same way and a mismatched id is a 404, not an empty list.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser, DbDep
from app.core.errors import ConflictError, NotFoundError
from app.db.models.business import Business
from app.db.models.competitor import Competitor, CompetitorMention
from app.db.models.enums import BusinessImpact, CompetitorSource, ProjectStatus
from app.db.models.projects import ProjectAnnouncement, ProjectImpact
from app.db.models.source import Article, Source
from app.db.models.user import User
from app.pipeline.competitors import normalise_name
from app.schemas.projects import (
    CompetitorCreateIn,
    CompetitorDetailOut,
    CompetitorMentionOut,
    CompetitorOut,
    ProjectImpactOut,
    ProjectOut,
    ProjectPageOut,
    ProjectSummaryOut,
    ProjectWithImpactOut,
)

router = APIRouter(prefix="/projects", tags=["projects"])
competitors_router = APIRouter(prefix="/competitors", tags=["competitors"])


def _business_or_404(session: Session, user: User) -> Business:
    """Resolve the caller's own business. No endpoint accepts a business id."""
    business: Business | None = session.scalar(
        select(Business).where(Business.owner_user_id == user.id)
    )
    if business is None:
        raise NotFoundError("no business profile yet")
    return business


def _impacts_for(session: Session, business_id: uuid.UUID) -> dict[uuid.UUID, ProjectImpact]:
    rows = session.execute(
        select(ProjectImpact).where(ProjectImpact.business_id == business_id)
    ).scalars()
    return {row.project_id: row for row in rows}


@router.get("", response_model=ProjectPageOut)
def list_projects(
    user: CurrentUser,
    session: DbDep,
    project_status: Annotated[ProjectStatus | None, Query(alias="status")] = None,
    category: Annotated[str | None, Query(max_length=64)] = None,
    city: Annotated[str | None, Query(max_length=64)] = None,
    impact: Annotated[BusinessImpact | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ProjectPageOut:
    """Announced projects, each carrying this business's own impact reading."""
    business = _business_or_404(session, user)
    impacts = _impacts_for(session, business.id)

    stmt = select(ProjectAnnouncement)
    if project_status:
        stmt = stmt.where(ProjectAnnouncement.status == project_status)
    if category:
        stmt = stmt.where(ProjectAnnouncement.project_category == category)
    if city:
        stmt = stmt.where(ProjectAnnouncement.city_key == city)
    if impact:
        relevant = [pid for pid, row in impacts.items() if row.impact == impact]
        stmt = stmt.where(ProjectAnnouncement.id.in_(relevant or [uuid.uuid4()]))

    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = session.execute(
        stmt.order_by(ProjectAnnouncement.announced_on.desc().nullslast())
        .limit(limit)
        .offset(offset)
    ).scalars()

    return ProjectPageOut(
        items=[
            ProjectWithImpactOut(
                project=ProjectOut.model_validate(project),
                impact=(
                    ProjectImpactOut.model_validate(impacts[project.id])
                    if project.id in impacts
                    else None
                ),
            )
            for project in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/summary", response_model=ProjectSummaryOut)
def project_summary(user: CurrentUser, session: DbDep) -> ProjectSummaryOut:
    business = _business_or_404(session, user)
    impacts = _impacts_for(session, business.id)

    by_status: dict[str, int] = {}
    for value, count in session.execute(
        select(ProjectAnnouncement.status, func.count()).group_by(ProjectAnnouncement.status)
    ).all():
        by_status[value.value if hasattr(value, "value") else str(value)] = count

    counts = dict.fromkeys(("positive", "negative", "mixed", "neutral"), 0)
    for row in impacts.values():
        counts[row.impact.value] += 1

    return ProjectSummaryOut(
        total=session.scalar(select(func.count()).select_from(ProjectAnnouncement)) or 0,
        by_status=by_status,
        opportunities=counts["positive"],
        threats=counts["negative"],
        mixed=counts["mixed"],
        neutral=counts["neutral"],
        assessed=len(impacts),
    )


@router.get("/{project_id}", response_model=ProjectWithImpactOut)
def get_project(user: CurrentUser, session: DbDep, project_id: uuid.UUID) -> ProjectWithImpactOut:
    business = _business_or_404(session, user)
    project = session.get(ProjectAnnouncement, project_id)
    if project is None:
        raise NotFoundError("project not found")

    impact = session.scalar(
        select(ProjectImpact).where(
            ProjectImpact.project_id == project_id,
            ProjectImpact.business_id == business.id,
        )
    )
    return ProjectWithImpactOut(
        project=ProjectOut.model_validate(project),
        impact=ProjectImpactOut.model_validate(impact) if impact else None,
    )


# --------------------------------------------------------------------------
# Competitors (private to one business)
# --------------------------------------------------------------------------


def _with_counts(session: Session, rows: list[Competitor]) -> list[CompetitorOut]:
    counts = dict(
        session.execute(
            select(CompetitorMention.competitor_id, func.count()).group_by(
                CompetitorMention.competitor_id
            )
        ).all()
    )
    out: list[CompetitorOut] = []
    for row in rows:
        model = CompetitorOut.model_validate(row)
        out.append(model.model_copy(update={"mention_count": counts.get(row.id, 0)}))
    return out


@competitors_router.get("", response_model=list[CompetitorOut])
def list_competitors(
    user: CurrentUser,
    session: DbDep,
    include_dismissed: Annotated[bool, Query()] = False,
) -> list[CompetitorOut]:
    business = _business_or_404(session, user)
    stmt = select(Competitor).where(Competitor.business_id == business.id)
    if not include_dismissed:
        stmt = stmt.where(Competitor.dismissed.is_(False))
    rows = list(session.execute(stmt.order_by(Competitor.name)).scalars())
    return _with_counts(session, rows)


@competitors_router.post("", response_model=CompetitorOut, status_code=status.HTTP_201_CREATED)
def add_competitor(user: CurrentUser, session: DbDep, payload: CompetitorCreateIn) -> CompetitorOut:
    """Add a competitor by hand.

    Manual entry is the only way a competitor enters the system: see
    `app/pipeline/competitors.py` for why nothing is auto-discovered.
    """
    business = _business_or_404(session, user)
    normalised = normalise_name(payload.name)

    duplicate = session.scalar(
        select(Competitor).where(
            Competitor.business_id == business.id,
            Competitor.name_normalized == normalised,
        )
    )
    if duplicate is not None:
        raise ConflictError(f"{payload.name!r} is already tracked")

    competitor = Competitor(
        business_id=business.id,
        name=payload.name.strip(),
        name_normalized=normalised,
        discovery_source=CompetitorSource.MANUAL,
        city_key=payload.city_key or business.city_key,
        category_key=payload.category_key or business.category_key,
        address=payload.address,
        # Hand-entered means the owner has already decided.
        confirmed=True,
    )
    session.add(competitor)
    session.flush()
    return _with_counts(session, [competitor])[0]


@competitors_router.get("/{competitor_id}", response_model=CompetitorDetailOut)
def get_competitor(
    user: CurrentUser, session: DbDep, competitor_id: uuid.UUID
) -> CompetitorDetailOut:
    """A competitor and every sourced mention of it that was collected."""
    business = _business_or_404(session, user)
    competitor = session.scalar(
        select(Competitor).where(
            Competitor.id == competitor_id, Competitor.business_id == business.id
        )
    )
    if competitor is None:
        raise NotFoundError("competitor not found")

    rows = session.execute(
        select(CompetitorMention, Article, Source)
        .join(Article, Article.id == CompetitorMention.article_id)
        .join(Source, Source.id == Article.source_id)
        .where(CompetitorMention.competitor_id == competitor.id)
        .order_by(Article.published_at.desc().nullslast())
        .limit(50)
    ).all()

    return CompetitorDetailOut(
        competitor=_with_counts(session, [competitor])[0],
        mentions=[
            CompetitorMentionOut(
                id=mention.id,
                matched_text=mention.matched_text,
                context=mention.context,
                article_title=article.title,
                article_url=article.url,
                source_name=source.name,
                published_at=article.published_at,
            )
            for mention, article, source in rows
        ],
    )


@competitors_router.post("/{competitor_id}/dismiss", response_model=CompetitorOut)
def dismiss_competitor(
    user: CurrentUser, session: DbDep, competitor_id: uuid.UUID
) -> CompetitorOut:
    business = _business_or_404(session, user)
    competitor = session.scalar(
        select(Competitor).where(
            Competitor.id == competitor_id, Competitor.business_id == business.id
        )
    )
    if competitor is None:
        raise NotFoundError("competitor not found")
    competitor.dismissed = True
    competitor.confirmed = False
    session.flush()
    return _with_counts(session, [competitor])[0]
