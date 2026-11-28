"""Response models for project announcements, impacts and competitors.

The split matters: `ProjectOut` is a public fact shared by every tenant,
`ProjectImpactOut` is one business's private reading of it. They are
separate models so a handler cannot accidentally serialise another tenant's
assessment onto a shared row.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.db.models.enums import (
    BusinessImpact,
    CompetitorSource,
    DataOrigin,
    ImpactLevel,
    ProjectStatus,
)


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RecommendedActionOut(ApiModel):
    action: str
    rationale: str | None = None
    urgency: str | None = None


class ProjectOut(ApiModel):
    id: uuid.UUID
    title: str
    organisation: str | None = None
    summary: str
    project_category: str | None = None
    city_key: str | None = None
    region_keys: list[str] = Field(default_factory=list)

    # announced / proposed / approved / tendered / under_construction /
    # completed. A proposal is not a project under way, and the UI says which.
    status: ProjectStatus
    announced_on: date | None = None

    # Present only when the report stated a figure. `investment_text` is the
    # phrase as printed; nothing is currency-converted.
    investment_amount: float | None = None
    investment_currency: str | None = None
    investment_text: str | None = None
    size_text: str | None = None
    timeline_text: str | None = None

    source_name: str
    source_url: str
    origin: DataOrigin
    producer: str
    created_at: datetime


class ProjectImpactOut(ApiModel):
    """Model-written analysis for one business. Never presented as fact."""

    id: uuid.UUID
    impact: BusinessImpact
    impact_level: ImpactLevel
    reasoning: str
    affected_operations: list[str] = Field(default_factory=list)
    opportunities: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    recommended_actions: list[RecommendedActionOut] = Field(default_factory=list)
    confidence: float | None = None
    producer: str
    created_at: datetime


class ProjectWithImpactOut(ApiModel):
    project: ProjectOut
    # Null when the analyst has not reached this project for this business yet.
    impact: ProjectImpactOut | None = None


class ProjectPageOut(ApiModel):
    items: list[ProjectWithImpactOut]
    total: int
    limit: int
    offset: int


class CompetitorMentionOut(ApiModel):
    id: uuid.UUID
    matched_text: str
    context: str | None = None
    article_title: str | None = None
    article_url: str | None = None
    source_name: str | None = None
    published_at: datetime | None = None


class CompetitorOut(ApiModel):
    id: uuid.UUID
    name: str
    discovery_source: CompetitorSource
    city_key: str | None = None
    category_key: str | None = None
    address: str | None = None
    confirmed: bool
    dismissed: bool
    mention_count: int = 0
    created_at: datetime


class CompetitorDetailOut(ApiModel):
    competitor: CompetitorOut
    mentions: list[CompetitorMentionOut] = Field(default_factory=list)


class CompetitorCreateIn(BaseModel):
    """Manual entry. The owner names the competitor; nothing is inferred."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=200)
    city_key: str | None = Field(default=None, max_length=64)
    category_key: str | None = Field(default=None, max_length=64)
    address: str | None = Field(default=None, max_length=500)


class ProjectSummaryOut(ApiModel):
    total: int
    by_status: dict[str, int] = Field(default_factory=dict)
    opportunities: int
    threats: int
    mixed: int
    neutral: int
    assessed: int
