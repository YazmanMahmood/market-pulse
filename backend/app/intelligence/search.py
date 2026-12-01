"""Historical search over the stored intelligence archive.

What this answers that the feed cannot: *"what has happened to diesel prices
in Sindh since August, and who said so?"* The feed is a ranked stream of what
is new and matched; search is a query over everything collected, on the two
classification axes plus geography, time, commodity and who published it.

Four decisions shape the implementation.

**Two scopes, and the difference is reported.** `mine` searches what reached
this business through `insight_matches`. `market` searches the whole
market-wide archive, including stories this business was never matched to.
Both are legitimate questions with different answers, so when `mine` comes
back empty the response also carries how many rows `market` holds: a reader
who found nothing in their own feed should be told whether the event did not
happen or merely did not reach them. Those are different facts and they look
identical otherwise.

**Ranking is the agent's ranking.** `matching/textsearch` is shared with the
monitoring agent's `search_*` tools, so a query typed into the box returns
the same rows as the identical query the agent runs on the user's behalf.
The score cliff comes with it, which means a text search can legitimately
return three rows when ten were asked for -- and the response says so, rather
than letting a short page look like a bug.

**One query, then Python.** The candidate pool is fetched once with the
filters SQL can do portably (scope, text, dates), and everything else --
regions, inputs, source tier, and all six facet counts -- is computed over
that pool in memory. The alternative was eight round trips that could
disagree with each other. The cost is `POOL_LIMIT`: a query whose SQL-side
filters match more rows than that is answered from the newest `POOL_LIMIT` of
them, and `pool_exhausted` says so on the way out. At the archive's current
size -- thousands of insights, not millions -- it does not fire. When it
starts to, the fix is a `tsvector` column and SQL-side faceting, not a
bigger number here.

**Facets are leave-one-out.** The count beside "Supply shortage" is how many
rows you get if you add that filter to the ones already applied -- not how
many exist overall, which would promise rows the other filters have already
excluded. This is the part of a faceted search that is always wrong when it
is done the easy way, and it is wrong in the direction that wastes the
reader's time.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any, Literal

from sqlalchemy import Select, null, or_, select
from sqlalchemy.orm import Session

from app.catalog.events import event_type_label
from app.db.models.enums import InsightCategory
from app.db.models.intelligence import Insight, InsightMatch
from app.db.models.source import Source
from app.matching import credibility
from app.matching.textsearch import any_term, coverage, tokenise

MAX_LIMIT = 50

#: How many rows one search reads. See the module docstring: this is the
#: ceiling on a single answer, not on the archive.
POOL_LIMIT = 1000

#: Facet lists are cut here. A filter bar with sixty entries is a list, not
#: a filter, and the long tail stays reachable by typing the term instead.
MAX_FACET_VALUES = 20

Scope = Literal["mine", "market"]
Sort = Literal["relevance", "newest", "oldest", "credibility"]


@dataclass(frozen=True, slots=True)
class SearchQuery:
    """Everything a search can ask. All of it optional."""

    scope: Scope = "mine"
    text: str | None = None
    event_types: tuple[str, ...] = ()
    categories: tuple[InsightCategory, ...] = ()
    category_keys: tuple[str, ...] = ()
    region_keys: tuple[str, ...] = ()
    input_keys: tuple[str, ...] = ()
    source_tiers: tuple[str, ...] = ()
    published_from: date | None = None
    published_to: date | None = None
    include_dismissed: bool = False
    sort: Sort = "relevance"
    limit: int = 20
    offset: int = 0

    @property
    def query_text(self) -> str:
        return (self.text or "").strip()

    @property
    def has_text(self) -> bool:
        return bool(self.query_text)


@dataclass(frozen=True, slots=True)
class FacetValue:
    key: str
    label: str
    count: int


@dataclass(frozen=True, slots=True)
class SearchHit:
    insight: Insight
    #: None in `market` scope, where there is no match row by definition.
    match: InsightMatch | None
    #: 0 when the query carried no text; the coverage score otherwise.
    text_score: int
    source_tier: str | None
    source_credibility: float
    source_credibility_reason: str


@dataclass(frozen=True, slots=True)
class SearchResult:
    hits: tuple[SearchHit, ...]
    total: int
    scope: Scope
    facets: dict[str, list[FacetValue]]
    #: True when the relevance cliff cut the result below what matched.
    truncated_by_relevance: bool
    #: True when the SQL-side filters matched more rows than `POOL_LIMIT`.
    pool_exhausted: bool
    #: Set only when `mine` returned nothing: how many rows the market-wide
    #: archive holds for the same query.
    market_total: int | None = None


# ---------------------------------------------------------------------------
# Candidate rows
# ---------------------------------------------------------------------------


def _day_bounds(value: date, *, end: bool) -> datetime:
    """A date filter is inclusive of its whole day at both ends.

    A reader who types the same date in both boxes means "that day", and a
    naive `<= date` against a timestamp column excludes everything published
    after midnight -- which is all of it.
    """
    return datetime.combine(value, time.max if end else time.min)


def _candidates(business_id: Any, query: SearchQuery) -> Select[Insight, Any]:
    """Scope, text and dates in SQL. Everything else is done in Python.

    The division is not arbitrary: these three are the filters that run
    identically on PostgreSQL and SQLite and that cut the row count hard.
    Regions and inputs are JSON columns whose containment operator is
    PostgreSQL-only -- the constraint `db/base.py` documents -- and the tier
    lives on a different table from the name the insight stored.
    """
    # `Select[Insight, Any]`: the second column is a match id in `mine`
    # scope and a literal NULL in `market`, and the variadic generic is
    # invariant, so the two branches need a declared common type.
    statement: Select[Insight, Any]
    if query.scope == "market":
        # No join to `insight_matches`: that is the whole difference between
        # the scopes. `business_id IS NULL` keeps it to market-wide rows; an
        # insight generated for one business is that business's private row
        # and has no place in another tenant's market search.
        statement = select(Insight, null().label("match_id")).where(Insight.business_id.is_(None))
    else:
        statement = (
            select(Insight, InsightMatch.id.label("match_id"))
            .join(InsightMatch, InsightMatch.insight_id == Insight.id)
            .where(InsightMatch.business_id == business_id)
        )
        if not query.include_dismissed:
            statement = statement.where(InsightMatch.dismissed_at.is_(None))

    if query.published_from is not None:
        statement = statement.where(
            Insight.published_at >= _day_bounds(query.published_from, end=False)
        )
    if query.published_to is not None:
        statement = statement.where(
            Insight.published_at <= _day_bounds(query.published_to, end=True)
        )
    if query.has_text:
        terms = [query.query_text]
        statement = statement.where(
            or_(any_term(Insight.title, terms), any_term(Insight.summary, terms))
        )

    # Newest first, so that a pool smaller than the matching set holds the
    # most recent rows rather than an arbitrary page of old ones.
    return statement.order_by(Insight.published_at.desc().nulls_last(), Insight.id)


def _source_standing(session: Session) -> dict[str, credibility.Credibility]:
    """Every source's standing, keyed by the name an insight stores.

    Keyed by `Source.name` rather than by id because `Insight.source_name`
    is a copy of the publisher's name, not a foreign key -- so an insight
    keeps its attribution after a source leaves the registry. The cost of
    that choice is this lookup; the benefit is that evidence does not
    evaporate.
    """
    return {
        source.name: credibility.assess(
            tier=source.tier,
            consecutive_failures=source.consecutive_failures,
            last_fetched_at=source.last_fetched_at,
            last_status=source.last_status,
            enabled=source.enabled,
        )
        for source in session.scalars(select(Source)).all()
    }


# ---------------------------------------------------------------------------
# One candidate, fully annotated
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Candidate:
    insight: Insight
    match_id: Any
    text_score: int
    tier: str | None
    standing: credibility.Credibility | None

    @property
    def published(self) -> float:
        value = self.insight.published_at
        return value.timestamp() if value else 0.0


def _load(session: Session, business_id: Any, query: SearchQuery) -> tuple[list[_Candidate], bool]:
    rows = session.execute(_candidates(business_id, query).limit(POOL_LIMIT + 1)).all()
    exhausted = len(rows) > POOL_LIMIT
    rows = rows[:POOL_LIMIT]

    standing = _source_standing(session)
    groups = tokenise([query.query_text]) if query.has_text else []

    out: list[_Candidate] = []
    for insight, match_id in rows:
        source = standing.get(insight.source_name)
        out.append(
            _Candidate(
                insight=insight,
                match_id=match_id,
                text_score=coverage(groups, insight.title, insight.summary) if groups else 0,
                tier=source.tier if source else None,
                standing=source,
            )
        )
    return out, exhausted


#: The Python-side filters, one per facet, so each can be left out by name
#: when its own facet is counted.
_FILTERS: dict[str, Callable[[_Candidate, SearchQuery], bool]] = {
    "event_types": lambda c, q: not q.event_types or c.insight.event_taxonomy_key in q.event_types,
    "categories": lambda c, q: not q.categories or c.insight.category in q.categories,
    "category_keys": lambda c, q: not q.category_keys or c.insight.category_key in q.category_keys,
    "regions": lambda c, q: (
        not q.region_keys or bool(set(c.insight.region_keys or ()) & set(q.region_keys))
    ),
    "inputs": lambda c, q: (
        not q.input_keys or bool(set(c.insight.input_keys or ()) & set(q.input_keys))
    ),
    "source_tiers": lambda c, q: not q.source_tiers or c.tier in q.source_tiers,
}


def _passes(candidate: _Candidate, query: SearchQuery, *, skip: str | None = None) -> bool:
    if query.has_text and candidate.text_score == 0:
        return False
    return all(check(candidate, query) for name, check in _FILTERS.items() if name != skip)


# ---------------------------------------------------------------------------
# Facets
# ---------------------------------------------------------------------------

#: What each facet counts, given one candidate. A list because a row can
#: carry several regions or inputs and belongs in each of their buckets.
_FACET_VALUES: dict[str, Callable[[_Candidate], Sequence[str | None]]] = {
    "event_types": lambda c: [c.insight.event_taxonomy_key],
    "categories": lambda c: [c.insight.category.value],
    "category_keys": lambda c: [c.insight.category_key],
    "regions": lambda c: list(c.insight.region_keys or ()),
    "inputs": lambda c: list(c.insight.input_keys or ()),
    "source_tiers": lambda c: [c.tier],
}


def _identity(key: str) -> str:
    return key


_FACET_LABELS: dict[str, Callable[[str], str]] = {
    "event_types": lambda key: event_type_label(key) or key,
}


def _facets(pool: list[_Candidate], query: SearchQuery) -> dict[str, list[FacetValue]]:
    facets: dict[str, list[FacetValue]] = {}
    for name, values_of in _FACET_VALUES.items():
        counts: dict[str, int] = {}
        for candidate in pool:
            if not _passes(candidate, query, skip=name):
                continue
            for value in values_of(candidate):
                # Null is not a facet. Offering "unclassified" as a
                # clickable filter invites a reader to treat the
                # classifier's silence as a category, which it is not.
                if value:
                    counts[value] = counts.get(value, 0) + 1

        label: Callable[[str], str] = _FACET_LABELS.get(name, _identity)
        facets[name] = [
            FacetValue(key=key, label=label(key), count=count)
            for key, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[
                :MAX_FACET_VALUES
            ]
        ]
    return facets


# ---------------------------------------------------------------------------
# The search
# ---------------------------------------------------------------------------


def _sorted(matched: list[_Candidate], sort: Sort) -> list[_Candidate]:
    if sort == "newest":
        return sorted(matched, key=lambda c: -c.published)
    if sort == "oldest":
        return sorted(matched, key=lambda c: c.published)
    if sort == "credibility":
        return sorted(
            matched,
            key=lambda c: (-(c.standing.score if c.standing else 0.0), -c.published),
        )
    # Relevance. With no text query every row scores zero and this degrades
    # to recency, which is the honest fallback: there is nothing to be more
    # relevant *to*.
    return sorted(matched, key=lambda c: (-c.text_score, -c.published))


def _apply_cliff(matched: list[_Candidate], query: SearchQuery) -> tuple[list[_Candidate], bool]:
    """`textsearch.rank`'s score cliff, applied so the caller can report it.

    Rows scoring more than one point below the best are dropped even if that
    leaves fewer than were asked for: without it, a query like "cement price
    lahore" that nothing really answers comes back padded with stories that
    merely say "Lahore", and the honest answer -- that the archive has no
    cement price story -- arrives looking like four weak ones.
    """
    if not query.has_text or not matched:
        return matched, False
    best = max(candidate.text_score for candidate in matched)
    kept = [candidate for candidate in matched if candidate.text_score >= best - 1]
    return kept, len(kept) < len(matched)


def _hit(candidate: _Candidate, session: Session) -> SearchHit:
    return SearchHit(
        insight=candidate.insight,
        match=(
            session.get(InsightMatch, candidate.match_id)
            if candidate.match_id is not None
            else None
        ),
        text_score=candidate.text_score,
        source_tier=candidate.tier,
        source_credibility=candidate.standing.score if candidate.standing else 0.0,
        source_credibility_reason=(
            candidate.standing.reason if candidate.standing else "source not in the registry"
        ),
    )


def search(session: Session, business_id: Any, query: SearchQuery) -> SearchResult:
    """Run one search, count its facets, and say what was left out."""
    pool, exhausted = _load(session, business_id, query)
    matched = [candidate for candidate in pool if _passes(candidate, query)]
    matched, truncated = _apply_cliff(matched, query)
    ordered = _sorted(matched, query.sort)
    page = ordered[query.offset : query.offset + query.limit]

    market_total: int | None = None
    if query.scope == "mine" and not matched:
        # Computed only when the personalised scope came back empty, because
        # that is the only moment the number changes what the reader should
        # conclude -- and it costs a second pass.
        market_total = count(session, business_id, dataclasses.replace(query, scope="market"))

    return SearchResult(
        hits=tuple(_hit(candidate, session) for candidate in page),
        total=len(matched),
        scope=query.scope,
        facets=_facets(pool, query),
        truncated_by_relevance=truncated,
        pool_exhausted=exhausted,
        market_total=market_total,
    )


def count(session: Session, business_id: Any, query: SearchQuery) -> int:
    """How many rows this query matches, without building the page."""
    pool, _ = _load(session, business_id, query)
    matched = [candidate for candidate in pool if _passes(candidate, query)]
    matched, _ = _apply_cliff(matched, query)
    return len(matched)
