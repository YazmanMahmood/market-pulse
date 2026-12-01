"""Events -> insights.

An `Insight` is what a user actually reads. One insight can stand on several
events: when Dawn, Business Recorder and The News all write up the same petrol
price notification, the feed shows one item carrying three sources rather than
three items saying the same thing.

What this step does *not* do is write prose. Every field is either copied from
the publisher, derived from the catalog, or computed from the match — there is
no generated narrative, and `summary` is the publisher's own excerpt. When the
LLM step lands it will add `why_it_matters` and a written summary alongside
these, under a different `producer` value, so the two remain distinguishable.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog.loader import get_category
from app.db.models.enums import DataOrigin, ImpactLevel, InsightCategory
from app.db.models.event import Event, EventCategory, EventInput
from app.db.models.intelligence import Insight
from app.db.models.source import Article, Source
from app.matching.dedupe import same_story

logger = logging.getLogger(__name__)

PRODUCER = "rules-1"

# How far back to look for an insight describing the same event. Wire pickup
# of a Pakistani business story is same-day or next-morning; beyond that, a
# similar headline is usually a genuine follow-up ("prices raised again").
CONSOLIDATION_WINDOW = timedelta(hours=48)

# Relevance score -> how loudly to present it. These are match strengths, not
# predictions, and the API labels them as such.
IMPACT_THRESHOLDS: tuple[tuple[float, ImpactLevel], ...] = (
    (0.85, ImpactLevel.HIGH),
    (0.60, ImpactLevel.MEDIUM),
)

# Event types that describe something going wrong are raised a level: a fuel
# shortage at 0.62 deserves more attention than a background piece at 0.62.
ESCALATED_CATEGORIES = frozenset({InsightCategory.RISK, InsightCategory.COST_CHANGE})


@dataclass(slots=True)
class InsightStats:
    considered: int = 0
    created: int = 0
    consolidated: int = 0
    skipped: int = 0

    def summary(self) -> str:
        return (
            f"{self.considered} events considered, {self.created} insights created, "
            f"{self.consolidated} consolidated into existing insights, {self.skipped} skipped"
        )


def classify(event: Event, category_key: str) -> InsightCategory:
    """Map a tagged event onto the tab it belongs on.

    The mapping lives in the category YAML (`event_types[].insight_category`),
    so adding an industry never means editing a lookup table here.
    """
    if not event.event_type:
        return InsightCategory.INDUSTRY_INTEL
    try:
        category = get_category(category_key)
    except Exception:
        logger.warning("event %s references unknown category %s", event.id, category_key)
        return InsightCategory.INDUSTRY_INTEL

    for event_type in category.event_types:
        if event_type.key == event.event_type:
            return InsightCategory(event_type.insight_category)
    return InsightCategory.INDUSTRY_INTEL


def impact_for(score: float, category: InsightCategory) -> ImpactLevel:
    level = ImpactLevel.LOW
    for threshold, candidate in IMPACT_THRESHOLDS:
        if score >= threshold:
            level = candidate
            break

    if category in ESCALATED_CATEGORIES:
        if level is ImpactLevel.MEDIUM:
            return ImpactLevel.HIGH
        if level is ImpactLevel.LOW and score >= 0.5:
            return ImpactLevel.MEDIUM
    return level


def _evidence_entry(source: Source, article: Article, event: Event) -> dict[str, Any]:
    """One citable source behind an insight. Always a real, fetched URL."""
    return {
        "source_name": source.name,
        "source_domain": source.domain,
        "url": article.canonical_url,
        "title": article.title,
        "published_at": article.published_at.isoformat() if article.published_at else None,
        "event_id": str(event.id),
    }


def _find_consolidation_target(session: Session, event: Event, category_key: str) -> Insight | None:
    """An existing insight describing the same event, if there is one.

    Candidates are narrowed to the same industry and a tight time window
    before any text comparison.

    Deliberately *not* narrowed by insight category. Classification depends on
    which event-type phrase a given publisher happened to use, and the two
    write-ups of the same petrol notification diverged on exactly that:

        "Govt cuts petrol price by Rs3 ... ex-depot"  -> price_notification
        "Petrol price reduced by Rs3 ..."             -> no phrase matched

    Filtering on the result would have split one event into two items on two
    different tabs. The merge instead keeps the more specific classification,
    which `build_insight` applies.
    """
    reference = event.published_at or datetime.now(UTC)
    window_start = reference - CONSOLIDATION_WINDOW
    window_end = reference + CONSOLIDATION_WINDOW

    candidates = session.scalars(
        select(Insight)
        .where(
            Insight.category_key == category_key,
            Insight.producer == PRODUCER,
            Insight.published_at.is_not(None),
            Insight.published_at >= window_start,
            Insight.published_at <= window_end,
        )
        .order_by(Insight.published_at.desc())
        .limit(50)
    ).all()

    for candidate in candidates:
        verdict = same_story(candidate.title, event.title)
        if verdict.is_duplicate:
            logger.info(
                "consolidating event %s into insight %s (%s)",
                event.id,
                candidate.id,
                verdict.reason,
            )
            return candidate
    return None


def build_insight(session: Session, event: Event) -> tuple[Insight | None, bool]:
    """Create or extend the insight for one event.

    Returns `(insight, created)`. `created` is False when the event was folded
    into an insight that already existed.
    """
    top = session.scalars(
        select(EventCategory)
        .where(EventCategory.event_id == event.id)
        .order_by(EventCategory.score.desc())
        .limit(1)
    ).first()
    if top is None:
        return None, False

    article = session.get(Article, event.article_id)
    if article is None:  # pragma: no cover - FK makes this unreachable
        return None, False
    source = session.get(Source, article.source_id)
    if source is None:  # pragma: no cover
        return None, False

    insight_category = classify(event, top.category_key)
    existing = _find_consolidation_target(session, event, top.category_key)

    if existing is not None:
        entry = _evidence_entry(source, article, event)
        known = {item.get("url") for item in existing.evidence}
        if entry["url"] not in known:
            # JSONB columns are replaced wholesale; mutating in place does not
            # mark the attribute dirty and the write would be lost.
            existing.evidence = [*existing.evidence, entry]

        # A second write-up can be more informative than the first. Take the
        # more specific classification and the stronger match, so the merged
        # item is at least as good as either source alone.
        if (
            existing.category is InsightCategory.INDUSTRY_INTEL
            and insight_category is not InsightCategory.INDUSTRY_INTEL
        ):
            existing.category = insight_category
        if existing.confidence is None or top.score > existing.confidence:
            existing.confidence = round(top.score, 4)
        # Same rule as the category above, for the same reason: the first
        # write-up of a petrol notification may carry no event vocabulary at
        # all while the second does, and the merged item should keep the
        # classification rather than the order the feeds happened to arrive.
        if existing.event_taxonomy_key is None and event.event_taxonomy_key is not None:
            existing.event_taxonomy_key = event.event_taxonomy_key
        existing.impact_level = impact_for(existing.confidence or top.score, existing.category)
        return existing, False

    input_keys = sorted(
        session.scalars(select(EventInput.input_key).where(EventInput.event_id == event.id)).all()
    )

    insight = Insight(
        business_id=None,  # market-wide; reaches businesses via InsightMatch
        event_id=event.id,
        category=insight_category,
        title=event.title,
        # The publisher's own words. Nothing is generated here.
        summary=event.excerpt or event.title,
        why_it_matters=None,
        impact_level=impact_for(top.score, insight_category),
        confidence=round(top.score, 4),
        source_name=source.name,
        source_url=event.source_url,
        published_at=event.published_at,
        category_key=top.category_key,
        event_taxonomy_key=event.event_taxonomy_key,
        region_keys=list(event.region_keys or []),
        input_keys=input_keys,
        recommended_actions=[],
        evidence=[_evidence_entry(source, article, event)],
        origin=DataOrigin.LIVE,
        producer=PRODUCER,
    )
    session.add(insight)
    session.flush()
    return insight, True


def consolidated_event_ids(session: Session) -> set[str]:
    """Event ids that are already represented inside some insight's evidence.

    A consolidated event has no insight of its own — that is the point — so
    `Insight.event_id` does not mention it and the pending query would hand it
    back on every run, re-walking the candidate list forever. The evidence
    list is the record of what has been absorbed, so it is what we exclude on.

    Read in full rather than queried with a JSON operator because the
    expression differs between PostgreSQL and SQLite, and the row count here
    is one per distinct story rather than one per article.
    """
    referenced: set[str] = set()
    for (evidence,) in session.execute(select(Insight.evidence)):
        for item in evidence or ():
            event_id = item.get("event_id") if isinstance(item, dict) else None
            if event_id:
                referenced.add(str(event_id))
    return referenced


def build_pending_insights(session: Session, *, limit: int | None = None) -> InsightStats:
    """Turn every event with no insight into one."""
    stats = InsightStats()
    already_absorbed = consolidated_event_ids(session)

    query = (
        select(Event)
        .outerjoin(Insight, Insight.event_id == Event.id)
        .where(Insight.id.is_(None))
        .order_by(Event.published_at.asc().nullsfirst())
    )
    if limit is not None:
        query = query.limit(limit)

    for event in session.scalars(query).all():
        if str(event.id) in already_absorbed:
            continue
        stats.considered += 1
        insight, created = build_insight(session, event)
        if insight is None:
            stats.skipped += 1
        elif created:
            stats.created += 1
        else:
            stats.consolidated += 1

    session.commit()
    logger.info("insight build complete: %s", stats.summary())
    return stats
