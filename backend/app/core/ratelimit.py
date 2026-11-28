"""Rate limiting for auth and upload endpoints.

Two implementations behind one interface.

`InMemoryRateLimiter` is a per-process sliding window. It is correct for one
worker and wrong for any other deployment: with N uvicorn workers each holds
its own counters, so "10 login attempts per minute" becomes 10N, and a
horizontally scaled API has no shared limit at all. That is not a tuning
inaccuracy -- it is the brute-force protection on the login endpoint silently
scaling with the fleet.

`DatabaseRateLimiter` is the default, and keeps the window in Postgres so
every worker and every container count against the same budget. Two details
make it correct rather than merely shared:

* **Its own transaction.** The limiter must not write inside the request's
  session. A request that raises is rolled back, and a hit recorded there
  would roll back with it -- so an attacker could spend attempts for free by
  making each one fail. It takes its own connection and commits immediately.

* **Serialised per key.** Count-then-insert from two workers at once would let
  both see `limit - 1`. On Postgres a transaction-scoped advisory lock on the
  key makes the read-modify-write atomic; because the limiter runs in its own
  short transaction, that lock is held for a query or two rather than for the
  life of the request.

A failure to reach the database is *not* treated as permission. The limiter
falls back to the in-process window for that call, which is a weaker limit
rather than none -- failing open on the login endpoint because a connection
blipped is how an outage becomes a credential-stuffing window.
"""

from __future__ import annotations

import abc
import logging
import random
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, delete, func, insert, select, text
from sqlalchemy.exc import InterfaceError, OperationalError, SQLAlchemyError

from app.core.config import RateLimitRule, get_settings

logger = logging.getLogger(__name__)

#: Rows older than this are dead weight: the longest window any rule can ask
#: for is bounded by the rules in settings, and a day is far beyond all of
#: them. Swept opportunistically rather than on a schedule so the limiter
#: needs no background job.
SWEEP_AFTER = timedelta(days=1)
#: Roughly one request in this many triggers a sweep.
SWEEP_EVERY = 500


class RateLimiter(abc.ABC):
    @abc.abstractmethod
    def check(self, key: str, rule: RateLimitRule) -> tuple[bool, int]:
        """Consume one unit. Returns (allowed, retry_after_seconds)."""

    def reset(self) -> None:
        """Drop all state. For tests and for reconfiguring limits at runtime.

        A concrete no-op rather than an abstract method: an implementation
        with nothing cached has nothing to reset, and should not be forced to
        write an empty override to say so.
        """
        return None


class InMemoryRateLimiter(RateLimiter):
    """Sliding window over per-key request timestamps, in this process only."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, rule: RateLimitRule) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - rule.window_seconds
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= rule.limit:
                retry_after = max(1, int(hits[0] + rule.window_seconds - now) + 1)
                return False, retry_after
            hits.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class DatabaseRateLimiter(RateLimiter):
    """Sliding window held in Postgres, shared by every worker.

    `fallback` is used only when the database cannot be reached, so that a
    connection failure degrades the limit rather than removing it.
    """

    def __init__(self, fallback: RateLimiter | None = None) -> None:
        self._fallback = fallback or InMemoryRateLimiter()

    def check(self, key: str, rule: RateLimitRule) -> tuple[bool, int]:
        try:
            return self._check_in_db(key, rule)
        except (OperationalError, InterfaceError) as exc:
            logger.error(
                "rate limiter: database unavailable (%s); falling back to the "
                "in-process window for this request",
                type(exc).__name__,
            )
            return self._fallback.check(key, rule)
        except SQLAlchemyError:
            # Not an outage -- a malformed statement, a missing table, a
            # constraint we violated. Still falls back rather than failing the
            # request, but logged as the defect it is instead of being filed
            # under "the database was down", which is how this kind of bug
            # stays invisible for months.
            logger.exception("rate limiter: query failed; falling back to the in-process window")
            return self._fallback.check(key, rule)

    def _check_in_db(self, key: str, rule: RateLimitRule) -> tuple[bool, int]:
        # Imported here, not at module scope: app.db.session imports the
        # settings, and the dependency graph reads better with the limiter
        # depending on the database rather than the reverse.
        from app.db.models.ratelimit import RateLimitHit
        from app.db.session import get_engine

        engine = get_engine()
        now = datetime.now(UTC)
        cutoff = now - timedelta(seconds=rule.window_seconds)

        # `begin()` commits on exit and rolls back on error, and the
        # connection is this limiter's own -- never the request's session.
        with engine.begin() as conn:
            if conn.dialect.name == "postgresql":
                # Serialises concurrent checks of the same key across every
                # worker and host. Released when this transaction ends, which
                # is a few statements from now. `hashtextextended` keeps the
                # key space 64-bit, so unrelated keys practically never
                # collide; a collision would only mean two keys queue behind
                # each other for a moment.
                conn.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                    {"key": key},
                )
            # SQLite has no advisory locks and does not need them here: it
            # takes a database-wide write lock for the duration of this
            # transaction, which serialises the same read-modify-write.

            conn.execute(
                delete(RateLimitHit).where(
                    RateLimitHit.bucket_key == key,
                    RateLimitHit.occurred_at <= cutoff,
                )
            )

            row = conn.execute(
                select(
                    func.count(RateLimitHit.id),
                    func.min(RateLimitHit.occurred_at),
                ).where(
                    RateLimitHit.bucket_key == key,
                    RateLimitHit.occurred_at > cutoff,
                )
            ).one()
            used, oldest = int(row[0] or 0), row[1]

            if used >= rule.limit and oldest is not None:
                if oldest.tzinfo is None:
                    # SQLite drops the offset; stored values are always UTC.
                    oldest = oldest.replace(tzinfo=UTC)
                expires_in = oldest + timedelta(seconds=rule.window_seconds) - now
                retry_after = max(1, int(expires_in.total_seconds()) + 1)
                return False, retry_after

            conn.execute(insert(RateLimitHit).values(bucket_key=key, occurred_at=now))

        self._maybe_sweep(engine, now)
        return True, 0

    def _maybe_sweep(self, engine: Engine, now: datetime) -> None:
        """Occasionally clear rows for keys that have gone quiet.

        A key is pruned by its own checks, so only keys that stop being used
        leave rows behind. Sweeping on a sample of requests keeps the table
        bounded without a scheduled job, and a failure here is logged rather
        than raised: tidy-up must never fail a request.
        """
        if random.random() > 1 / SWEEP_EVERY:  # noqa: S311 - sampling, not security
            return

        from app.db.models.ratelimit import RateLimitHit

        try:
            with engine.begin() as conn:
                conn.execute(
                    delete(RateLimitHit).where(RateLimitHit.occurred_at <= now - SWEEP_AFTER)
                )
        except SQLAlchemyError as exc:
            logger.warning("rate limiter: sweep failed (%s)", type(exc).__name__)

    def reset(self) -> None:
        self._fallback.reset()
        from app.db.models.ratelimit import RateLimitHit
        from app.db.session import get_engine

        try:
            with get_engine().begin() as conn:
                conn.execute(delete(RateLimitHit))
        except SQLAlchemyError:
            # No database in this test run; the in-memory fallback is already
            # cleared, which is all that is left to reset.
            logger.debug("rate limiter: reset skipped, no database")


_memory_limiter = InMemoryRateLimiter()
_database_limiter = DatabaseRateLimiter(fallback=_memory_limiter)


def get_rate_limiter() -> RateLimiter:
    """The configured limiter.

    Read per call rather than bound at import: the backend is a setting, and
    `get_settings` is cached, so this costs a dictionary lookup.
    """
    if get_settings().rate_limit_backend == "memory":
        return _memory_limiter
    return _database_limiter


__all__ = [
    "DatabaseRateLimiter",
    "InMemoryRateLimiter",
    "RateLimiter",
    "get_rate_limiter",
]
