"""Publicly announced projects, and what each one means for one business.

Two tables, and the split between them is the multi-tenant rule in physical
form:

`ProjectAnnouncement` is a **public fact** — a motorway section approved, a
plant announced, a housing scheme launched. It is stored once and shared by
every tenant, because it is the same event for all of them.

`ProjectImpact` is **private analysis** — what that project means for one
registered business. The same motorway is demand for a transport operator,
competition for a rival contractor, and nothing at all for a software house,
so the assessment is per business and never shared.

Nothing here is invented. A project row exists only because a collected
article announced it, and `article_id` points back at that article; the
impact rows are model-written and say so through `producer`.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONBType, TimestampMixin, UUIDPrimaryKeyMixin, UUIDType, str_enum
from app.db.models.enums import BusinessImpact, DataOrigin, ImpactLevel, ProjectStatus


class ProjectAnnouncement(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One publicly announced project or investment. Shared across tenants."""

    __tablename__ = "project_announcements"

    title: Mapped[str] = mapped_column(Text, nullable=False)
    # Who announced it. Null when the report never names an organisation --
    # better than guessing one.
    organisation: Mapped[str | None] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(Text, nullable=False)

    # Config-driven industry key, same vocabulary as the business categories.
    project_category: Mapped[str | None] = mapped_column(String(64))
    city_key: Mapped[str | None] = mapped_column(String(64))
    region_keys: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    status: Mapped[ProjectStatus] = mapped_column(
        str_enum(ProjectStatus, 24), nullable=False, default=ProjectStatus.ANNOUNCED
    )
    announced_on: Mapped[date | None] = mapped_column(Date)

    # Only set when the report states a figure. The raw phrase is kept too,
    # because "Rs 36 billion" and "$500 million" are not the same claim and
    # converting one into the other would be inventing a rate.
    investment_amount: Mapped[float | None] = mapped_column(Numeric(18, 2))
    investment_currency: Mapped[str | None] = mapped_column(String(8))
    investment_text: Mapped[str | None] = mapped_column(String(200))
    size_text: Mapped[str | None] = mapped_column(String(200))
    timeline_text: Mapped[str | None] = mapped_column(String(200))

    source_name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    article_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("articles.id", ondelete="SET NULL")
    )

    # Digest of the normalised title, organisation and location. A second
    # newspaper writing up the same announcement collapses onto one row.
    dedupe_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)

    origin: Mapped[DataOrigin] = mapped_column(
        str_enum(DataOrigin, 16), nullable=False, default=DataOrigin.LIVE
    )
    producer: Mapped[str] = mapped_column(String(64), nullable=False, default="llm-1")

    impacts: Mapped[list[ProjectImpact]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_projects_category_announced", "project_category", "announced_on"),
        Index("ix_projects_city", "city_key"),
        Index("ix_projects_status", "status"),
    )

    def __repr__(self) -> str:
        return f"ProjectAnnouncement(id={self.id}, title={self.title[:40]!r})"


class ProjectImpact(UUIDPrimaryKeyMixin, Base):
    """What one project means for one business. Private to that tenant."""

    __tablename__ = "project_impacts"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("project_announcements.id", ondelete="CASCADE"), nullable=False
    )
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )

    impact: Mapped[BusinessImpact] = mapped_column(
        str_enum(BusinessImpact, 16), nullable=False, default=BusinessImpact.NEUTRAL
    )
    impact_level: Mapped[ImpactLevel] = mapped_column(
        str_enum(ImpactLevel, 16), nullable=False, default=ImpactLevel.LOW
    )

    # Why. Required: an assessment with no stated reasoning is a verdict the
    # reader cannot check.
    reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    affected_operations: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    opportunities: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    risks: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    recommended_actions: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    confidence: Mapped[float | None] = mapped_column(Float)
    producer: Mapped[str] = mapped_column(String(64), nullable=False, default="llm-1")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    project: Mapped[ProjectAnnouncement] = relationship(back_populates="impacts")

    __table_args__ = (
        UniqueConstraint("project_id", "business_id", name="uq_project_impacts_pair"),
        Index("ix_project_impacts_business", "business_id", "impact_level"),
    )

    def __repr__(self) -> str:
        return f"ProjectImpact(project={self.project_id}, business={self.business_id})"
