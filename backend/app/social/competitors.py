"""Competitors named in the profile, surfaced as rows a person can manage.

The intelligence configuration already names competitors, derived from what
the owner said about their own business. Those names were being used as
search strings and nothing more, which meant the product "monitored
competitors" without ever having a competitor record.

This turns them into `Competitor` rows, which is the table the rest of the
product already understands: the competitors page lists them, the news
pipeline matches articles against them, and a social watch can point at one.

Two rules, and the first is the one that matters.

**Discovered means suggested, not confirmed.** Rows are created with
`confirmed = False`, exactly as the existing discovery seam intends. Sharing
an industry does not make two firms rivals, and a model's reading of a
profile is a suggestion for the owner to accept or dismiss -- not a fact
about their market. The existing UI already distinguishes the two.

**A dismissed competitor stays dismissed.** Regenerating the configuration
must not resurrect something the owner has already said is not a rival.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models.ai import IntelligenceConfig
from app.db.models.business import Business
from app.db.models.competitor import Competitor
from app.db.models.enums import CompetitorSource
from app.pipeline.competitors import normalise_name

logger = logging.getLogger(__name__)

MAX_DISCOVERED = 12

# Phrases that describe a category of rival rather than naming one. A profile
# saying "small fleet owners" compete with it is true and useful context, but
# it is not a company anyone can track, and creating a row for it would put
# an unmatchable name on the competitors page forever.
_DESCRIPTORS = frozenset(
    {
        "small fleet owners",
        "local contractors",
        "local builders",
        "local millers",
        "local traders",
        "other operators",
        "small operators",
        "local competitors",
        "informal sector",
        "mandi commission agents",
    }
)


def _is_a_name(value: str) -> bool:
    """Whether this looks like a company rather than a description of one."""
    cleaned = " ".join(value.split()).strip()
    if len(cleaned) < 3 or len(cleaned) > 120:
        return False
    if cleaned.lower() in _DESCRIPTORS:
        return False
    words = cleaned.split()
    if len(words) > 5:
        return False
    # A real name usually carries a capital. An all-lowercase phrase like
    # "other small haulage firms" is a description someone typed, not a
    # company's name.
    return any(word[:1].isupper() for word in words)


@dataclass(slots=True)
class DiscoveryStats:
    considered: int = 0
    created: int = 0
    existing: int = 0
    skipped: int = 0

    def summary(self) -> str:
        return (
            f"{self.considered} named, {self.created} suggested, "
            f"{self.existing} already tracked, {self.skipped} not usable as names"
        )


def discover_from_config(
    session: Session, business: Business, config: IntelligenceConfig
) -> DiscoveryStats:
    """Create unconfirmed competitor rows from the configuration's list."""
    stats = DiscoveryStats()
    named = [
        item
        for item in (config.payload or {}).get("competitors") or []
        if isinstance(item, dict) and item.get("name")
    ][:MAX_DISCOVERED]

    existing = {
        competitor.name_normalized: competitor
        for competitor in session.scalars(
            select(Competitor).where(Competitor.business_id == business.id)
        )
    }

    for item in named:
        stats.considered += 1
        name = " ".join(str(item["name"]).split())
        if not _is_a_name(name):
            stats.skipped += 1
            continue

        normalised = normalise_name(name)
        if normalised in existing:
            stats.existing += 1
            continue

        competitor = Competitor(
            business_id=business.id,
            name=name[:200],
            name_normalized=normalised[:200],
            discovery_source=CompetitorSource.MANUAL,
            city_key=business.city_key,
            category_key=business.category_key,
            # Suggested, not confirmed. The owner decides whether a name a
            # model read out of their own profile is actually a rival.
            confirmed=False,
        )
        session.add(competitor)
        try:
            with session.begin_nested():
                session.flush()
        except IntegrityError:
            stats.existing += 1
            continue
        existing[normalised] = competitor
        stats.created += 1

    session.flush()
    logger.info("social competitors for business %s: %s", business.id, stats.summary())
    return stats


def by_name(session: Session, business_id: object) -> dict[str, Competitor]:
    """This business's competitors, keyed by normalised name.

    Dismissed ones are included: a watch that already points at one should
    keep pointing at it, and the dashboard filters dismissed rows out at
    read time rather than losing the link.
    """
    return {
        competitor.name_normalized: competitor
        for competitor in session.scalars(
            select(Competitor).where(Competitor.business_id == business_id)
        )
    }


def match_subject(competitors: dict[str, Competitor], subject: str | None) -> Competitor | None:
    """Which tracked competitor a finding's subject refers to, if any.

    Exact on the normalised name, then containment either way, so "Lucky
    Cement Limited" in a post matches a tracked "Lucky Cement". Deliberately
    not fuzzy: a near-match that attributes one firm's announcement to
    another is worse than no attribution at all.
    """
    if not subject:
        return None
    normalised = normalise_name(subject)
    if not normalised:
        return None
    if normalised in competitors:
        return competitors[normalised]
    for name, competitor in competitors.items():
        if len(name) >= 5 and (name in normalised or normalised in name):
            return competitor
    return None


__all__ = ["DiscoveryStats", "by_name", "discover_from_config", "match_subject"]
