"""Request and response shapes for social intelligence.

`PlatformOut` is the one worth reading twice. It carries `status`, `basis`
and `limitations` for every platform including the ones that cannot be
collected, because the brief's rule -- show a platform as unavailable and
explain the limitation rather than pretend to collect it -- is only keepable
if the explanation reaches the client.

`SocialFindingOut` splits `facts` from `interpretation` exactly as the
market-intelligence findings do, for the same reason: a reader must never
take the model's reading for what someone actually posted.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import Field

from app.db.models.enums import (
    FindingStance,
    ImpactLevel,
    SocialSentiment,
    SocialWatchKind,
    SocialWatchOrigin,
)
from app.schemas.common import ApiModel


class PlatformOut(ApiModel):
    """One platform, and the truth about what we can do with it."""

    key: str
    label: str
    status: str
    method: str
    checked_on: date
    basis: str
    limitations: str
    stores: list[str] = Field(default_factory=list)
    never_stores: list[str] = Field(default_factory=list)
    # True only when this platform can be collected right now: supported,
    # automated, and holding whatever key it needs.
    collectable: bool
    # Why not, when it is not. The UI shows this instead of an empty panel.
    unavailable_reason: str | None = None
    watch_count: int = 0


class WatchOut(ApiModel):
    id: uuid.UUID
    platform: str
    kind: SocialWatchKind
    value: str
    label: str
    reason: str | None = None
    subject: str | None = None
    origin: SocialWatchOrigin
    enabled: bool
    disabled_reason: str | None = None
    last_collected_at: datetime | None = None
    consecutive_failures: int = 0
    created_at: datetime


class WatchCreateIn(ApiModel):
    platform: str = Field(min_length=2, max_length=64)
    kind: SocialWatchKind
    value: str = Field(min_length=2, max_length=500)
    label: str | None = Field(default=None, max_length=200)
    reason: str | None = Field(default=None, max_length=500)
    subject: str | None = Field(default=None, max_length=200)


class SocialFactsOut(ApiModel):
    """Copied from the collected post. Nothing here was written by a model."""

    title: str
    platform: str
    source_url: str
    posted_at: datetime | None = None
    collected_at: datetime
    author_name: str | None = None
    author_handle: str | None = None
    source_name: str | None = None
    # The bounded excerpt we are permitted to keep, never the whole post.
    excerpt: str | None = None
    # How this row was obtained, so a compliance question has an answer.
    method: str | None = None


class SocialInterpretationOut(ApiModel):
    """Written by the model from the post above and the business profile."""

    summary: str
    category: str
    sentiment: SocialSentiment
    stance: FindingStance
    importance: float
    confidence: float | None = None
    impact_level: ImpactLevel
    business_impact: str | None = None
    recommended_action: str | None = None
    assumptions: list[str] = Field(default_factory=list)
    subject: str | None = None
    location: str | None = None
    producer: str
    model: str | None = None


class SocialFindingOut(ApiModel):
    id: uuid.UUID
    facts: SocialFactsOut
    interpretation: SocialInterpretationOut
    created_at: datetime
    read_at: datetime | None = None
    dismissed_at: datetime | None = None


class SocialFeedOut(ApiModel):
    items: list[SocialFindingOut]
    total: int
    limit: int
    offset: int


class CountOut(ApiModel):
    key: str
    label: str
    count: int


class SentimentPointOut(ApiModel):
    """One day's reading mix. Counts of findings, not of reactions.

    Named carefully: nothing here counts likes or shares, because none are
    collected. It is how many posts read positively, not how many people
    liked them.
    """

    day: date
    positive: int = 0
    negative: int = 0
    mixed: int = 0
    neutral: int = 0
    unclear: int = 0


class SocialTrendsOut(ApiModel):
    by_platform: list[CountOut] = Field(default_factory=list)
    by_category: list[CountOut] = Field(default_factory=list)
    by_subject: list[CountOut] = Field(default_factory=list)
    sentiment_by_day: list[SentimentPointOut] = Field(default_factory=list)
    # Subjects appearing more in the recent window than before it. Only
    # computed when there is enough history to compare; empty otherwise,
    # rather than presenting one day's data as a trend.
    emerging_subjects: list[CountOut] = Field(default_factory=list)
    window_days: int = 30


class CollectionRunOut(ApiModel):
    id: uuid.UUID
    platform: str
    status: str
    started_at: datetime
    finished_at: datetime | None = None
    items_seen: int
    items_new: int
    items_duplicate: int
    http_status: int | None = None
    note: str | None = None


class SocialStatusOut(ApiModel):
    llm_enabled: bool
    search_provider_configured: bool
    platforms: list[PlatformOut] = Field(default_factory=list)
    watches_enabled: int = 0
    watches_disabled: int = 0
    findings_total: int = 0
    unread_findings: int = 0
    posts_collected: int = 0
    last_collection_at: datetime | None = None


class SocialRunResultOut(ApiModel):
    """What a manual "collect now" actually did."""

    watches: int
    collected: int
    new_posts: int
    duplicates: int
    refused: int
    failed: int
    skipped: int
    findings_written: int
    note: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)


class SocialEventOut(ApiModel):
    """Several findings about one development, as one report.

    `finding_count`, `first_seen` and `last_seen` are the change-over-time
    part: five posts in an hour and five over a fortnight are different
    developments, and the dates are kept rather than collapsed into a count.
    """

    id: uuid.UUID
    subject: str | None = None
    category: str
    title: str
    summary: str
    stance: FindingStance
    impact_level: ImpactLevel
    importance: float
    finding_count: int
    first_seen: datetime
    last_seen: datetime
    alerted_at: datetime | None = None
    competitor_id: uuid.UUID | None = None
    competitor_name: str | None = None


class CompetitorActivityOut(ApiModel):
    """One competitor's activity over time, rather than a list of posts."""

    competitor_id: uuid.UUID | None = None
    name: str
    confirmed: bool = False
    findings: int = 0
    reports: int = 0
    last_seen: datetime | None = None
    # Counts per week, oldest first, so a reader can see a rival getting
    # louder rather than only that it was mentioned.
    weekly: list[int] = Field(default_factory=list)
    top_category: str | None = None
