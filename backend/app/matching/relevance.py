"""Which insights reach which business, and why.

The feed is per-tenant. A market-wide `Insight` becomes visible to a business
only through an `InsightMatch`, and every match stores the reasons that
produced it. That list is not decoration: it is what the UI shows under "why
am I seeing this", and it is the only way to debug a feed that looks wrong.

Scoring
-------
    industry match        required — a cement story is not fuel intelligence
    input overlap         +0.30 for the first, +0.10 each after (cap +0.50)
    region overlap        +0.20
    national story        +0.10  (no region named: it applies everywhere)
    impact level          +0.00 / +0.05 / +0.15 / +0.25
    watched topic         +0.20 for the first, +0.05 each after (cap +0.30)

The industry gate is a hard requirement rather than a weight. A business owner
who sees one irrelevant item at the top of their feed stops trusting the whole
product, and no amount of input overlap makes a school-fee regulation relevant
to a fuel importer.

The one exception, and what it costs
------------------------------------
A watch topic that **names a specific organisation** -- a competitor,
supplier, customer or other entity the owner typed -- and appears in the
**headline** carries a story past the industry gate. Both halves are
required.

Naming a company is an instruction, not a heuristic. The gate exists because
the catalog's vocabulary is generic enough to be accidental: "crush" is an
aggregate and a cricket result, "gas" is an input and a news topic. "Attock
Refinery" is neither generic nor accidental, and a fuel importer who asked
to be told about their own supplier is entitled to hear about it when the
story happens to be filed under manufacturing.

Requiring the headline is what keeps the exception narrow. A company named
in passing halfway down a summary is how a feed fills with stories that
merely mention someone, which is the failure the gate was written against. A
subject-matter watch -- a keyword or a topic -- never crosses the gate at
all and only adds weight inside the industry, because "diesel" in a hospital
story is exactly the coincidence the gate is for.

The cost is real and bounded: an owner who files a common word as an
`entity` will see off-industry stories. The limits are that they typed it,
that the match reason says so in those words, and that the watchlist shows
them how often each term has fired.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.business import Business, BusinessInput, BusinessRegion
from app.db.models.enums import ImpactLevel
from app.db.models.intelligence import Insight, InsightMatch
from app.intelligence.watchlist import TopicHit, Watchlist, record_hits

logger = logging.getLogger(__name__)

BASE_SCORE = 0.35
FIRST_INPUT_BONUS = 0.30
EXTRA_INPUT_BONUS = 0.10
MAX_INPUT_BONUS = 0.50
REGION_BONUS = 0.20
NATIONAL_BONUS = 0.10
FIRST_TOPIC_BONUS = 0.20
EXTRA_TOPIC_BONUS = 0.05
MAX_TOPIC_BONUS = 0.30

IMPACT_BONUS: dict[ImpactLevel, float] = {
    ImpactLevel.LOW: 0.0,
    ImpactLevel.MEDIUM: 0.05,
    ImpactLevel.HIGH: 0.15,
    ImpactLevel.CRITICAL: 0.25,
}

# Below this an item is technically in the right industry but has nothing to
# do with how this particular business operates.
MIN_RELEVANCE = 0.40


@dataclass(slots=True)
class MatchResult:
    matched: bool
    relevance: float = 0.0
    reasons: list[dict[str, str]] = field(default_factory=list)
    #: The watched terms this insight named. Returned so the caller can
    #: record that they fired -- a watch that never matches is the thing an
    #: owner most needs to be able to see.
    topic_hits: list[TopicHit] = field(default_factory=list)


@dataclass(slots=True)
class MatchStats:
    businesses: int = 0
    considered: int = 0
    created: int = 0
    updated: int = 0
    rejected: int = 0

    def summary(self) -> str:
        return (
            f"{self.businesses} businesses x {self.considered} insights -> "
            f"{self.created} new matches, {self.updated} updated, {self.rejected} not relevant"
        )


@dataclass(frozen=True, slots=True)
class BusinessProfile:
    """The parts of a business the matcher reads, loaded once per run."""

    business_id: object
    category_key: str
    input_keys: frozenset[str]
    region_keys: frozenset[str]
    watchlist: Watchlist = field(default_factory=Watchlist)

    @classmethod
    def load(cls, session: Session, business: Business) -> BusinessProfile:
        inputs = session.scalars(
            select(BusinessInput.input_key).where(BusinessInput.business_id == business.id)
        ).all()
        regions = session.scalars(
            select(BusinessRegion.region_key).where(BusinessRegion.business_id == business.id)
        ).all()
        return cls(
            business_id=business.id,
            category_key=business.category_key,
            input_keys=frozenset(inputs),
            # The home city always counts as a region of operation.
            region_keys=frozenset(regions) | {business.city_key},
            watchlist=Watchlist.load(session, business.id),
        )


def score(profile: BusinessProfile, insight: Insight) -> MatchResult:
    """Score one insight against one business profile."""
    hits = profile.watchlist.scan(insight.title, insight.summary)
    in_industry = insight.category_key == profile.category_key
    crossing = [hit for hit in hits if hit.reaches_past_the_industry_gate]

    if not in_industry and not crossing:
        return MatchResult(matched=False)

    reasons: list[dict[str, str]] = []
    if in_industry:
        reasons.append(
            {"kind": "industry", "detail": f"matches your industry ({insight.category_key})"}
        )
    else:
        # Say plainly that this is outside the industry, and why it is here
        # anyway. An unexplained off-industry item is the exact thing the
        # gate exists to prevent.
        named = ", ".join(sorted({hit.label for hit in crossing}))
        reasons.append(
            {
                "kind": "watch",
                "detail": (
                    "outside your industry, shown because the headline names "
                    f"{named}, which you watch"
                ),
            }
        )
    total = BASE_SCORE

    shared_inputs = sorted(profile.input_keys & set(insight.input_keys or ()))
    if shared_inputs:
        bonus = min(
            FIRST_INPUT_BONUS + EXTRA_INPUT_BONUS * (len(shared_inputs) - 1),
            MAX_INPUT_BONUS,
        )
        total += bonus
        reasons.append(
            {
                "kind": "input",
                "detail": f"affects inputs you track: {', '.join(shared_inputs)}",
            }
        )

    insight_regions = set(insight.region_keys or ())
    if not insight_regions:
        total += NATIONAL_BONUS
        reasons.append({"kind": "region", "detail": "national story, applies everywhere"})
    else:
        shared_regions = sorted(profile.region_keys & insight_regions)
        if shared_regions:
            total += REGION_BONUS
            reasons.append(
                {
                    "kind": "region",
                    "detail": f"mentions where you operate: {', '.join(shared_regions)}",
                }
            )

    impact_bonus = IMPACT_BONUS.get(insight.impact_level, 0.0)
    if impact_bonus:
        total += impact_bonus
        reasons.append(
            {"kind": "impact", "detail": f"assessed impact: {insight.impact_level.value}"}
        )

    if hits:
        bonus = min(FIRST_TOPIC_BONUS + EXTRA_TOPIC_BONUS * (len(hits) - 1), MAX_TOPIC_BONUS)
        total += bonus
        # Listed by the owner's own wording rather than by kind: they typed
        # the terms, so the terms are what they will recognise.
        named = ", ".join(sorted({hit.label for hit in hits}))
        reasons.append({"kind": "watch", "detail": f"names what you watch: {named}"})

    relevance = round(min(total, 1.0), 4)
    if relevance < MIN_RELEVANCE:
        return MatchResult(matched=False, relevance=relevance, topic_hits=hits)
    return MatchResult(matched=True, relevance=relevance, reasons=reasons, topic_hits=hits)


def match_business(session: Session, business: Business, insights: list[Insight]) -> MatchStats:
    """Create or refresh this business's matches over `insights`."""
    stats = MatchStats(businesses=1)
    profile = BusinessProfile.load(session, business)

    existing = {
        match.insight_id: match
        for match in session.scalars(
            select(InsightMatch).where(InsightMatch.business_id == business.id)
        ).all()
    }

    for insight in insights:
        stats.considered += 1
        result = score(profile, insight)
        current = existing.get(insight.id)

        if not result.matched:
            stats.rejected += 1
            continue

        record_hits(session, result.topic_hits)

        if current is None:
            session.add(
                InsightMatch(
                    insight_id=insight.id,
                    business_id=business.id,
                    relevance=result.relevance,
                    reasons=result.reasons,
                )
            )
            stats.created += 1
        elif current.relevance != result.relevance or current.reasons != result.reasons:
            # Re-scoring after a profile edit must not resurrect something the
            # owner dismissed, so read/dismissed state is left untouched.
            current.relevance = result.relevance
            current.reasons = result.reasons
            stats.updated += 1

    return stats


def match_all(session: Session) -> MatchStats:
    """Re-score every business against every live insight."""
    totals = MatchStats()
    insights = session.scalars(select(Insight).where(Insight.business_id.is_(None))).all()
    businesses = session.scalars(
        select(Business).where(Business.onboarding_completed.is_(True))
    ).all()

    for business in businesses:
        stats = match_business(session, business, list(insights))
        totals.businesses += 1
        totals.considered += stats.considered
        totals.created += stats.created
        totals.updated += stats.updated
        totals.rejected += stats.rejected

    session.commit()
    logger.info("relevance pass complete: %s", totals.summary())
    return totals
