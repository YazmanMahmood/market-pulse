"""Social intelligence: what to watch, what was collected, what it means.

Four tables, and the split follows the same rule as the rest of the schema.

`SocialWatch` is **per tenant**: the channels, hashtags and queries derived
from one business's intelligence configuration, plus anything its owner added
by hand. One business watching a competitor's YouTube channel tells you
nothing about another business.

`SocialPost` is a **public fact, stored once**. A competitor's product
announcement is the same post whoever reads it, so it is deduplicated on the
canonical URL and shared. What it holds is deliberately thin: a title, a
bounded excerpt, the author, the date and the link. Not the post body -- see
`excerpt` below.

`SocialFinding` is **private analysis**, one row per business per post, with
the collected columns and the written columns kept apart exactly as
`intelligence_findings` does. A post about a cement price rise is a threat to
a builder and noise to a software house.

`SocialCollectionRun` is one connector pass: what it asked for, what came
back, and why it stopped. A connector that was refused by robots.txt or
disabled by a platform's terms leaves a row saying so, because a source that
silently stops producing is indistinguishable from a quiet market.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONBType, TimestampMixin, UUIDPrimaryKeyMixin, UUIDType, str_enum
from app.db.models.enums import (
    FindingStance,
    ImpactLevel,
    SocialSentiment,
    SocialWatchKind,
    SocialWatchOrigin,
)


class SocialWatch(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One thing a business watches on one platform."""

    __tablename__ = "social_watches"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )

    # Validated against config/social.yaml at write time, not by a database
    # enum: adding a platform must not need a migration, and removing one
    # must not orphan rows that record what used to be watched.
    platform: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[SocialWatchKind] = mapped_column(str_enum(SocialWatchKind, 16), nullable=False)

    # What to watch: a YouTube channel id, a hashtag without the '#', a
    # feed URL, a search phrase, or a pasted link for a manual entry.
    value: Mapped[str] = mapped_column(String(500), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)

    # Why this is being watched, in the owner's terms: "competitor named in
    # your profile", "your largest expense". Shown in the UI so a watch is
    # never unexplained, and written by whatever created it.
    reason: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[SocialWatchOrigin] = mapped_column(
        str_enum(SocialWatchOrigin, 16), nullable=False, default=SocialWatchOrigin.CONFIG
    )
    # Which competitor, commodity or topic this watch came from, so findings
    # can be grouped by it without re-deriving the link.
    subject: Mapped[str | None] = mapped_column(String(200))

    # The competitor this watch is about, when it is about one. Set when the
    # watch was derived from a named competitor, so findings can be grouped
    # by rival without re-deriving the link from a string each time.
    competitor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("competitors.id", ondelete="SET NULL")
    )

    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Set when a platform refuses us -- robots.txt, a 403, a terms change.
    # A disabled watch keeps its reason so the UI can say what happened
    # rather than quietly showing nothing.
    disabled_reason: Mapped[str | None] = mapped_column(String(400))
    last_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint("business_id", "platform", "value", name="uq_social_watches_target"),
        Index("ix_social_watches_business", "business_id", "enabled"),
    )

    def __repr__(self) -> str:
        return f"SocialWatch(platform={self.platform!r}, value={self.value[:40]!r})"


class SocialPost(UUIDPrimaryKeyMixin, Base):
    """One collected public item. Shared between tenants, stored once.

    **What is deliberately absent**: engagement metrics. Likes, shares,
    follower counts and view counts are not collected, because none of the
    compliant interfaces supply them and inventing them would be the exact
    fabrication this product refuses. A column that is always null invites a
    future reader to fill it, so there is no column.
    """

    __tablename__ = "social_posts"

    platform: Mapped[str] = mapped_column(String(64), nullable=False)
    # How this row was obtained, copied from the platform registry. Kept per
    # row so a compliance question about historical data can be answered
    # even after the registry changes.
    method: Mapped[str] = mapped_column(String(32), nullable=False)

    url: Mapped[str] = mapped_column(Text, nullable=False)
    # sha256 of the canonicalised URL. The dedupe key, and unique: the same
    # video found through two different businesses' watches is one row.
    url_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    # Platform-native id where there is one (a YouTube video id, a Mastodon
    # status id). Null for a plain web page.
    external_id: Mapped[str | None] = mapped_column(String(190))

    title: Mapped[str | None] = mapped_column(Text)
    # A BOUNDED excerpt, never the whole post. Capped by
    # `excerpt_chars` in config/social.yaml and truncated on a word boundary
    # by the connector base class. Storing whole posts would be copying
    # someone else's copyrighted text at scale for no added value: a finding
    # quotes a line and links to the original.
    excerpt: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(8))

    author_name: Mapped[str | None] = mapped_column(String(200))
    author_handle: Mapped[str | None] = mapped_column(String(200))
    # The instance, channel or site this came from, for attribution.
    source_name: Mapped[str | None] = mapped_column(String(200))

    # What the platform said. Never backfilled with "now": a post with no
    # stated date is stored with none, and the UI says "date not published".
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # The watch that first surfaced this, for provenance. SET NULL rather
    # than CASCADE: deleting a watch must not delete the evidence behind
    # findings already written from it.
    discovered_by_watch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("social_watches.id", ondelete="SET NULL")
    )

    findings: Mapped[list[SocialFinding]] = relationship(
        back_populates="post", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_social_posts_platform_collected", "platform", "collected_at"),
        Index("ix_social_posts_posted", "posted_at"),
    )

    def __repr__(self) -> str:
        return f"SocialPost(platform={self.platform!r}, url={self.url[:50]!r})"


class SocialFinding(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """What one collected post means for one business."""

    __tablename__ = "social_findings"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    post_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("social_posts.id", ondelete="CASCADE"), nullable=False
    )
    watch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("social_watches.id", ondelete="SET NULL")
    )

    # --- Collected: copied from the post row, never written by the model ---
    title: Mapped[str] = mapped_column(Text, nullable=False)
    platform: Mapped[str] = mapped_column(String(64), nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # --- Interpretation: everything the model concluded --------------------
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(48), nullable=False)
    sentiment: Mapped[SocialSentiment] = mapped_column(
        str_enum(SocialSentiment, 16), nullable=False, default=SocialSentiment.NEUTRAL
    )
    stance: Mapped[FindingStance] = mapped_column(
        str_enum(FindingStance, 16), nullable=False, default=FindingStance.NEUTRAL
    )
    importance: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    confidence: Mapped[float | None] = mapped_column(Float)
    impact_level: Mapped[ImpactLevel] = mapped_column(
        str_enum(ImpactLevel, 16), nullable=False, default=ImpactLevel.LOW
    )

    business_impact: Mapped[str | None] = mapped_column(Text)
    recommended_action: Mapped[str | None] = mapped_column(Text)
    assumptions: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    # Which competitor, commodity or topic this is about, and where.
    subject: Mapped[str | None] = mapped_column(String(200))
    location: Mapped[str | None] = mapped_column(String(120))
    competitor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("competitors.id", ondelete="SET NULL")
    )
    # The grouped report this finding belongs to, if any. Several posts about
    # one competitor announcement are one event, and the alert fires for the
    # event rather than for each post.
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("social_events.id", ondelete="SET NULL")
    )

    producer: Mapped[str] = mapped_column(String(64), nullable=False, default="groq-social-1")
    model: Mapped[str | None] = mapped_column(String(64))

    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    post: Mapped[SocialPost] = relationship(back_populates="findings")

    __table_args__ = (
        # One reading per business per post. A second pass over the same post
        # does not re-analyse it, and does not pay for it again.
        UniqueConstraint("business_id", "post_id", name="uq_social_findings_pair"),
        Index("ix_social_findings_business_created", "business_id", "created_at"),
        Index("ix_social_findings_importance", "business_id", "importance"),
    )

    def __repr__(self) -> str:
        return f"SocialFinding(business_id={self.business_id}, platform={self.platform!r})"


class SocialCollectionRun(UUIDPrimaryKeyMixin, Base):
    """One connector pass, successful or not."""

    __tablename__ = "social_collection_runs"

    business_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE")
    )
    watch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("social_watches.id", ondelete="SET NULL")
    )
    platform: Mapped[str] = mapped_column(String(64), nullable=False)

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # "ok", "empty", "refused", "failed", "skipped". Plain text rather than an
    # enum: the set grows with each connector and a CHECK constraint on it
    # would be a migration per outcome.
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ok")
    items_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_new: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_duplicate: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    http_status: Mapped[int | None] = mapped_column(Integer)

    # Why it did not collect, in prose a user can read. Never a stack trace.
    note: Mapped[str | None] = mapped_column(String(400))

    __table_args__ = (
        Index("ix_social_runs_platform_started", "platform", "started_at"),
        Index("ix_social_runs_business", "business_id", "started_at"),
    )

    def __repr__(self) -> str:
        return f"SocialCollectionRun(platform={self.platform!r}, status={self.status!r})"


class SocialEvent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Several findings about one thing, as a single intelligence report.

    The unit a person should read. Five posts about one competitor opening a
    plant are one development, and alerting on each would train the reader to
    ignore alerts -- which is the failure mode this table exists to prevent.

    Grouping is by (business, competitor-or-subject, category) inside a
    window. `first_seen` and `last_seen` are what make this a story rather
    than a snapshot: a topic that keeps producing posts for a fortnight is a
    different thing from one that produced five in an hour, and the dashboard
    can show which.
    """

    __tablename__ = "social_events"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    competitor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("competitors.id", ondelete="SET NULL")
    )

    # Normalised (subject, category) key. The grouping identity, scoped to
    # the business so two tenants watching the same rival keep their own.
    group_key: Mapped[str] = mapped_column(String(300), nullable=False)
    subject: Mapped[str | None] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(48), nullable=False)

    title: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)

    stance: Mapped[FindingStance] = mapped_column(
        str_enum(FindingStance, 16), nullable=False, default=FindingStance.NEUTRAL
    )
    impact_level: Mapped[ImpactLevel] = mapped_column(
        str_enum(ImpactLevel, 16), nullable=False, default=ImpactLevel.LOW
    )
    # The highest importance among its findings, so the feed can rank events
    # against each other.
    importance: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    finding_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # Set once an alert has fired, so a growing event does not re-alert on
    # every new post that joins it.
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("business_id", "group_key", name="uq_social_events_group"),
        Index("ix_social_events_business_seen", "business_id", "last_seen"),
    )

    def __repr__(self) -> str:
        return f"SocialEvent(business_id={self.business_id}, key={self.group_key[:40]!r})"
