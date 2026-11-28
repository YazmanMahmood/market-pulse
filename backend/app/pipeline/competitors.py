"""Competitor tracking: find a named competitor in what has already been collected.

**There is no automated competitor discovery here, deliberately.**

Two things rule it out. The catalog's per-industry `entities` are the
organisations whose announcements move a market — for construction they are
Lucky Cement, Amreli Steels and the like, which are a builder's *suppliers*,
not its rivals. And the brief's own rule is the right one: two firms sharing
an industry does not make them competitors. Generating a competitor list
from either signal would be fabrication dressed as intelligence.

So a competitor enters the system when its owner names it. What this module
adds is the part that can be done honestly: once a competitor is named,
every article already collected is searched for it, and each hit is stored
with the publisher, the URL and the date it ran. The owner gets sourced
developments about a rival they chose, not a guess about who their rivals
are.

Matching is conservative. Names are compared on word boundaries against a
normalised form, so "Habib" does not match "Habibullah", and a competitor
whose name is a common word is skipped rather than flooding the feed.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models.competitor import Competitor, CompetitorMention
from app.db.models.source import Article

logger = logging.getLogger(__name__)

# A competitor name shorter than this matches too much to be useful.
MIN_NAME_LENGTH = 4

# Words that are company names in Pakistan but also ordinary nouns. A
# competitor whose whole name is one of these is not matched on its own.
TOO_GENERIC = {
    "national",
    "pakistan",
    "punjab",
    "united",
    "premier",
    "capital",
    "city",
    "group",
    "builders",
    "developers",
    "industries",
    "limited",
    "company",
    "enterprises",
    "traders",
    "brothers",
    "sons",
}

# Dropped before matching so "Shaheen Builders (Pvt) Ltd" and "Shaheen
# Builders" are the same string.
_SUFFIXES = re.compile(r"(?i)\b(pvt|private|ltd|limited|inc|llc|co|corp|corporation|\(pvt\))\b\.?")


def normalise_name(value: str) -> str:
    """Casefolded, punctuation-stripped, suffix-free form used for matching."""
    text = _SUFFIXES.sub(" ", value or "")
    text = re.sub(r"[^\w\s؀-ۿ]+", " ", text, flags=re.UNICODE)
    return " ".join(text.lower().split())


def is_matchable(normalised: str) -> bool:
    """Whether a name is specific enough to search for.

    A name made only of generic trade words would match half the business
    press, so it is tracked but never auto-matched.
    """
    if len(normalised) < MIN_NAME_LENGTH:
        return False
    words = [w for w in normalised.split() if w not in TOO_GENERIC]
    return bool(words) and len("".join(words)) >= MIN_NAME_LENGTH


def _pattern(normalised: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(normalised)}(?!\w)", re.IGNORECASE)


@dataclass(slots=True)
class MentionStats:
    competitors: int = 0
    skipped_generic: int = 0
    articles_scanned: int = 0
    mentions_created: int = 0

    def summary(self) -> str:
        return (
            f"{self.competitors} competitors matched against {self.articles_scanned} articles, "
            f"{self.mentions_created} new mentions, {self.skipped_generic} names too generic"
        )


def match_competitors(session: Session, *, limit_articles: int = 1500) -> MentionStats:
    """Scan collected articles for every confirmed competitor name."""
    competitors = list(
        session.execute(
            select(Competitor).where(
                Competitor.confirmed.is_(True), Competitor.dismissed.is_(False)
            )
        ).scalars()
    )
    if not competitors:
        return MentionStats()

    searchable: list[tuple[Competitor, re.Pattern[str]]] = []
    stats = MentionStats()
    for competitor in competitors:
        normalised = competitor.name_normalized or normalise_name(competitor.name)
        if not is_matchable(normalised):
            stats.skipped_generic += 1
            continue
        searchable.append((competitor, _pattern(normalised)))
    stats.competitors = len(searchable)
    if not searchable:
        logger.info("competitors: %s", stats.summary())
        return stats

    articles = list(
        session.execute(
            select(Article).order_by(Article.published_at.desc().nullslast()).limit(limit_articles)
        ).scalars()
    )
    stats.articles_scanned = len(articles)

    existing = {
        (row.competitor_id, row.article_id)
        for row in session.execute(select(CompetitorMention)).scalars()
    }

    for article in articles:
        haystack = normalise_name(f"{article.title} {article.excerpt or ''}")
        for competitor, pattern in searchable:
            if (competitor.id, article.id) in existing:
                continue
            found = pattern.search(haystack)
            if not found:
                continue
            start = max(0, found.start() - 90)
            session.add(
                CompetitorMention(
                    competitor_id=competitor.id,
                    article_id=article.id,
                    matched_text=competitor.name[:200],
                    context=haystack[start : found.end() + 110],
                )
            )
            try:
                session.flush()
            except IntegrityError:
                session.rollback()
                continue
            existing.add((competitor.id, article.id))
            stats.mentions_created += 1

    logger.info("competitors: %s", stats.summary())
    return stats


__all__ = ["MentionStats", "is_matchable", "match_competitors", "normalise_name"]
