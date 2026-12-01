"""How much weight a source's word carries, and why.

Two things are deliberately kept apart here, because conflating them is how
a credibility score becomes a number nobody can argue with:

**Authority** is a judgement, declared in `config/sources.yaml` as a `tier`,
and it does not change. A fortnightly OGRA price notification is the primary
record of that price; a newspaper's write-up of it is a report of the record;
an aggregator's re-post of the write-up is neither. The tiers say which of
those three a source is, and nothing in the code can promote one.

**Reliability** is measured, from the `sources` row the collector maintains:
has this feed actually been delivering. A national daily that has returned
500s for a week is still authoritative and is currently not answering, and a
reader deciding whether thin coverage means "nothing happened" or "we lost
the feed" needs to see the second thing, not an average that hides it.

They are reported as two numbers and combined only for ranking, where one
number is unavoidable. The combination is deliberately gentle -- reliability
can pull a source down by at most `MAX_RELIABILITY_PENALTY` -- because an
outage is a fact about today and authority is a fact about the publisher.

What this is *not*: a truth score for an individual story. Nothing here reads
an article. A tier-1 regulator can publish a notification that is later
withdrawn, and this file would never know. It answers "whose word is this?",
which is a question the stored data can actually answer.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

#: Declared in `config/sources.yaml`. Ordered most to least authoritative.
#:
#: `official`    - the body that made the decision, publishing it itself:
#:                 a regulator's notice board, a ministry, a statistics
#:                 bureau, an exchange. The primary record.
#: `wire`        - a national news agency with its own reporters and a
#:                 correction policy, e.g. Associated Press of Pakistan.
#: `national`    - an established national newspaper or broadcaster with a
#:                 named business desk.
#: `trade`       - a sector publication or association bulletin: narrower,
#:                 often better informed on its own beat, less edited.
#: `aggregator`  - republishes other outlets' copy. Useful for recall,
#:                 never for attribution: the story belongs to someone else.
SourceTier = Literal["official", "wire", "national", "trade", "aggregator"]

#: Authority per tier, on 0..1. The gaps are what matter, not the absolutes:
#: an official notice outranks any report of it, a wire outranks a daily by
#: a little, and an aggregator sits clearly below everything with its own
#: reporting.
TIER_AUTHORITY: dict[str, float] = {
    "official": 1.0,
    "wire": 0.85,
    "national": 0.75,
    "trade": 0.65,
    "aggregator": 0.45,
}

#: Used when a stored row carries a tier the current config no longer
#: declares. Pessimistic on purpose: an unknown source should not inherit a
#: national daily's weight because a key was renamed.
UNKNOWN_TIER_AUTHORITY = 0.4

#: Consecutive failures at which a source is treated as not delivering at
#: all. `poll_source` quarantines at 10; this is lower, because a feed that
#: has failed five times running is already not something to rank on.
FAILURES_AT_ZERO = 5

#: A source that has not been polled in this long is stale regardless of
#: what its last poll returned.
STALE_AFTER = timedelta(days=3)

#: The most reliability can cost a source in the combined score. An outage
#: is a fact about today; authority is a fact about the publisher.
MAX_RELIABILITY_PENALTY = 0.35


@dataclass(frozen=True, slots=True)
class Credibility:
    """A source's standing, as two numbers and the reason for each."""

    tier: str
    #: 0..1, from the declared tier alone.
    authority: float
    #: 0..1, from whether the feed is currently delivering.
    reliability: float
    #: 0..1, the single number used for ranking.
    score: float
    #: Plain English, shown in the UI beside the number. A score a reader
    #: cannot interrogate is worse than no score.
    reason: str

    @property
    def is_delivering(self) -> bool:
        return self.reliability >= 1.0


def tier_authority(tier: str | None) -> float:
    if tier is None:
        return UNKNOWN_TIER_AUTHORITY
    return TIER_AUTHORITY.get(tier, UNKNOWN_TIER_AUTHORITY)


def _reliability(
    *,
    consecutive_failures: int,
    last_fetched_at: datetime | None,
    last_status: int | None,
    enabled: bool,
    now: datetime | None = None,
) -> tuple[float, str]:
    """Is this feed delivering, and if not, say which way it is failing."""
    if not enabled:
        return 0.0, "collection is disabled for this source"
    if last_fetched_at is None:
        return 0.0, "never polled"

    moment = now or datetime.now(UTC)
    # A row written by SQLite comes back without a timezone; comparing it to
    # an aware `now` raises rather than returning a wrong answer, so the
    # naive case is assumed UTC, which is what the writer meant.
    stamped = last_fetched_at if last_fetched_at.tzinfo else last_fetched_at.replace(tzinfo=UTC)
    age = moment - stamped

    if consecutive_failures >= FAILURES_AT_ZERO:
        return 0.0, f"{consecutive_failures} consecutive failures"
    if age > STALE_AFTER:
        return 0.0, f"last polled {age.days} days ago"
    if consecutive_failures > 0:
        # Linear rather than stepped: one failure after a long healthy run
        # is noise, four in a row is a trend, and the number shown should
        # move between the two.
        remaining = 1.0 - (consecutive_failures / FAILURES_AT_ZERO)
        plural = "" if consecutive_failures == 1 else "s"
        return round(remaining, 3), f"{consecutive_failures} recent failure{plural}"
    if last_status is not None and last_status >= 400:
        return 0.5, f"last poll returned HTTP {last_status}"
    return 1.0, "delivering"


def assess(
    *,
    tier: str | None,
    consecutive_failures: int,
    last_fetched_at: datetime | None,
    last_status: int | None,
    enabled: bool,
    now: datetime | None = None,
) -> Credibility:
    """Combine the declared tier with what collection has actually done."""
    authority = tier_authority(tier)
    reliability, why = _reliability(
        consecutive_failures=consecutive_failures,
        last_fetched_at=last_fetched_at,
        last_status=last_status,
        enabled=enabled,
        now=now,
    )
    penalty = MAX_RELIABILITY_PENALTY * (1.0 - reliability)
    score = max(0.0, round(authority - penalty, 3))

    label = tier or "unclassified"
    reason = f"{label} source" if reliability >= 1.0 else f"{label} source, {why}"
    return Credibility(
        tier=label,
        authority=authority,
        reliability=reliability,
        score=score,
        reason=reason,
    )
