"""News sources, fetched articles and per-run fetch telemetry."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import (
    Base,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    UUIDType,
    str_enum,
    vector_column,
)
from app.db.models.enums import SourceKind

if TYPE_CHECKING:
    from app.db.models.event import Event

# Dimension of the embedding column. Nothing writes to it until the LLM /
# embedding step lands; it exists now so the migration does not have to
# rewrite a large table later.
EMBEDDING_DIM = 768


class Source(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A feed to poll. Rows are upserted from configs/sources.yaml at startup."""

    __tablename__ = "sources"

    key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    domain: Mapped[str] = mapped_column(String(190), nullable=False)
    feed_url: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="en")
    kind: Mapped[SourceKind] = mapped_column(
        str_enum(SourceKind, 16),
        nullable=False,
        default=SourceKind.RSS,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Whose word a row from this feed carries: `official`, `wire`,
    # `national`, `trade` or `aggregator`. Mirrored from `config/sources.yaml`
    # by `sync_sources` rather than joined at read time, because search ranks
    # and filters on it on every query and the config lives in a file the
    # database cannot see. Nullable only so the column could be added to a
    # populated table; every synced row has one.
    tier: Mapped[str | None] = mapped_column(String(16))

    # Dawn and Business Recorder both publish robots.txt rules that block AI
    # crawlers outright. We stay on RSS metadata plus a short excerpt for
    # every source by default; full text is opt-in per source and off until
    # there is an agreement with the publisher.
    store_full_text: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Conditional-request state, so a poll that returns 304 costs nothing.
    etag: Mapped[str | None] = mapped_column(String(300))
    last_modified: Mapped[str | None] = mapped_column(String(100))
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[int | None] = mapped_column(Integer)
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    articles: Mapped[list[Article]] = relationship(back_populates="source")

    def __repr__(self) -> str:
        return f"Source(key={self.key!r})"


class Article(UUIDPrimaryKeyMixin, Base):
    """A fetched article. Shared across all tenants; owns no business data."""

    __tablename__ = "articles"

    source_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("sources.id", ondelete="CASCADE"), nullable=False
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)

    # Primary dedupe key: sha256 of the normalised canonical URL (scheme and
    # host lowercased, tracking parameters and fragments stripped).
    url_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)

    # Secondary dedupe key: sha256 of normalised body text. Catches the same
    # story republished at a different URL.
    content_hash: Mapped[str | None] = mapped_column(String(64))

    title: Mapped[str] = mapped_column(Text, nullable=False)
    author: Mapped[str | None] = mapped_column(String(200))
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="en")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # Short excerpt is what the UI shows. Full text is stored only when the
    # source config opts in.
    excerpt: Mapped[str | None] = mapped_column(Text)
    full_text: Mapped[str | None] = mapped_column(Text)
    word_count: Mapped[int | None] = mapped_column(Integer)
    extraction_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Hook for embedding-based near-duplicate detection. Unused in the
    # rule-based pipeline; no index until vectors actually exist.
    embedding: Mapped[list[float] | None] = mapped_column(vector_column(EMBEDDING_DIM))

    source: Mapped[Source] = relationship(back_populates="articles")
    event: Mapped[Event | None] = relationship(
        back_populates="article", cascade="all, delete-orphan", uselist=False
    )

    __table_args__ = (
        Index("ix_articles_content_hash", "content_hash"),
        Index("ix_articles_published_at", "published_at"),
        Index("ix_articles_source_published", "source_id", "published_at"),
        # Trigram index on the title supports the near-duplicate check for
        # wire copy that runs under different headlines.
        Index(
            "ix_articles_title_trgm",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        ),
    )

    def __repr__(self) -> str:
        return f"Article(id={self.id}, url_hash={self.url_hash[:12]})"


class FetchLog(UUIDPrimaryKeyMixin, Base):
    """One row per feed poll, for debugging a source that stops producing."""

    __tablename__ = "fetch_log"

    source_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("sources.id", ondelete="CASCADE"), nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    http_status: Mapped[int | None] = mapped_column(Integer)
    items_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_new: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_duplicate: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_fetch_log_source_started", "source_id", "started_at"),)
