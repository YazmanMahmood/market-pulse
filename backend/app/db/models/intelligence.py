"""Intelligence: the insights, recommendations and alerts a user actually reads.

An `Insight` is the single shape behind opportunities, risks, cost changes and
regulatory updates. They differ by `category` and by which optional columns are
filled, not by table: the classifier assigns one label per item, and a UI tab
is a filtered query rather than a separate pipeline.

Every row carries `origin`. Rows generated to make the product explorable
before ingestion exists are marked `SAMPLE`, surfaced as such by the API and
labelled in the UI. Nothing fabricated is ever presented as real.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONBType, TimestampMixin, UUIDPrimaryKeyMixin, UUIDType, str_enum
from app.db.models.enums import (
    AlertChannel,
    AlertStatus,
    DataOrigin,
    ImpactLevel,
    IndicatorKind,
    InsightCategory,
    MessageRole,
)


class Insight(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One piece of classified, business-relevant intelligence."""

    __tablename__ = "insights"

    # Null means the insight is market-wide and matched to businesses through
    # `insight_matches`; a value means it was generated for one business only.
    business_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE")
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("events.id", ondelete="SET NULL")
    )

    category: Mapped[InsightCategory] = mapped_column(
        str_enum(InsightCategory, 32),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    why_it_matters: Mapped[str | None] = mapped_column(Text)

    impact_level: Mapped[ImpactLevel] = mapped_column(
        str_enum(ImpactLevel, 16),
        nullable=False,
        default=ImpactLevel.MEDIUM,
    )
    # 0..1. The analyst refuses to assert anything below the floor in config.
    confidence: Mapped[float | None] = mapped_column(Float)

    source_name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    category_key: Mapped[str | None] = mapped_column(String(64))
    region_keys: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    input_keys: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)

    # The cross-industry business event, copied from the event this insight
    # was built from. Denormalised deliberately: search filters and alert
    # rules read it on every query, `event_id` is nullable and is cleared
    # when an event is deleted, and a consolidated insight keeps the
    # classification of the write-up that carried one even after the row it
    # came from is gone.
    event_taxonomy_key: Mapped[str | None] = mapped_column(String(64))

    # Opportunity-only, null elsewhere.
    opportunity_deadline: Mapped[date | None] = mapped_column(Date)
    opportunity_reference: Mapped[str | None] = mapped_column(String(120))
    estimated_value_pkr: Mapped[float | None] = mapped_column(Numeric(16, 2))

    # Never a verified figure. Prose that states its own assumptions, shown
    # with an explicit "estimate" label in the UI.
    financial_impact_note: Mapped[str | None] = mapped_column(Text)

    # The structured counterpart to the note: direction, magnitude band, and
    # the assumptions the estimate rests on. Structured rather than prose so
    # the UI can show the assumptions next to the number instead of burying
    # them, and so a prompt change can be re-run against the same inputs.
    # Null for every rules-produced row -- only the LLM analyst fills it.
    financial_impact: Mapped[dict[str, Any] | None] = mapped_column(JSONBType)

    recommended_actions: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    evidence: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    origin: Mapped[DataOrigin] = mapped_column(
        str_enum(DataOrigin, 16),
        nullable=False,
        default=DataOrigin.LIVE,
    )
    # Which analyser produced this, so output can be regenerated after a
    # prompt or rule change without guessing what the old version did.
    producer: Mapped[str] = mapped_column(String(64), nullable=False, default="rules-1")

    matches: Mapped[list[InsightMatch]] = relationship(
        back_populates="insight", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_insights_category_published", "category", "published_at"),
        Index("ix_insights_business", "business_id"),
        Index("ix_insights_producer", "producer"),
        Index("ix_insights_taxonomy_published", "event_taxonomy_key", "published_at"),
    )

    def __repr__(self) -> str:
        return f"Insight(id={self.id}, category={self.category!r})"


class InsightMatch(UUIDPrimaryKeyMixin, Base):
    """Why a market-wide insight reached a particular business."""

    __tablename__ = "insight_matches"

    insight_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("insights.id", ondelete="CASCADE"), nullable=False
    )
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )

    # 0..1, used to order the feed. Relevance beats recency.
    relevance: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    reasons: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    insight: Mapped[Insight] = relationship(back_populates="matches")

    __table_args__ = (
        UniqueConstraint("insight_id", "business_id", name="uq_insight_matches_pair"),
        Index("ix_insight_matches_business_relevance", "business_id", "relevance"),
    )


class Recommendation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A daily action, always traceable back to the insights behind it."""

    __tablename__ = "recommendations"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    for_date: Mapped[date] = mapped_column(Date, nullable=False)

    title: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=3)

    # Insight ids this was derived from. A recommendation with no supporting
    # evidence is not shown.
    insight_ids: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    origin: Mapped[DataOrigin] = mapped_column(
        str_enum(DataOrigin, 16),
        nullable=False,
        default=DataOrigin.LIVE,
    )
    producer: Mapped[str] = mapped_column(String(64), nullable=False, default="rules-1")

    __table_args__ = (Index("ix_recommendations_business_date", "business_id", "for_date"),)


class MarketIndicator(UUIDPrimaryKeyMixin, Base):
    """A tracked series: USD/PKR, HSD price, CPI, policy rate, cement bag."""

    __tablename__ = "market_indicators"

    key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    label_ur: Mapped[str | None] = mapped_column(String(120))
    kind: Mapped[IndicatorKind] = mapped_column(
        str_enum(IndicatorKind, 24),
        nullable=False,
    )
    unit: Mapped[str] = mapped_column(String(32), nullable=False)

    # Which categories care about this series, so a business only sees its own.
    category_keys: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    source_name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text)
    # False when no provider is configured; the UI says "integration pending"
    # rather than drawing an empty chart.
    is_live: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    values: Mapped[list[IndicatorValue]] = relationship(
        back_populates="indicator", cascade="all, delete-orphan"
    )


class IndicatorValue(UUIDPrimaryKeyMixin, Base):
    """One observation. Unique per indicator per day."""

    __tablename__ = "indicator_values"

    indicator_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("market_indicators.id", ondelete="CASCADE"), nullable=False
    )
    observed_on: Mapped[date] = mapped_column(Date, nullable=False)
    value: Mapped[float] = mapped_column(Numeric(16, 4), nullable=False)

    origin: Mapped[DataOrigin] = mapped_column(
        str_enum(DataOrigin, 16),
        nullable=False,
        default=DataOrigin.LIVE,
    )

    indicator: Mapped[MarketIndicator] = relationship(back_populates="values")

    __table_args__ = (
        UniqueConstraint("indicator_id", "observed_on", name="uq_indicator_values_day"),
        Index("ix_indicator_values_series", "indicator_id", "observed_on"),
    )


class AlertPreference(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Per-business alert settings. One row per channel."""

    __tablename__ = "alert_preferences"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[AlertChannel] = mapped_column(
        str_enum(AlertChannel, 16),
        nullable=False,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Only fire for insights at or above this level.
    min_impact: Mapped[ImpactLevel] = mapped_column(
        str_enum(ImpactLevel, 16),
        nullable=False,
        default=ImpactLevel.HIGH,
    )
    categories: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    destination: Mapped[str | None] = mapped_column(String(200))

    __table_args__ = (
        UniqueConstraint("business_id", "channel", name="uq_alert_preferences_channel"),
    )


class Alert(UUIDPrimaryKeyMixin, Base):
    """A fired alert. Delivery state is tracked per row."""

    __tablename__ = "alerts"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    insight_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("insights.id", ondelete="CASCADE")
    )

    channel: Mapped[AlertChannel] = mapped_column(
        str_enum(AlertChannel, 16),
        nullable=False,
        default=AlertChannel.IN_APP,
    )
    status: Mapped[AlertStatus] = mapped_column(
        str_enum(AlertStatus, 16),
        nullable=False,
        default=AlertStatus.PENDING,
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why delivery failed, for channels that can fail. Never the payload.
    failure_reason: Mapped[str | None] = mapped_column(String(300))

    __table_args__ = (Index("ix_alerts_business_status", "business_id", "status"),)


class Conversation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A thread with the AI analyst."""

    __tablename__ = "conversations"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="New conversation")

    messages: Mapped[list[ChatMessage]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="ChatMessage.created_at",
    )

    __table_args__ = (Index("ix_conversations_business", "business_id"),)


class ChatMessage(UUIDPrimaryKeyMixin, Base):
    """One turn. Assistant turns carry the insight ids they cited."""

    __tablename__ = "chat_messages"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[MessageRole] = mapped_column(
        str_enum(MessageRole, 16),
        nullable=False,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)

    # Citations are stored, not re-derived: an answer must stay checkable
    # even after the underlying feed moves on.
    citations: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    # True when the analyst declined for lack of evidence, so the refusal
    # rate is measurable rather than anecdotal.
    insufficient_evidence: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    model: Mapped[str | None] = mapped_column(String(64))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")

    __table_args__ = (Index("ix_chat_messages_conversation", "conversation_id", "created_at"),)
