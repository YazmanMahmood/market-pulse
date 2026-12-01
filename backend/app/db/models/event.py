"""Events derived from articles, and their match to each business."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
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

from app.db.base import (
    Base,
    JSONBType,
    UUIDPrimaryKeyMixin,
    UUIDType,
    str_enum,
    text_array,
)
from app.db.models.enums import EventDirection

if TYPE_CHECKING:
    from app.db.models.source import Article


class Event(UUIDPrimaryKeyMixin, Base):
    """A market event extracted from one article.

    The six nullable columns at the bottom are the LLM's output slots. The
    rule-based pipeline leaves them null and the UI must render correctly
    without them.
    """

    __tablename__ = "events"

    article_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType,
        ForeignKey("articles.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )

    title: Mapped[str] = mapped_column(Text, nullable=False)
    excerpt: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    region_keys: Mapped[list[str]] = mapped_column(text_array(64), nullable=False, default=list)
    matched_keywords: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict
    )

    # Which rule set produced this row, so a tagging change can be replayed
    # over old articles without guessing what the old output was.
    extractor_version: Mapped[str] = mapped_column(String(32), nullable=False, default="rules-1")

    # Catalog event-type key (`price_notification`, `supply_disruption`, ...).
    # Filled by the rule-based tagger from the phrases that matched, and used
    # to decide which tab the derived insight belongs on. Null when an article
    # matched a category but none of its event-type phrases.
    event_type: Mapped[str | None] = mapped_column(String(64))

    # The cross-industry business event, from `config/event_taxonomy.yaml`.
    # `event_type` above is the *industry's* name for what happened, so it
    # cannot be filtered on across the archive -- a price move is
    # `input_price_change` in construction and `fuel_price_change` in fuel.
    # This column is the axis that crosses them, and it is what the search
    # facets and the alert rules read. Null when neither the industry mapping
    # nor the taxonomy's own phrases matched, which is an honest outcome for
    # a background piece.
    event_taxonomy_key: Mapped[str | None] = mapped_column(String(64))

    # Which route decided it (`industry_map` or `phrases`) and the phrases
    # that did, so "why is this filed as a supply shortage?" is answerable
    # from the row. Same contract as `matched_keywords` above it.
    event_taxonomy_evidence: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict
    )

    # --- Reserved for the LLM step (nullable until then) -------------------
    direction: Mapped[EventDirection | None] = mapped_column(str_enum(EventDirection, 16))
    severity: Mapped[int | None] = mapped_column(Integer)
    summary: Mapped[str | None] = mapped_column(Text)
    why_it_matters: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    article: Mapped[Article] = relationship(back_populates="event")
    categories: Mapped[list[EventCategory]] = relationship(
        back_populates="event", cascade="all, delete-orphan"
    )
    inputs: Mapped[list[EventInput]] = relationship(
        back_populates="event", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_events_published_at", "published_at"),
        Index("ix_events_taxonomy_key", "event_taxonomy_key"),
        Index("ix_events_regions", "region_keys", postgresql_using="gin"),
    )

    def __repr__(self) -> str:
        return f"Event(id={self.id})"


class EventCategory(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "event_categories"

    event_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("events.id", ondelete="CASCADE"), nullable=False
    )
    category_key: Mapped[str] = mapped_column(String(64), nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    matched_terms: Mapped[list[str]] = mapped_column(text_array(190), nullable=False, default=list)

    event: Mapped[Event] = relationship(back_populates="categories")

    __table_args__ = (
        UniqueConstraint("event_id", "category_key", name="uq_event_categories_pair"),
        Index("ix_event_categories_key", "category_key"),
    )


class EventInput(UUIDPrimaryKeyMixin, Base):
    """Commodity / input a story touches (wheat, diesel, electricity tariff)."""

    __tablename__ = "event_inputs"

    event_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("events.id", ondelete="CASCADE"), nullable=False
    )
    input_key: Mapped[str] = mapped_column(String(64), nullable=False)
    matched_terms: Mapped[list[str]] = mapped_column(text_array(190), nullable=False, default=list)

    event: Mapped[Event] = relationship(back_populates="inputs")

    __table_args__ = (
        UniqueConstraint("event_id", "input_key", name="uq_event_inputs_pair"),
        Index("ix_event_inputs_key", "input_key"),
    )


class BusinessEventMatch(UUIDPrimaryKeyMixin, Base):
    """The feed. One row per (business, event) the matcher considered relevant."""

    __tablename__ = "business_event_matches"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("events.id", ondelete="CASCADE"), nullable=False
    )
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    # Why this surfaced: which category, inputs and regions matched. Shown in
    # the UI, and the only way to debug a feed that looks wrong.
    reasons: Mapped[dict[str, Any]] = mapped_column(JSONBType, nullable=False, default=dict)

    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("business_id", "event_id", name="uq_business_event_matches_pair"),
        Index("ix_business_event_matches_feed", "business_id", "score", "created_at"),
    )
