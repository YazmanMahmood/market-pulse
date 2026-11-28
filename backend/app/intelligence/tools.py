"""The functions Groq may ask the backend to run.

A fixed registry. The model emits a name and a JSON string; the backend looks
the name up, validates the arguments into a Pydantic model, runs a query it
wrote itself, and returns rows. The model never sees a table, a column or a
connection, and there is no code path from a model's output to SQL text.

Five guarantees, each enforced here rather than trusted:

**The tenant is not a parameter.** Every query filters on
`context.business.id`, which came from the access token or the scheduler's own
loop. No tool accepts a business id, so there is nothing for a model to
confuse or an injected instruction to redirect.

**An unknown name is refused.** Not guessed at, not fuzzy-matched. The model
gets back an error it can read and another turn to get it right.

**Arguments are validated and clamped.** `limit`, `days` and list lengths are
bounded by the schema and then again by the model, so a request for fifty
thousand rows comes back as twenty-five.

**Reads are reads.** Eight of the nine tools only select. The ninth,
`save_intelligence_findings`, writes rows for the caller's own business and
nothing else.

**Facts come from the ledger, not from the model.** Every row a search returns
is recorded in `context.retrieved`, keyed by its URL. When the model saves a
finding it supplies the interpretation and the URL it is about; the headline,
the publisher and the date are copied from the ledger entry. A finding citing
a URL the backend never fetched is rejected outright. This is what makes "it
cannot fabricate a source" a property of the code rather than a hope about the
prompt.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import false, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models.ai import (
    AIToolCall,
    IntelligenceConfig,
    IntelligenceFinding,
    IntelligenceRun,
)
from app.db.models.business import Business
from app.db.models.competitor import Competitor, CompetitorMention
from app.db.models.enums import FindingStance, ImpactLevel, InsightCategory
from app.db.models.intelligence import IndicatorValue, Insight, MarketIndicator
from app.db.models.materials import MaterialPrice, MaterialProduct
from app.db.models.projects import ProjectAnnouncement
from app.db.models.source import Article, Source
from app.intelligence.profile import get_profile, profile_as_dict
from app.providers.llm import ToolSpec
from app.text.normalize import canonical_url

logger = logging.getLogger(__name__)

MAX_LIMIT = 25
MAX_DAYS = 180
MAX_TERMS = 12
MAX_TERM_CHARS = 80
# How much of a stored summary a tool returns. Enough to judge relevance;
# short because a planning conversation resends every result on every later
# turn, so each character here is paid for several times over.
SNIPPET_CHARS = 240


# ---------------------------------------------------------------------------
# Context and the retrieval ledger
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class RetrievedRow:
    """One fact the backend really returned, kept so a claim can be checked."""

    url: str
    title: str
    source_name: str
    published_on: date | None
    kind: str
    ref: str | None = None
    tool: str = ""
    # Who made the announcement, where the platform actually stored it -- a
    # project row names its organisation. Null elsewhere, and the finding then
    # falls back to the publisher, because naming the announcing body from a
    # headline would be inference dressed as a collected fact.
    announced_by: str | None = None


@dataclass(slots=True)
class ToolContext:
    """Everything a tool is allowed to know.

    `business` is the tenant and is set by the caller -- an API dependency or
    the scheduler -- never by anything the model produced.
    """

    session: Session
    business: Business
    config: IntelligenceConfig | None = None
    run: IntelligenceRun | None = None
    retrieved: dict[str, RetrievedRow] = field(default_factory=dict)
    saved: list[IntelligenceFinding] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    duplicates: int = 0
    rows_returned: int = 0

    def remember(self, row: RetrievedRow) -> None:
        if row.url:
            self.retrieved.setdefault(canonical_url(row.url), row)


# ---------------------------------------------------------------------------
# Parameter models
# ---------------------------------------------------------------------------


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Searchable(_Params):
    terms: list[str] = Field(default_factory=list, max_length=MAX_TERMS)
    days: int = Field(default=30, ge=1, le=MAX_DAYS)
    limit: int = Field(default=10, ge=1, le=MAX_LIMIT)

    def cleaned_terms(self) -> list[str]:
        out: list[str] = []
        for term in self.terms:
            text = " ".join(str(term).split()).lower()[:MAX_TERM_CHARS]
            # One- and two-character terms match half the archive; dropping
            # them is cheaper than returning noise the model has to read.
            if len(text) >= 3 and text not in out:
                out.append(text)
        return out


class NewsParams(_Searchable):
    category_keys: list[str] = Field(default_factory=list, max_length=10)
    region_keys: list[str] = Field(default_factory=list, max_length=10)
    categories: list[str] = Field(default_factory=list, max_length=8)


class PriceParams(_Params):
    terms: list[str] = Field(default_factory=list, max_length=MAX_TERMS)
    city: str | None = Field(default=None, max_length=64)
    changed_only: bool = False
    limit: int = Field(default=10, ge=1, le=MAX_LIMIT)

    def cleaned_terms(self) -> list[str]:
        return _Searchable(terms=self.terms).cleaned_terms()


class NotificationParams(_Searchable):
    departments: list[str] = Field(default_factory=list, max_length=10)


class ProjectParams(_Searchable):
    city: str | None = Field(default=None, max_length=64)
    statuses: list[str] = Field(default_factory=list, max_length=8)


class CompetitorParams(_Params):
    names: list[str] = Field(default_factory=list, max_length=MAX_TERMS)
    days: int = Field(default=90, ge=1, le=MAX_DAYS)
    limit: int = Field(default=10, ge=1, le=MAX_LIMIT)


class TenderParams(_Searchable):
    region_key: str | None = Field(default=None, max_length=64)
    open_only: bool = True


class HistoryParams(_Params):
    terms: list[str] = Field(default_factory=list, max_length=MAX_TERMS)
    city: str | None = Field(default=None, max_length=64)
    days: int = Field(default=180, ge=1, le=MAX_DAYS)
    limit: int = Field(default=5, ge=1, le=MAX_LIMIT)

    def cleaned_terms(self) -> list[str]:
        return _Searchable(terms=self.terms).cleaned_terms()


class ProfileParams(_Params):
    """No parameters. The business is the caller's own, from the token."""


class FindingIn(BaseModel):
    """One finding the model wants saved.

    Deliberately thin on facts: `source_url` identifies which retrieved row
    this is about, and everything factual is copied from that row. The model
    supplies the reading, not the record.
    """

    model_config = ConfigDict(extra="forbid")

    source_url: str = Field(min_length=5, max_length=2000)
    why_it_matters: str = Field(min_length=20, max_length=1500)
    industry: str | None = Field(default=None, max_length=120)
    affected_cities: list[str] = Field(default_factory=list, max_length=15)
    positive_impact: str | None = Field(default=None, max_length=1200)
    negative_impact: str | None = Field(default=None, max_length=1200)
    recommended_action: str | None = Field(default=None, max_length=1200)
    assumptions: list[str] = Field(default_factory=list, max_length=8)
    stance: Literal["opportunity", "threat", "mixed", "neutral"] = "neutral"
    impact_level: Literal["low", "medium", "high", "critical"] = "medium"
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class SaveFindingsParams(_Params):
    findings: list[FindingIn] = Field(default_factory=list, max_length=10)


# ---------------------------------------------------------------------------
# Query helpers
# ---------------------------------------------------------------------------


def _since(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


# Words that appear in most Pakistani business headlines, or that carry no
# meaning on their own. A term made only of these matches nothing rather than
# everything. Deliberately short: "price", "rate" and "duty" are *not* here,
# because in this corpus they are the signal.
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "from",
        "with",
        "that",
        "this",
        "into",
        "over",
        "per",
        "its",
        "are",
        "was",
        "were",
        "has",
        "have",
        "new",
        "news",
        "latest",
        "update",
        "updates",
        "report",
        "reports",
        "pakistan",
        "pakistani",
        "pakistans",
    }
)

# Words that are the *subject* of half this archive. They are real search
# terms -- a price story is what most of these queries are after -- but a row
# matching one of them and nothing else has not answered the query. They count
# towards a row's score and cannot qualify it on their own; see `_coverage`.
_WEAK_WORDS = frozenset(
    {
        "price",
        "prices",
        "pricing",
        "rate",
        "rates",
        "cost",
        "costs",
        "market",
        "markets",
        "business",
        "industry",
        "sector",
        "government",
        "govt",
        "increase",
        "increases",
        "decrease",
        "rise",
        "rises",
        "fall",
        "falls",
        "hike",
        "cut",
        "cuts",
        "import",
        "imports",
        "export",
        "exports",
        "supply",
        "demand",
        "policy",
        "news",
        "company",
    }
)

# Letters, digits and the Arabic block, so Urdu terms tokenise too.
_WORD_SPLIT = re.compile(r"[^\w؀-ۿ]+", re.UNICODE)


@lru_cache(maxsize=2048)
def _standalone(word: str) -> re.Pattern[str]:
    """`word` as a whole word, not as part of a longer one.

    The same rule `matching/keywords.py` applies, for the same reason: "sand"
    must not match "thousand", "cut" must not match "circuit", and "rate" must
    not match "corporate". The SQL filter stays a loose `ILIKE` -- word
    boundaries are not portable across PostgreSQL and SQLite -- so this is
    what turns that recall set into an answer.
    """
    return re.compile(rf"(?<!\w){re.escape(word)}(?!\w)", re.UNICODE)


def _tokenise(terms: list[str]) -> list[list[str]]:
    """Each search term as its list of content words.

    The model searches the way a person would -- "ogra diesel notification",
    "import duty on packaging film" -- and a literal `ILIKE '%...%'` on a
    phrase like that matches nothing, because no headline contains those
    exact words in that exact order. The first end-to-end run spent six tool
    calls finding zero rows in an archive that held the story.

    So a term becomes its words, and a row matches when it contains any of
    them. Recall comes from the SQL; precision comes from `_coverage`, which
    ranks a row by how much of a *single* term it covers, so a headline
    matching all three words of "ogra diesel notification" outranks one that
    merely says "price".
    """
    groups: list[list[str]] = []
    for term in terms:
        words = [
            word
            for word in _WORD_SPLIT.split(term.lower())
            if len(word) >= 3 and word not in _STOPWORDS
        ]
        if words:
            groups.append(words)
    return groups


def _any_term(column: Any, terms: list[str]) -> Any:
    """Any content word of any term appears in `column`.

    `ilike` rather than a full-text index: this has to run identically on
    PostgreSQL and on the SQLite development database, and the row counts
    here are thousands, not millions. When that stops being true, a `tsvector`
    column and a GIN index replace this one function.
    """
    words = sorted({word for group in _tokenise(terms) for word in group})
    if not words:
        # Every term was stopwords. Matching everything would be the wrong
        # answer to a query that asked for nothing.
        return false()
    return or_(*[column.ilike(f"%{word}%") for word in words])


def _coverage(groups: list[list[str]], *texts: str | None) -> int:
    """How well a row answers the query: the best single term's coverage.

    Scored per term rather than over all words together, because "diesel
    price" and "port congestion" are two different questions and a row that
    answers one of them completely is more useful than one that half-answers
    both. A complete term match scores an extra point so it sorts first.

    A row must match at least one *distinctive* word to score at all. Without
    that rule, "wheat support price" qualified a story about soybeans, on the
    word "price" alone -- which in a business-news archive is barely a filter.
    Weak words still add to the score once something distinctive has matched,
    so "cement price" still outranks "cement" on a story about both.
    """
    haystack = " ".join(text.lower() for text in texts if text)
    best = 0
    for group in groups:
        matched = [word for word in group if _standalone(word).search(haystack)]
        if not any(word not in _WEAK_WORDS for word in matched):
            continue
        best = max(best, len(matched) + 1 if len(matched) == len(group) else len(matched))
    return best


def _rank(
    rows: list[Any],
    groups: list[list[str]],
    text_of: Callable[[Any], tuple[str | None, ...]],
    *,
    limit: int,
) -> list[Any]:
    """Best coverage first, and only what is close to the best.

    Two rules, and the second is the one that matters. Rows are ranked by
    coverage, *and then* anything scoring more than one point below the best
    row is dropped -- even if that leaves fewer rows than were asked for.

    Without the cliff, a `limit` of ten is a promise to return ten rows, so a
    query like "cement price lahore" that nothing really answers comes back
    padded with stories that merely say "Lahore". The model then spends real
    tokens reading them, and the honest answer -- that the archive has no
    cement price story -- arrives looking like four weak ones. Returning three
    good rows and stopping is the better failure.

    With no terms the query was not a search, so the rows come back in the
    order the database gave them -- which every caller has already ordered by
    recency.
    """
    if not groups:
        return rows[:limit]
    scored = [(_coverage(groups, *text_of(row)), index, row) for index, row in enumerate(rows)]
    hits = [entry for entry in scored if entry[0] > 0]
    if not hits:
        return []
    best = max(entry[0] for entry in hits)
    hits = [entry for entry in hits if entry[0] >= best - 1]
    hits.sort(key=lambda entry: (-entry[0], entry[1]))
    return [row for _score, _index, row in hits[:limit]]


def _snippet(text: str | None) -> str:
    return " ".join((text or "").split())[:SNIPPET_CHARS]


def _iso(value: datetime | date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _as_date(value: datetime | date | None) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    return value


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


def _search_news(context: ToolContext, params: NewsParams) -> dict[str, Any]:
    """Stored, matched news. Reads `insights`, which is what the feed reads.

    Not `articles`: an insight has already been classified, geography-gated
    and consolidated, so searching it returns one row per event with every
    publisher attached rather than three write-ups of the same notification.
    """
    terms = params.cleaned_terms()
    query = select(Insight).where(Insight.published_at >= _since(params.days))

    if terms:
        query = query.where(or_(_any_term(Insight.title, terms), _any_term(Insight.summary, terms)))
    if params.category_keys:
        query = query.where(Insight.category_key.in_(params.category_keys[:10]))
    wanted = [value for value in params.categories if value in {c.value for c in InsightCategory}]
    if wanted:
        query = query.where(Insight.category.in_([InsightCategory(value) for value in wanted]))

    # Over-fetch, then rank. The SQL is a recall filter -- any content word of
    # any term -- so the ordering that matters is computed here.
    rows = list(
        context.session.scalars(
            query.order_by(Insight.published_at.desc().nullslast()).limit(max(params.limit * 6, 60))
        )
    )

    # Region filtering happens in Python: `region_keys` is a JSON array and
    # the containment operator differs between PostgreSQL and SQLite. The same
    # decision the opportunities endpoint already made, for the same reason.
    if params.region_keys:
        wanted_regions = set(params.region_keys)
        rows = [
            row
            for row in rows
            if not row.region_keys or wanted_regions & set(row.region_keys or ())
        ]
    rows = _rank(rows, _tokenise(terms), lambda row: (row.title, row.summary), limit=params.limit)

    results = []
    for row in rows:
        url = row.source_url or ""
        context.remember(
            RetrievedRow(
                url=url,
                title=row.title,
                source_name=row.source_name,
                published_on=_as_date(row.published_at),
                kind="insight",
                ref=str(row.id),
                tool="search_news",
            )
        )
        results.append(
            {
                "title": row.title,
                "summary": _snippet(row.summary),
                "classification": row.category.value,
                "industry_key": row.category_key,
                "regions": list(row.region_keys or []),
                "inputs": list(row.input_keys or []),
                "source_name": row.source_name,
                "source_url": url,
                "published_at": _iso(row.published_at),
                "impact_level": row.impact_level.value,
                # So the model can tell a rule-derived row from one an earlier
                # model wrote, and not treat the second as corroboration.
                "producer": row.producer,
            }
        )
    return {"count": len(results), "results": results}


def _search_commodity_prices(context: ToolContext, params: PriceParams) -> dict[str, Any]:
    """The latest observation per product, with its movement and provenance."""
    terms = params.cleaned_terms()
    query = select(MaterialProduct)
    if terms:
        query = query.where(
            or_(
                _any_term(MaterialProduct.name, terms),
                _any_term(MaterialProduct.category, terms),
                _any_term(MaterialProduct.brand, terms),
            )
        )
    if params.city:
        query = query.where(MaterialProduct.city.ilike(f"%{params.city[:64]}%"))

    products = _rank(
        list(context.session.scalars(query.limit(max(params.limit * 6, 60)))),
        _tokenise(terms),
        lambda row: (row.name, row.category, row.brand, row.specification),
        # Ranked generously, then trimmed below: a product whose only
        # observation is older than the caller wanted is dropped after the
        # price lookup, so the ranking cannot be the thing that limits it.
        limit=max(params.limit * 2, 10),
    )
    results: list[dict[str, Any]] = []

    for product in products:
        latest = context.session.scalar(
            select(MaterialPrice)
            .where(MaterialPrice.product_id == product.id)
            .order_by(MaterialPrice.collected_at.desc())
            .limit(1)
        )
        if latest is None:
            continue
        if params.changed_only and latest.movement.value in {"unchanged", "new_record"}:
            continue

        context.remember(
            RetrievedRow(
                url=latest.source_url,
                # The movement and the verification level ride in the title,
                # because this string becomes the finding's `what_happened`.
                # A stored price with its chain of custody stripped off reads
                # as a fact the publisher vouched for, which for most
                # Pakistani rate sites it is not.
                title=f"{product.name} ({product.city}): {float(latest.price):,.0f}"
                f" {latest.currency} per {product.unit}"
                f" — {latest.movement.value.replace('_', ' ')},"
                f" {latest.verification.value} source",
                source_name=latest.source_name,
                published_on=latest.published_on or _as_date(latest.collected_at),
                kind="price",
                ref=str(product.id),
                tool="search_commodity_prices",
            )
        )
        results.append(
            {
                "product_id": str(product.id),
                "name": product.name,
                "brand": product.brand,
                "specification": product.specification,
                "unit": product.unit,
                "city": product.city,
                "price": float(latest.price),
                "price_low": float(latest.price_low) if latest.price_low is not None else None,
                "price_high": float(latest.price_high) if latest.price_high is not None else None,
                "currency": latest.currency,
                "price_type": latest.price_type.value,
                # Whether the figure came from the party that set it or from a
                # site republishing someone else's number. A price with no
                # chain of custody must not be quoted as if it had one.
                "verification": latest.verification.value,
                "upstream_attribution": latest.upstream_attribution,
                "movement": latest.movement.value,
                "previous_price": (
                    float(latest.previous_price) if latest.previous_price is not None else None
                ),
                "percent_change": (
                    float(latest.percent_change) if latest.percent_change is not None else None
                ),
                "source_name": latest.source_name,
                "source_url": latest.source_url,
                "published_on": _iso(latest.published_on),
                "published_text": latest.published_text,
                "collected_at": _iso(latest.collected_at),
            }
        )
        if len(results) >= params.limit:
            break

    return {"count": len(results), "results": results}


def _search_government_notifications(
    context: ToolContext, params: NotificationParams
) -> dict[str, Any]:
    """Regulatory items and official listings.

    Two sources, because they arrive by two routes: insights the tagger
    classified as regulatory, and articles collected from listing-type
    sources -- the tickers and notice boards, which are not news feeds.
    """
    terms = params.cleaned_terms() + [
        " ".join(str(d).split()).lower()[:MAX_TERM_CHARS] for d in params.departments
    ]
    terms = [term for term in dict.fromkeys(terms) if len(term) >= 3]

    query = select(Insight).where(
        Insight.category == InsightCategory.REGULATORY_UPDATE,
        Insight.published_at >= _since(params.days),
    )
    if terms:
        query = query.where(or_(_any_term(Insight.title, terms), _any_term(Insight.summary, terms)))

    groups = _tokenise(terms)
    results: list[dict[str, Any]] = []
    insights = _rank(
        list(
            context.session.scalars(
                query.order_by(Insight.published_at.desc().nullslast()).limit(
                    max(params.limit * 6, 60)
                )
            )
        ),
        groups,
        lambda row: (row.title, row.summary),
        limit=params.limit,
    )
    for row in insights:
        context.remember(
            RetrievedRow(
                url=row.source_url or "",
                title=row.title,
                source_name=row.source_name,
                published_on=_as_date(row.published_at),
                kind="insight",
                ref=str(row.id),
                tool="search_government_notifications",
            )
        )
        results.append(
            {
                "title": row.title,
                "summary": _snippet(row.summary),
                "source_name": row.source_name,
                "source_url": row.source_url,
                "published_at": _iso(row.published_at),
                "industry_key": row.category_key,
                "origin": "classified_insight",
            }
        )

    remaining = params.limit - len(results)
    if remaining > 0:
        listing = (
            select(Article, Source)
            .join(Source, Source.id == Article.source_id)
            .where(Source.kind == "listing", Article.published_at >= _since(params.days))
        )
        if terms:
            listing = listing.where(_any_term(Article.title, terms))
        listed = _rank(
            list(
                context.session.execute(
                    listing.order_by(Article.published_at.desc().nullslast()).limit(
                        max(remaining * 6, 60)
                    )
                ).all()
            ),
            groups,
            lambda pair: (pair[0].title, pair[0].excerpt),
            limit=remaining,
        )
        for article, source in listed:
            context.remember(
                RetrievedRow(
                    url=article.canonical_url,
                    title=article.title,
                    source_name=source.name,
                    published_on=_as_date(article.published_at),
                    kind="article",
                    ref=str(article.id),
                    tool="search_government_notifications",
                )
            )
            results.append(
                {
                    "title": article.title,
                    "summary": _snippet(article.excerpt),
                    "source_name": source.name,
                    "source_url": article.canonical_url,
                    "published_at": _iso(article.published_at),
                    "industry_key": None,
                    "origin": "official_listing",
                }
            )

    return {"count": len(results), "results": results}


def _search_projects(context: ToolContext, params: ProjectParams) -> dict[str, Any]:
    terms = params.cleaned_terms()
    query = select(ProjectAnnouncement)
    if terms:
        query = query.where(
            or_(
                _any_term(ProjectAnnouncement.title, terms),
                _any_term(ProjectAnnouncement.summary, terms),
                _any_term(ProjectAnnouncement.organisation, terms),
            )
        )
    if params.city:
        query = query.where(ProjectAnnouncement.city_key == params.city[:64])
    if params.statuses:
        query = query.where(ProjectAnnouncement.status.in_(params.statuses[:8]))

    results = []
    projects = _rank(
        list(
            context.session.scalars(
                query.order_by(ProjectAnnouncement.announced_on.desc().nullslast()).limit(
                    max(params.limit * 6, 60)
                )
            )
        ),
        _tokenise(terms),
        lambda row: (row.title, row.summary, row.organisation),
        limit=params.limit,
    )
    for row in projects:
        context.remember(
            RetrievedRow(
                url=row.source_url,
                title=row.title,
                source_name=row.source_name,
                published_on=row.announced_on,
                kind="project",
                ref=str(row.id),
                tool="search_projects",
                announced_by=row.organisation,
            )
        )
        results.append(
            {
                "project_id": str(row.id),
                "title": row.title,
                "organisation": row.organisation,
                "summary": _snippet(row.summary),
                "project_category": row.project_category,
                "city_key": row.city_key,
                "regions": list(row.region_keys or []),
                "status": row.status.value,
                "announced_on": _iso(row.announced_on),
                # The phrase as published, never converted. "Rs 36 billion"
                # and "$500 million" are different claims.
                "investment_text": row.investment_text,
                "timeline_text": row.timeline_text,
                "source_name": row.source_name,
                "source_url": row.source_url,
            }
        )
    return {"count": len(results), "results": results}


def _search_competitors(context: ToolContext, params: CompetitorParams) -> dict[str, Any]:
    """This business's tracked competitors, and news mentioning them.

    Scoped to the tenant twice over: the competitor rows belong to this
    business, and the mentions are joined through them. A name supplied in
    `names` only filters that set -- it cannot reach another tenant's list.
    """
    query = select(Competitor).where(
        Competitor.business_id == context.business.id,
        Competitor.dismissed.is_(False),
    )
    names = [" ".join(str(n).split()).lower() for n in params.names if str(n).strip()]
    if names:
        query = query.where(_any_term(Competitor.name_normalized, names))

    results = []
    for competitor in context.session.scalars(query.limit(params.limit)):
        mentions = context.session.execute(
            select(CompetitorMention, Article, Source)
            .join(Article, Article.id == CompetitorMention.article_id)
            .join(Source, Source.id == Article.source_id)
            .where(
                CompetitorMention.competitor_id == competitor.id,
                CompetitorMention.created_at >= _since(params.days),
            )
            .order_by(CompetitorMention.created_at.desc())
            .limit(5)
        ).all()

        mention_rows = []
        for _mention, article, source in mentions:
            context.remember(
                RetrievedRow(
                    url=article.canonical_url,
                    title=article.title,
                    source_name=source.name,
                    published_on=_as_date(article.published_at),
                    kind="competitor_mention",
                    ref=str(competitor.id),
                    tool="search_competitors",
                )
            )
            mention_rows.append(
                {
                    "title": article.title,
                    "source_name": source.name,
                    "source_url": article.canonical_url,
                    "published_at": _iso(article.published_at),
                }
            )

        results.append(
            {
                "competitor_id": str(competitor.id),
                "name": competitor.name,
                "city_key": competitor.city_key,
                "category_key": competitor.category_key,
                "confirmed": competitor.confirmed,
                "mention_count": len(mention_rows),
                "mentions": mention_rows,
            }
        )
    return {"count": len(results), "results": results}


def _search_tenders(context: ToolContext, params: TenderParams) -> dict[str, Any]:
    terms = params.cleaned_terms()
    query = select(Insight).where(Insight.category == InsightCategory.OPPORTUNITY)
    if terms:
        query = query.where(or_(_any_term(Insight.title, terms), _any_term(Insight.summary, terms)))
    if params.open_only:
        today = datetime.now(UTC).date()
        # A null deadline is kept: the absence of a date is not evidence the
        # tender has closed.
        query = query.where(
            or_(
                Insight.opportunity_deadline.is_(None),
                Insight.opportunity_deadline >= today,
            )
        )

    rows = list(
        context.session.scalars(
            query.order_by(Insight.published_at.desc().nullslast()).limit(max(params.limit * 6, 60))
        )
    )
    if params.region_key:
        rows = [
            row
            for row in rows
            if not row.region_keys or params.region_key in (row.region_keys or [])
        ]
    rows = _rank(rows, _tokenise(terms), lambda row: (row.title, row.summary), limit=params.limit)

    results = []
    for row in rows:
        context.remember(
            RetrievedRow(
                url=row.source_url or "",
                title=row.title,
                source_name=row.source_name,
                published_on=_as_date(row.published_at),
                kind="tender",
                ref=str(row.id),
                tool="search_tenders",
            )
        )
        results.append(
            {
                "title": row.title,
                "summary": _snippet(row.summary),
                "reference": row.opportunity_reference,
                "deadline": _iso(row.opportunity_deadline),
                "regions": list(row.region_keys or []),
                "source_name": row.source_name,
                "source_url": row.source_url,
                "published_at": _iso(row.published_at),
            }
        )
    return {"count": len(results), "results": results}


def _get_historical_prices(context: ToolContext, params: HistoryParams) -> dict[str, Any]:
    """A series per matching product, oldest first, plus matching indicators.

    Both are included because "has this moved?" is answered by whichever of
    the two actually tracks the thing: a cement bag is a material product, the
    exchange rate is an indicator, and the model should not have to know which
    table a given name lives in.
    """
    terms = params.cleaned_terms()
    since = _since(params.days)

    product_query = select(MaterialProduct)
    if terms:
        product_query = product_query.where(
            or_(
                _any_term(MaterialProduct.name, terms),
                _any_term(MaterialProduct.category, terms),
            )
        )
    if params.city:
        product_query = product_query.where(MaterialProduct.city.ilike(f"%{params.city[:64]}%"))

    series: list[dict[str, Any]] = []
    products = _rank(
        list(context.session.scalars(product_query.limit(max(params.limit * 6, 60)))),
        _tokenise(terms),
        lambda row: (row.name, row.category, row.brand, row.specification),
        limit=params.limit,
    )
    for product in products:
        points = list(
            context.session.scalars(
                select(MaterialPrice)
                .where(MaterialPrice.product_id == product.id, MaterialPrice.collected_at >= since)
                .order_by(MaterialPrice.collected_at)
            )
        )
        if not points:
            continue
        series.append(
            {
                "kind": "material_price",
                "product_id": str(product.id),
                "name": f"{product.name} ({product.city})",
                "unit": product.unit,
                "points": [
                    {
                        "observed_at": _iso(point.collected_at),
                        "price": float(point.price),
                        "movement": point.movement.value,
                        "source_url": point.source_url,
                    }
                    for point in points
                ],
            }
        )

    indicator_query = select(MarketIndicator).where(MarketIndicator.is_live.is_(True))
    if terms:
        indicator_query = indicator_query.where(
            or_(_any_term(MarketIndicator.label, terms), _any_term(MarketIndicator.key, terms))
        )
    indicators = _rank(
        list(context.session.scalars(indicator_query.limit(max(params.limit * 6, 60)))),
        _tokenise(terms),
        lambda row: (row.label, row.key),
        limit=params.limit,
    )
    for indicator in indicators:
        values = list(
            context.session.scalars(
                select(IndicatorValue)
                .where(
                    IndicatorValue.indicator_id == indicator.id,
                    IndicatorValue.observed_on >= since.date(),
                )
                .order_by(IndicatorValue.observed_on)
            )
        )
        if not values:
            continue
        series.append(
            {
                "kind": "indicator",
                "key": indicator.key,
                "name": indicator.label,
                "unit": indicator.unit,
                "source_name": indicator.source_name,
                "source_url": indicator.source_url,
                "points": [
                    {"observed_on": _iso(value.observed_on), "value": float(value.value)}
                    for value in values
                ],
            }
        )

    return {"count": len(series), "series": series}


def _get_business_profile(context: ToolContext, params: ProfileParams) -> dict[str, Any]:
    """The caller's own profile and active configuration.

    Revenue is excluded. The monitoring loop does not need a turnover figure
    to decide what to read, and the fewer places it travels the better; the
    impact analyst gets it through its own prompt, which is a different call.
    """
    business = context.business
    profile = get_profile(context.session, business.id)
    payload: dict[str, Any] = {
        "name": business.name,
        "catalog_industry": business.category_key,
        "catalog_subindustry": business.subcategory_key,
        "home_city": business.city_key,
        "regions": sorted(region.region_key for region in business.regions),
        "tracked_inputs": [item.label for item in business.inputs],
        "size": business.size.value,
    }
    if profile is not None:
        payload["profile"] = profile_as_dict(profile, include_revenue=False)
        payload["profile_completeness"] = profile.completeness
        payload["unanswered"] = list(profile.skipped_fields or [])
    if context.config is not None:
        payload["monitoring_config"] = context.config.payload
    return payload


def finding_hash(url: str, title: str) -> str:
    """Identity of a finding: its source plus the headline it is about."""
    basis = f"{canonical_url(url)}|{' '.join((title or '').split()).lower()}"
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


def _save_intelligence_findings(context: ToolContext, params: SaveFindingsParams) -> dict[str, Any]:
    """Persist findings, copying every fact from the retrieval ledger.

    The model's own copy of a headline, a date or a publisher is ignored even
    when it supplied one. If the URL is not in the ledger the finding is
    refused and the reason is returned, so the model can either cite something
    it actually retrieved or drop the claim.
    """
    session = context.session
    saved: list[dict[str, Any]] = []
    refused: list[dict[str, str]] = []

    for item in params.findings:
        key = canonical_url(item.source_url)
        row = context.retrieved.get(key)
        if row is None:
            reason = (
                "source_url was not returned by any search in this run; "
                "cite a URL from a tool result or drop the finding"
            )
            refused.append({"source_url": item.source_url, "reason": reason})
            context.rejected.append(f"unverified source: {item.source_url[:120]}")
            continue

        digest = finding_hash(row.url, row.title)
        existing = session.scalar(
            select(IntelligenceFinding).where(
                IntelligenceFinding.business_id == context.business.id,
                IntelligenceFinding.dedupe_hash == digest,
            )
        )
        if existing is not None:
            refused.append({"source_url": item.source_url, "reason": "already saved previously"})
            context.duplicates += 1
            continue

        finding = IntelligenceFinding(
            business_id=context.business.id,
            run_id=context.run.id if context.run is not None else None,
            config_id=context.config.id if context.config is not None else None,
            # --- copied from the ledger ---
            what_happened=row.title,
            who_announced=row.announced_by or row.source_name,
            happened_on=row.published_on,
            source_name=row.source_name,
            source_url=row.url,
            evidence=[
                {
                    "kind": row.kind,
                    "ref": row.ref,
                    "tool": row.tool,
                    "url": row.url,
                    "title": row.title,
                    "source_name": row.source_name,
                    "published_on": _iso(row.published_on),
                }
            ],
            # --- written by the model ---
            industry=item.industry,
            affected_cities=list(item.affected_cities),
            why_it_matters=item.why_it_matters,
            positive_impact=item.positive_impact,
            negative_impact=item.negative_impact,
            recommended_action=item.recommended_action,
            assumptions=list(item.assumptions),
            stance=FindingStance(item.stance),
            impact_level=ImpactLevel(item.impact_level),
            confidence=item.confidence,
            dedupe_hash=digest,
            model=context.config.model if context.config is not None else None,
        )
        try:
            # A savepoint per finding. Losing the race on the unique
            # (business, dedupe_hash) index must discard this row only: a
            # plain rollback here would throw away the run record, the tool
            # call log and every finding already written -- and on the API
            # path, the whole request's transaction with them.
            with session.begin_nested():
                session.add(finding)
                session.flush()
        except IntegrityError:
            # A concurrent run for the same business got there first. Its copy
            # is as good as this one.
            context.duplicates += 1
            refused.append({"source_url": item.source_url, "reason": "already saved concurrently"})
            continue

        context.saved.append(finding)
        saved.append({"source_url": row.url, "what_happened": row.title})

    return {"saved": len(saved), "refused": len(refused), "details": saved + refused}


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    params: type[_Params]
    handler: Callable[[ToolContext, Any], dict[str, Any]]
    # JSON Schema advertised to the model. Hand-written rather than generated
    # from the Pydantic model for the same reason as elsewhere in this
    # codebase: generated schemas carry `$ref` and `anyOf` that endpoints
    # quietly reject, and the Pydantic model is what actually validates.
    parameters: dict[str, Any]
    writes: bool = False


def _terms_property(description: str) -> dict[str, Any]:
    return {
        "type": "array",
        "maxItems": MAX_TERMS,
        "description": description,
        "items": {"type": "string"},
    }


_LIMIT = {"type": "integer", "description": f"1-{MAX_LIMIT}. Default 10."}
_DAYS = {"type": "integer", "description": f"How far back to look, 1-{MAX_DAYS} days."}


REGISTRY: dict[str, Tool] = {
    "search_news": Tool(
        name="search_news",
        description=(
            "Search collected, classified market news. Returns stored items with their "
            "publisher, URL and date. Use the business's commodities, suppliers, "
            "customers or sector words as terms."
        ),
        params=NewsParams,
        handler=_search_news,
        parameters={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "terms": _terms_property(
                    "Words or phrases to look for in the headline or summary."
                ),
                "category_keys": {
                    "type": "array",
                    "maxItems": 10,
                    "description": "Catalog industry keys to restrict to.",
                    "items": {"type": "string"},
                },
                "region_keys": {
                    "type": "array",
                    "maxItems": 10,
                    "description": "Catalog region keys. National items are always included.",
                    "items": {"type": "string"},
                },
                "categories": {
                    "type": "array",
                    "maxItems": 8,
                    "description": (
                        "Classification filter: opportunity, risk, market_trend, "
                        "regulatory_update, competitor_update, cost_change, industry_intel."
                    ),
                    "items": {"type": "string"},
                },
                "days": _DAYS,
                "limit": _LIMIT,
            },
        },
    ),
    "search_commodity_prices": Tool(
        name="search_commodity_prices",
        description=(
            "Latest collected price per product, with its movement against the previous "
            "observation and how far the figure is from the party that set it."
        ),
        params=PriceParams,
        handler=_search_commodity_prices,
        parameters={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "terms": _terms_property("Material, brand or category names."),
                "city": {"type": "string", "description": "City to restrict to."},
                "changed_only": {
                    "type": "boolean",
                    "description": "True to return only products whose price moved.",
                },
                "limit": _LIMIT,
            },
        },
    ),
    "search_government_notifications": Tool(
        name="search_government_notifications",
        description=(
            "Regulatory items and official notice-board listings: duty changes, SROs, "
            "schedules, tender notices published by departments."
        ),
        params=NotificationParams,
        handler=_search_government_notifications,
        parameters={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "terms": _terms_property("Subject words: duty, SRO, levy, licence, standard."),
                "departments": {
                    "type": "array",
                    "maxItems": 10,
                    "description": "Department or regulator names to look for.",
                    "items": {"type": "string"},
                },
                "days": _DAYS,
                "limit": _LIMIT,
            },
        },
    ),
    "search_projects": Tool(
        name="search_projects",
        description=(
            "Publicly announced projects and investments extracted from collected news: "
            "what, who announced it, where, and how far it has got."
        ),
        params=ProjectParams,
        handler=_search_projects,
        parameters={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "terms": _terms_property("Project kinds or organisation names."),
                "city": {"type": "string", "description": "Catalog city key."},
                "statuses": {
                    "type": "array",
                    "maxItems": 8,
                    "description": (
                        "announced, proposed, approved, tendered, under_construction, "
                        "completed, unknown."
                    ),
                    "items": {"type": "string"},
                },
                "days": _DAYS,
                "limit": _LIMIT,
            },
        },
    ),
    "search_competitors": Tool(
        name="search_competitors",
        description=(
            "This business's tracked competitors and any recent news mentioning them. "
            "Returns nothing if none are tracked yet."
        ),
        params=CompetitorParams,
        handler=_search_competitors,
        parameters={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "names": _terms_property("Competitor names to filter the tracked list by."),
                "days": _DAYS,
                "limit": _LIMIT,
            },
        },
    ),
    "search_tenders": Tool(
        name="search_tenders",
        description="Public procurement opportunities with their reference and deadline.",
        params=TenderParams,
        handler=_search_tenders,
        parameters={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "terms": _terms_property("What is being procured."),
                "region_key": {"type": "string", "description": "Catalog region key."},
                "open_only": {
                    "type": "boolean",
                    "description": "True to exclude tenders whose deadline has passed.",
                },
                "days": _DAYS,
                "limit": _LIMIT,
            },
        },
    ),
    "get_historical_prices": Tool(
        name="get_historical_prices",
        description=(
            "Price or indicator history, oldest first. Use this before calling a change "
            "significant: one observation is not a trend."
        ),
        params=HistoryParams,
        handler=_get_historical_prices,
        parameters={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "terms": _terms_property("Material, product or indicator names."),
                "city": {"type": "string", "description": "City to restrict products to."},
                "days": _DAYS,
                "limit": {"type": "integer", "description": "How many series. 1-25."},
            },
        },
    ),
    "get_business_profile": Tool(
        name="get_business_profile",
        description=(
            "The profile and monitoring configuration of the business this run is for. "
            "Takes no arguments: the business is fixed by the backend."
        ),
        params=ProfileParams,
        handler=_get_business_profile,
        parameters={"type": "object", "additionalProperties": False, "properties": {}},
    ),
    "save_intelligence_findings": Tool(
        name="save_intelligence_findings",
        description=(
            "Save findings for this business. Give the interpretation only: the headline, "
            "publisher and date are copied from the search result whose source_url you "
            "cite. A URL not returned by a search in this run is refused."
        ),
        params=SaveFindingsParams,
        handler=_save_intelligence_findings,
        writes=True,
        parameters={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "findings": {
                    "type": "array",
                    "maxItems": 10,
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["source_url", "why_it_matters"],
                        "properties": {
                            "source_url": {
                                "type": "string",
                                "description": "Exactly as returned by a search in this run.",
                            },
                            "why_it_matters": {
                                "type": "string",
                                "description": (
                                    "Why this matters to THIS business, naming something "
                                    "from its profile."
                                ),
                            },
                            "industry": {"type": "string"},
                            "affected_cities": {"type": "array", "items": {"type": "string"}},
                            "positive_impact": {"type": "string"},
                            "negative_impact": {"type": "string"},
                            "recommended_action": {"type": "string"},
                            "assumptions": {"type": "array", "items": {"type": "string"}},
                            "stance": {
                                "type": "string",
                                "enum": ["opportunity", "threat", "mixed", "neutral"],
                            },
                            "impact_level": {
                                "type": "string",
                                "enum": ["low", "medium", "high", "critical"],
                            },
                            "confidence": {"type": "number", "description": "0..1."},
                        },
                    },
                }
            },
        },
    ),
}


def tool_specs(*, include_writes: bool = True) -> list[ToolSpec]:
    """What to advertise to the model this turn."""
    return [
        ToolSpec(name=tool.name, description=tool.description, parameters=tool.parameters)
        for tool in REGISTRY.values()
        if include_writes or not tool.writes
    ]


@dataclass(frozen=True, slots=True)
class ToolOutcome:
    ok: bool
    payload: dict[str, Any]
    count: int = 0
    error: str | None = None

    def as_json(self) -> str:
        return json.dumps(self.payload, ensure_ascii=False, default=str)


def execute(context: ToolContext, name: str, raw_arguments: str) -> ToolOutcome:
    """Validate and run one requested call.

    Every outcome, including a refusal, is written to `ai_tool_calls`: an AI
    conclusion whose retrieval history is not recorded cannot be audited, and
    a tool the model kept calling wrongly is worth seeing in a query rather
    than in a log file someone has to still have.
    """
    started = time.perf_counter()
    tool = REGISTRY.get(name)

    if tool is None:
        outcome = ToolOutcome(
            ok=False,
            payload={
                "error": f"unknown function {name!r}",
                "available": sorted(REGISTRY),
            },
            error=f"unknown function {name!r}",
        )
        _record(context, name, {}, outcome, started)
        return outcome

    try:
        parsed = json.loads(raw_arguments or "{}")
        if not isinstance(parsed, dict):
            raise ValueError("arguments must be a JSON object")
        params = tool.params.model_validate(parsed)
    except (json.JSONDecodeError, ValueError, ValidationError) as exc:
        detail = exc.errors(include_url=False)[:3] if isinstance(exc, ValidationError) else str(exc)
        outcome = ToolOutcome(
            ok=False,
            payload={"error": "invalid arguments", "detail": detail},
            error=f"invalid arguments: {str(detail)[:200]}",
        )
        _record(context, name, {}, outcome, started)
        return outcome

    try:
        payload = tool.handler(context, params)
    except Exception as exc:
        logger.exception("tool %s failed for business %s", name, context.business.id)
        outcome = ToolOutcome(
            ok=False,
            payload={"error": f"{name} failed: {type(exc).__name__}"},
            error=f"{type(exc).__name__}",
        )
        _record(context, name, params.model_dump(), outcome, started)
        return outcome

    count = int(payload.get("count") or payload.get("saved") or 0)
    context.rows_returned += count
    outcome = ToolOutcome(ok=True, payload=payload, count=count)
    _record(context, name, params.model_dump(), outcome, started)
    return outcome


def _record(
    context: ToolContext,
    name: str,
    arguments: dict[str, Any],
    outcome: ToolOutcome,
    started: float,
) -> None:
    context.session.add(
        AIToolCall(
            run_id=context.run.id if context.run is not None else None,
            business_id=context.business.id,
            name=name[:64],
            arguments=arguments,
            ok=outcome.ok,
            result_count=outcome.count,
            duration_ms=int((time.perf_counter() - started) * 1000),
            error=outcome.error[:300] if outcome.error else None,
        )
    )
    context.session.flush()


def tool_call_history(
    session: Session, business_id: uuid.UUID, *, limit: int = 50
) -> list[AIToolCall]:
    return list(
        session.scalars(
            select(AIToolCall)
            .where(AIToolCall.business_id == business_id)
            .order_by(AIToolCall.created_at.desc())
            .limit(limit)
        )
    )


__all__ = [
    "MAX_DAYS",
    "MAX_LIMIT",
    "REGISTRY",
    "FindingIn",
    "RetrievedRow",
    "Tool",
    "ToolContext",
    "ToolOutcome",
    "execute",
    "finding_hash",
    "tool_call_history",
    "tool_specs",
]
