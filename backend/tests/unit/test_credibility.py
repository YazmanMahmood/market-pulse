"""Source credibility: a declared tier, a measured delivery record, and the
rule that the second may not quietly rewrite the first.

The property these tests exist to protect is that the two stay legible
apart. A single blended number is easy to compute and impossible to argue
with, and the question a reader actually has -- "is coverage thin because
nothing happened, or because we lost the feed?" -- can only be answered by
seeing reliability on its own.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.catalog.sources import load_sources
from app.matching import credibility
from app.matching.credibility import MAX_RELIABILITY_PENALTY, TIER_AUTHORITY

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def healthy(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "tier": "national",
        "consecutive_failures": 0,
        "last_fetched_at": NOW - timedelta(hours=1),
        "last_status": 200,
        "enabled": True,
        "now": NOW,
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# Authority is declared and does not move
# ---------------------------------------------------------------------------


def test_the_tiers_are_strictly_ordered() -> None:
    """An official notice outranks every report of it, and an aggregator
    sits below everything that does its own reporting."""
    order = ["official", "wire", "national", "trade", "aggregator"]
    scores = [TIER_AUTHORITY[tier] for tier in order]
    assert scores == sorted(scores, reverse=True)
    assert len(set(scores)) == len(scores), "two tiers score the same, so one is decorative"


def test_every_configured_source_declares_a_known_tier() -> None:
    sources = load_sources()
    assert sources, "no sources configured"
    for source in sources:
        assert source.tier in TIER_AUTHORITY, f"{source.key} has tier {source.tier!r}"


def test_an_unknown_tier_is_treated_pessimistically() -> None:
    """A stored row whose tier the config no longer declares must not
    inherit a national daily's weight because a key was renamed."""
    assert credibility.tier_authority("retired_tier") < TIER_AUTHORITY["aggregator"]
    assert credibility.tier_authority(None) < TIER_AUTHORITY["aggregator"]


# ---------------------------------------------------------------------------
# Reliability is measured
# ---------------------------------------------------------------------------


def test_a_healthy_source_scores_its_tier_exactly() -> None:
    standing = credibility.assess(**healthy())  # type: ignore[arg-type]
    assert standing.reliability == 1.0
    assert standing.score == TIER_AUTHORITY["national"]
    assert standing.is_delivering
    assert standing.reason == "national source"


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"enabled": False}, "disabled"),
        ({"last_fetched_at": None}, "never polled"),
        ({"consecutive_failures": 7}, "consecutive failures"),
        ({"last_fetched_at": NOW - timedelta(days=9)}, "days ago"),
        ({"consecutive_failures": 2}, "recent failures"),
        ({"last_status": 503}, "HTTP 503"),
    ],
)
def test_every_way_of_failing_says_which_way(overrides: dict[str, object], fragment: str) -> None:
    """The reason is the point. A score a reader cannot interrogate is
    worse than no score, because it looks like it was measured."""
    standing = credibility.assess(**healthy(**overrides))  # type: ignore[arg-type]
    assert standing.reliability < 1.0
    assert fragment in standing.reason
    # Whatever went wrong, the tier is still named: the publisher has not
    # become less authoritative because its feed is down.
    assert standing.reason.startswith(standing.tier)


def test_one_failure_after_a_healthy_run_is_not_an_outage() -> None:
    one = credibility.assess(**healthy(consecutive_failures=1))  # type: ignore[arg-type]
    four = credibility.assess(**healthy(consecutive_failures=4))  # type: ignore[arg-type]
    assert 0.0 < four.reliability < one.reliability < 1.0


def test_a_naive_timestamp_is_read_as_utc_rather_than_raising() -> None:
    """SQLite hands back a naive datetime. Comparing it to an aware `now`
    raises, and a source health page that 500s is worse than one that
    assumes the writer meant UTC -- which it did."""
    standing = credibility.assess(**healthy(last_fetched_at=datetime(2026, 11, 30, 11, 0)))  # type: ignore[arg-type]
    assert standing.reliability == 1.0


# ---------------------------------------------------------------------------
# The combination, and its limit
# ---------------------------------------------------------------------------


def test_an_outage_cannot_demote_a_regulator_below_a_working_aggregator() -> None:
    """The cap exists for this case. An outage is a fact about today;
    authority is a fact about the publisher, and a week of 500s from FBR
    does not make a re-posting site the better source for a tax notice.
    """
    down_official = credibility.assess(**healthy(tier="official", consecutive_failures=20))  # type: ignore[arg-type]
    live_aggregator = credibility.assess(**healthy(tier="aggregator"))  # type: ignore[arg-type]
    assert down_official.score > live_aggregator.score
    assert down_official.reliability == 0.0


def test_the_penalty_is_bounded_by_the_declared_maximum() -> None:
    for tier in TIER_AUTHORITY:
        worst = credibility.assess(**healthy(tier=tier, enabled=False))  # type: ignore[arg-type]
        best = credibility.assess(**healthy(tier=tier))  # type: ignore[arg-type]
        assert best.score - worst.score == pytest.approx(MAX_RELIABILITY_PENALTY, abs=1e-6)


def test_authority_and_reliability_are_reported_separately() -> None:
    """The headline property: a blended number would hide which half moved."""
    standing = credibility.assess(**healthy(tier="official", consecutive_failures=20))  # type: ignore[arg-type]
    assert standing.authority == TIER_AUTHORITY["official"]
    assert standing.reliability == 0.0
    assert standing.score != standing.authority
