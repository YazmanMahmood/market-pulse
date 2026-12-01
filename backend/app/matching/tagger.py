"""Turn an article into a tagged `Event`.

The rules are deliberately explicit rather than learned, because every number
the product shows a user has to be explainable. A tag carries the exact
phrases that produced it, and the API hands those phrases to the UI, so
"why am I seeing this?" is always answerable from stored data.

Scoring
-------
Each distinct (kind, key) that matched contributes `weight x field multiplier`,
counting its best field only — a term in both the headline and the summary is
not worth more than a term in the headline.

    category keyword   2.0      headline   x2.0
    named entity       2.0      summary    x1.0
    key input          1.5
    event-type phrase  1.0

The raw total is squashed to 0..1 with `1 - exp(-raw / SATURATION)`, so a
story mentioning eight cement terms does not outrank everything else forever.

The gate
--------
A score alone is not enough to tag a category. One generic word would
otherwise do it: "crush" is an aggregate in construction and a cricket result
everywhere else, "gas" is an input and a news topic. So a category is assigned
only when the article either names the industry or an entity in it, or
mentions at least two different inputs belonging to it. This is the single
most important rule in the file — without it the feed fills with sport.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.event import Event, EventCategory, EventInput
from app.db.models.source import Article
from app.matching import business_events
from app.matching.geography import GeographyVerdict, classify
from app.matching.keywords import TermKind, get_keyword_index

logger = logging.getLogger(__name__)

EXTRACTOR_VERSION = "rules-1"

TERM_WEIGHTS: dict[TermKind, float] = {
    TermKind.CATEGORY: 2.0,
    TermKind.ENTITY: 2.0,
    TermKind.INPUT: 1.5,
    TermKind.EVENT_TYPE: 1.0,
    TermKind.REGION: 0.0,  # regions locate a story, they do not categorise it
}

TITLE_MULTIPLIER = 2.0
EXCERPT_MULTIPLIER = 1.0

# Controls how quickly the score approaches 1. At raw=4 the score is ~0.63,
# at raw=8 ~0.86: roughly, "two strong signals is a good match".
SATURATION = 4.0

# Below this a tag is noise rather than a weak signal.
#
# 0.45 is chosen to sit just above the score of a lone category keyword found
# only in the summary (raw 2.0 -> 0.39). In practice that makes the rule:
#
#     name the industry in the HEADLINE (raw 4.0 -> 0.63), or
#     show at least two independent signals anywhere (raw >= 3.5 -> 0.58)
#
# One generic word buried in a summary is how "Pakistan rises 17 places in UN
# e-governance ranking" became a construction story — it says "infrastructure"
# once. The cost of the floor is the occasional weak-but-real item; the
# benefit is a feed a business owner can trust at a glance.
MIN_CATEGORY_SCORE = 0.45


@dataclass(slots=True)
class CategoryTag:
    category_key: str
    score: float
    matched_terms: list[str] = field(default_factory=list)
    input_keys: dict[str, list[str]] = field(default_factory=dict)
    event_type_keys: list[str] = field(default_factory=list)
    entity_names: list[str] = field(default_factory=list)


@dataclass(slots=True)
class TagResult:
    categories: list[CategoryTag] = field(default_factory=list)
    region_keys: list[str] = field(default_factory=list)
    # Every phrase that matched, grouped by field, for the "why" panel.
    matched_keywords: dict[str, list[str]] = field(default_factory=dict)
    geography: GeographyVerdict | None = None

    @property
    def is_relevant(self) -> bool:
        return bool(self.categories)

    @property
    def rejected_as_foreign(self) -> bool:
        return self.geography is not None and self.geography.is_foreign

    @property
    def top_category(self) -> CategoryTag | None:
        return self.categories[0] if self.categories else None


def tag_text(title: str, excerpt: str | None) -> TagResult:
    """Score one title/excerpt pair against the whole catalog."""
    # Geography first: a foreign story is dropped before scoring, because the
    # commodity vocabulary is identical and the score cannot tell them apart.
    verdict = classify(title, excerpt)
    if verdict.is_foreign:
        return TagResult(geography=verdict)

    index = get_keyword_index()
    title_hits = index.scan(title)
    excerpt_hits = index.scan(excerpt)

    # Best field multiplier per distinct (kind, key), plus the phrases that
    # produced it.
    best: dict[tuple[TermKind, str, str | None], float] = {}
    phrases: dict[tuple[TermKind, str, str | None], set[str]] = {}

    # Categories for which a term was found that is specific enough to decide
    # membership on its own. See the gate discussion in the module docstring.
    gated: set[str] = set()

    for hits, multiplier in ((title_hits, TITLE_MULTIPLIER), (excerpt_hits, EXCERPT_MULTIPLIER)):
        for phrase, terms in hits.terms.items():
            for term in terms:
                identity = (term.kind, term.key, term.category_key)
                best[identity] = max(best.get(identity, 0.0), multiplier)
                phrases.setdefault(identity, set()).add(phrase)
                if term.is_gate and term.category_key is not None:
                    gated.add(term.category_key)

    region_keys = sorted({key for (kind, key, _) in best if kind is TermKind.REGION})

    categories = _score_categories(best, phrases, gated)
    categories.sort(key=lambda tag: (-tag.score, tag.category_key))

    return TagResult(
        categories=categories,
        region_keys=region_keys,
        matched_keywords={
            "title": sorted(title_hits.terms),
            "excerpt": sorted(excerpt_hits.terms),
        },
        geography=verdict,
    )


def _score_categories(
    best: dict[tuple[TermKind, str, str | None], float],
    phrases: dict[tuple[TermKind, str, str | None], set[str]],
    gated: set[str],
) -> list[CategoryTag]:
    raw: dict[str, float] = {}
    terms_by_category: dict[str, set[str]] = {}
    inputs_by_category: dict[str, dict[str, list[str]]] = {}
    events_by_category: dict[str, set[str]] = {}
    entities_by_category: dict[str, set[str]] = {}
    # Distinct inputs per category: two of them also open the gate.
    input_counts: dict[str, set[str]] = {}

    for (kind, key, category_key), multiplier in best.items():
        if category_key is None or kind is TermKind.REGION:
            continue
        weight = TERM_WEIGHTS[kind]
        raw[category_key] = raw.get(category_key, 0.0) + weight * multiplier

        matched = phrases[(kind, key, category_key)]
        terms_by_category.setdefault(category_key, set()).update(matched)

        if kind is TermKind.ENTITY:
            entities_by_category.setdefault(category_key, set()).add(key)
        if kind is TermKind.INPUT:
            input_counts.setdefault(category_key, set()).add(key)
            inputs_by_category.setdefault(category_key, {})[key] = sorted(matched)
        if kind is TermKind.EVENT_TYPE:
            events_by_category.setdefault(category_key, set()).add(key)

    tags: list[CategoryTag] = []
    for category_key, total in raw.items():
        passes_gate = category_key in gated or len(input_counts.get(category_key, ())) >= 2
        if not passes_gate:
            continue
        score = 1.0 - math.exp(-total / SATURATION)
        if score < MIN_CATEGORY_SCORE:
            continue
        tags.append(
            CategoryTag(
                category_key=category_key,
                score=round(score, 4),
                matched_terms=sorted(terms_by_category.get(category_key, ())),
                input_keys=inputs_by_category.get(category_key, {}),
                event_type_keys=sorted(events_by_category.get(category_key, ())),
                entity_names=sorted(entities_by_category.get(category_key, ())),
            )
        )
    return tags


def tag_article(article: Article) -> TagResult:
    return tag_text(article.title, article.excerpt)


def build_event(session: Session, article: Article) -> Event | None:
    """Create the `Event` for an article, or None if nothing matched.

    An article that matches no category is left untagged rather than stored
    as an event nobody will ever see. It stays in `articles`, so re-running
    the tagger after a config change can pick it up.
    """
    result = tag_article(article)
    if not result.is_relevant:
        return None

    top = result.categories[0]
    event_type = next(iter(top.event_type_keys), None)
    verdict = business_events.classify(
        article.title,
        article.excerpt,
        category_key=top.category_key,
        event_type_key=event_type,
    )

    event = Event(
        article_id=article.id,
        title=article.title,
        excerpt=article.excerpt,
        source_url=article.canonical_url,
        published_at=article.published_at,
        region_keys=result.region_keys,
        matched_keywords=result.matched_keywords,
        extractor_version=EXTRACTOR_VERSION,
        # The strongest category's first event-type phrase decides the kind of
        # event. Null when the article matched an industry but none of its
        # event vocabulary, which is common for background pieces.
        event_type=event_type,
        # ...and that is exactly the case the taxonomy scanner covers, so the
        # cross-industry axis is filled even where the industry one is not.
        event_taxonomy_key=verdict.key if verdict else None,
        event_taxonomy_evidence=(
            {"via": verdict.via, "phrases": list(verdict.matched_phrases)} if verdict else {}
        ),
    )
    session.add(event)
    session.flush()

    seen_inputs: set[str] = set()
    for tag in result.categories:
        session.add(
            EventCategory(
                event_id=event.id,
                category_key=tag.category_key,
                score=tag.score,
                matched_terms=tag.matched_terms,
            )
        )
        for input_key, matched in tag.input_keys.items():
            # An input key can belong to more than one category (diesel is an
            # input to construction and to food logistics). The event records
            # it once.
            if input_key in seen_inputs:
                continue
            seen_inputs.add(input_key)
            session.add(EventInput(event_id=event.id, input_key=input_key, matched_terms=matched))

    session.flush()
    return event


def tag_pending_articles(session: Session, *, limit: int | None = None) -> TagStats:
    """Tag every article that has no event yet."""
    stats = TagStats()
    query = (
        select(Article)
        .outerjoin(Event, Event.article_id == Article.id)
        .where(Event.id.is_(None))
        .order_by(Article.published_at.desc().nullslast())
    )
    if limit is not None:
        query = query.limit(limit)

    for article in session.scalars(query).all():
        stats.considered += 1
        try:
            event = build_event(session, article)
        except Exception:
            logger.exception("tagging failed for article %s", article.id)
            session.rollback()
            stats.failed += 1
            continue
        if event is None:
            stats.skipped += 1
        else:
            stats.tagged += 1

    session.commit()
    return stats


@dataclass(slots=True)
class TagStats:
    considered: int = 0
    tagged: int = 0
    skipped: int = 0
    failed: int = 0

    def summary(self) -> str:
        return (
            f"{self.considered} articles considered, {self.tagged} tagged, "
            f"{self.skipped} not relevant, {self.failed} failed"
        )
