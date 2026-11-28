"""Shared rate-limit state.

One row per request that counted against a limit. A sliding window needs the
individual timestamps -- a fixed-window counter lets twice the limit through
across a boundary -- and the volume is tiny because only the auth and upload
endpoints are limited.

This table is deliberately *not* a cache: it is the limiter's only state, so
every API worker and the scheduler see the same counts. See
`app.core.ratelimit.DatabaseRateLimiter` for why that matters.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RateLimitHit(Base):
    __tablename__ = "rate_limit_hits"

    # A plain autoincrementing key: rows are written once, counted and
    # deleted, and never referenced from anywhere else. A UUID would cost
    # index size for nothing.
    #
    # The SQLite variant is not cosmetic: SQLite only autoincrements a column
    # declared exactly `INTEGER PRIMARY KEY`, so a BIGINT one is handed NULL
    # on insert and every write fails. Postgres DDL is unchanged.
    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        primary_key=True,
        autoincrement=True,
    )

    # "<bucket>:<client>:<path>", built by the RateLimit dependency.
    bucket_key: Mapped[str] = mapped_column(String(400), nullable=False)

    # Wall-clock UTC, not a monotonic reading: the window has to mean the same
    # thing in two processes, and `time.monotonic()` is only comparable within
    # one of them.
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        # Every query is "this key, inside this window", and the sweep is
        # "anything older than this". Both are served by the same index.
        Index("ix_rate_limit_hits_key_time", "bucket_key", "occurred_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"RateLimitHit({self.bucket_key!r} at {self.occurred_at})"


__all__ = ["RateLimitHit"]
