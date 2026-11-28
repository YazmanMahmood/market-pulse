"""Sliding-window rate limiter."""

from __future__ import annotations

import threading
import time

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.core.config import RateLimitRule
from app.core.ratelimit import DatabaseRateLimiter, InMemoryRateLimiter
from app.db.base import Base
from app.db.models.ratelimit import RateLimitHit


def test_allows_up_to_the_limit_then_blocks() -> None:
    limiter = InMemoryRateLimiter()
    rule = RateLimitRule(3, 60)
    assert [limiter.check("ip", rule)[0] for _ in range(3)] == [True, True, True]

    allowed, retry_after = limiter.check("ip", rule)
    assert allowed is False
    assert 0 < retry_after <= 61


def test_buckets_are_independent() -> None:
    limiter = InMemoryRateLimiter()
    rule = RateLimitRule(1, 60)
    assert limiter.check("a", rule)[0] is True
    assert limiter.check("b", rule)[0] is True
    assert limiter.check("a", rule)[0] is False


def test_window_slides() -> None:
    limiter = InMemoryRateLimiter()
    rule = RateLimitRule(2, 1)
    assert limiter.check("ip", rule)[0] is True
    assert limiter.check("ip", rule)[0] is True
    assert limiter.check("ip", rule)[0] is False
    time.sleep(1.05)
    assert limiter.check("ip", rule)[0] is True


def test_rule_parsing() -> None:
    rule = RateLimitRule.parse("10/60")
    assert (rule.limit, rule.window_seconds) == (10, 60)


def test_malformed_rules_are_rejected() -> None:
    for raw in ("10", "ten/60", "10/0", "0/60", "-1/60"):
        with pytest.raises(ValueError):
            RateLimitRule.parse(raw)


# ---------------------------------------------------------------------------
# The shared limiter
# ---------------------------------------------------------------------------
#
# The in-memory limiter above counts per process. With N uvicorn workers that
# makes "10 login attempts per minute" mean 10N, and across containers it
# means nothing shared at all -- the brute-force protection on the login
# endpoint silently scaling with the fleet. `DatabaseRateLimiter` keeps the
# window in the database every worker already talks to.
#
# These run against SQLite, which is enough to prove the shared-state
# behaviour: two limiter instances standing in for two workers.


@pytest.fixture
def db_limiter(tmp_path, monkeypatch):
    """A `DatabaseRateLimiter` pointed at a scratch SQLite file."""
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'limits.db'}")
    Base.metadata.create_all(engine, tables=[RateLimitHit.__table__])

    import app.db.session as session_module

    monkeypatch.setattr(session_module, "get_engine", lambda: engine)

    def make() -> DatabaseRateLimiter:
        return DatabaseRateLimiter(fallback=InMemoryRateLimiter())

    make.engine = engine  # type: ignore[attr-defined]
    return make


def test_database_limiter_allows_up_to_the_limit_then_blocks(db_limiter) -> None:
    limiter = db_limiter()
    rule = RateLimitRule(3, 60)

    assert [limiter.check("ip", rule)[0] for _ in range(3)] == [True, True, True]
    allowed, retry_after = limiter.check("ip", rule)
    assert allowed is False
    assert 0 < retry_after <= 61


def test_the_window_is_shared_between_workers(db_limiter) -> None:
    """The regression this replaces.

    Two `DatabaseRateLimiter` instances stand in for two uvicorn workers. If
    the counter lived in process memory each would allow the full budget and
    the effective limit would be double what was configured.
    """
    worker_a = db_limiter()
    worker_b = db_limiter()
    rule = RateLimitRule(2, 60)

    assert worker_a.check("ip", rule)[0] is True
    assert worker_b.check("ip", rule)[0] is True
    # Third request overall, whichever worker it lands on.
    assert worker_a.check("ip", rule)[0] is False
    assert worker_b.check("ip", rule)[0] is False


def test_database_buckets_are_independent(db_limiter) -> None:
    limiter = db_limiter()
    rule = RateLimitRule(1, 60)

    assert limiter.check("a", rule)[0] is True
    assert limiter.check("b", rule)[0] is True
    assert limiter.check("a", rule)[0] is False


def test_the_database_window_slides(db_limiter) -> None:
    limiter = db_limiter()
    rule = RateLimitRule(2, 1)

    assert limiter.check("ip", rule)[0] is True
    assert limiter.check("ip", rule)[0] is True
    assert limiter.check("ip", rule)[0] is False
    time.sleep(1.05)
    assert limiter.check("ip", rule)[0] is True


def test_rows_that_fall_out_of_the_window_are_pruned(db_limiter) -> None:
    """The table must not grow without bound."""
    limiter = db_limiter()
    rule = RateLimitRule(5, 1)

    for _ in range(3):
        limiter.check("ip", rule)
    time.sleep(1.05)
    limiter.check("ip", rule)

    factory = sessionmaker(bind=db_limiter.engine)
    with factory() as session:
        remaining = session.scalar(select(func.count(RateLimitHit.id)))
    assert remaining == 1, "expired hits were not pruned"


def test_concurrent_checks_do_not_exceed_the_limit(db_limiter) -> None:
    """Count-then-insert from two threads must not both see `limit - 1`.

    Without serialisation this is how a budget of 5 lets 8 requests through
    under load, which is exactly when it matters.
    """
    limiter = db_limiter()
    rule = RateLimitRule(5, 60)
    results: list[bool] = []
    lock = threading.Lock()
    start = threading.Barrier(10)

    def attempt() -> None:
        start.wait()
        allowed, _ = limiter.check("shared", rule)
        with lock:
            results.append(allowed)

    threads = [threading.Thread(target=attempt) for _ in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sum(results) == 5, f"expected exactly 5 allowed, got {sum(results)}"


def test_a_database_failure_does_not_fail_open(db_limiter, monkeypatch) -> None:
    """A connection blip must not become a credential-stuffing window.

    The fallback is the in-process window: a weaker limit, not no limit.
    """
    from sqlalchemy.exc import OperationalError

    fallback = InMemoryRateLimiter()
    limiter = DatabaseRateLimiter(fallback=fallback)

    def boom(*args: object, **kwargs: object) -> None:
        raise OperationalError("select 1", {}, Exception("no database"))

    monkeypatch.setattr(limiter, "_check_in_db", boom)

    rule = RateLimitRule(2, 60)
    assert [limiter.check("ip", rule)[0] for _ in range(3)] == [True, True, False]
