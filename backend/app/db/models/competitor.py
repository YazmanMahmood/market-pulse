"""Competitors (discovered or hand-entered) and their news mentions."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum
from app.db.models.enums import CompetitorSource


class Competitor(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A competitor tracked by one business.

    OSM coverage of Pakistani small businesses is thin, so manually added
    rows are the expected majority, not an edge case: everything below
    except `external_ref` and the coordinates is user-suppliable.
    """

    __tablename__ = "competitors"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)

    # Casefolded, punctuation-stripped form used for article matching.
    name_normalized: Mapped[str] = mapped_column(String(200), nullable=False)

    discovery_source: Mapped[CompetitorSource] = mapped_column(
        str_enum(CompetitorSource, 16),
        nullable=False,
        default=CompetitorSource.MANUAL,
    )
    # Provider-scoped identity, e.g. "osm:node/123456789". Lets a re-run of
    # discovery recognise what it already suggested.
    external_ref: Mapped[str | None] = mapped_column(String(190))

    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    address: Mapped[str | None] = mapped_column(Text)
    city_key: Mapped[str | None] = mapped_column(String(64))
    category_key: Mapped[str | None] = mapped_column(String(64))

    # Suggestions start unconfirmed and stay out of the dashboard until the
    # owner accepts them.
    confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    dismissed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    mentions: Mapped[list[CompetitorMention]] = relationship(
        back_populates="competitor", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("business_id", "external_ref", name="uq_competitors_business_ref"),
        Index("ix_competitors_business", "business_id", "confirmed"),
        Index("ix_competitors_name_normalized", "name_normalized"),
    )

    def __repr__(self) -> str:
        return f"Competitor(id={self.id}, business_id={self.business_id})"


class CompetitorMention(UUIDPrimaryKeyMixin, Base):
    """A competitor name found in an article."""

    __tablename__ = "competitor_mentions"

    competitor_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("competitors.id", ondelete="CASCADE"), nullable=False
    )
    article_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("articles.id", ondelete="CASCADE"), nullable=False
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("events.id", ondelete="SET NULL")
    )
    matched_text: Mapped[str] = mapped_column(String(200), nullable=False)
    context: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    competitor: Mapped[Competitor] = relationship(back_populates="mentions")

    __table_args__ = (
        UniqueConstraint("competitor_id", "article_id", name="uq_competitor_mentions_pair"),
    )
