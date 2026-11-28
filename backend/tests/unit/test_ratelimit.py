"""Sliding-window rate limiter."""

from __future__ import annotations

import time

from app.core.config import RateLimitRule
from app.core.ratelimit import InMemoryRateLimiter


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
    import pytest

    for raw in ("10", "ten/60", "10/0", "0/60", "-1/60"):
        with pytest.raises(ValueError):
            RateLimitRule.parse(raw)
