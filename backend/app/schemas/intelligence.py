"""Response models for the intelligence endpoints.

Three fields appear on every item and are not optional extras:

`origin`     — whether the row came from a real collection run or is sample
               data. The UI badges anything that is not `live`.
`producer`   — which analyser wrote it (`rules-1`, `ppra-1`, later an LLM
               version), so output can be regenerated or distrusted wholesale
               after a change.
`evidence`   — the sources behind the item. An insight with no evidence is a
               claim with no provenance, and the UI has nothing to link to.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.catalog.events import event_type_label
from app.db.models.enums import DataOrigin, ImpactLevel, IndicatorKind, InsightCategory


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class EvidenceOut(ApiModel):
    source_name: str
    source_domain: str | None = None
    url: str | None = None
    title: str | None = None
    published_at: str | None = None
    reference: str | None = None


class MatchReasonOut(ApiModel):
    kind: str
    detail: str


class RecommendedActionOut(ApiModel):
    """One suggested action.

    Sample rows and the early rules output stored these as plain strings;
    the analyst stores `{action, rationale, urgency}`. Both are normalised
    to this shape here so the UI never has to branch on which producer
    wrote the row.
    """

    action: str
    rationale: str | None = None
    urgency: str | None = None


class FinancialImpactOut(ApiModel):
    """A model-produced estimate, never a collected figure.

    Carried as its own object, separate from `evidence`, so the UI cannot
    render an inference in the same place it renders a source. The
    assumptions travel with the number and are not optional.
    """

    direction: str
    magnitude_band: str
    revenue_change_pct_low: float | None = None
    revenue_change_pct_high: float | None = None
    basis: str
    assumptions: list[str] = Field(default_factory=list)


class InsightOut(ApiModel):
    id: uuid.UUID
    category: InsightCategory
    title: str
    summary: str
    why_it_matters: str | None = None

    impact_level: ImpactLevel
    # A rule-match strength in 0..1, not a probability that anything happens.
    confidence: float | None = None

    source_name: str
    source_url: str | None = None
    published_at: datetime | None = None

    category_key: str | None = None
    # The cross-industry business event. Null when the classifier could not
    # place the story, which is an honest outcome for a background piece and
    # is rendered as no badge rather than as "other".
    event_taxonomy_key: str | None = None
    event_taxonomy_label: str | None = None
    region_keys: list[str] = Field(default_factory=list)
    input_keys: list[str] = Field(default_factory=list)

    opportunity_deadline: date | None = None
    opportunity_reference: str | None = None
    # Null unless the source itself published a figure. Never estimated here.
    estimated_value_pkr: float | None = None
    financial_impact_note: str | None = None
    # Null on every rules-produced row. Present only when the LLM analyst has
    # looked at the item, which `producer` also tells you.
    financial_impact: FinancialImpactOut | None = None

    recommended_actions: list[RecommendedActionOut] = Field(default_factory=list)
    evidence: list[EvidenceOut] = Field(default_factory=list)

    @field_validator("recommended_actions", mode="before")
    @classmethod
    def _normalise_actions(cls, value: object) -> object:
        """Accept the legacy `list[str]` form alongside the structured one."""
        if not isinstance(value, list):
            return value
        return [{"action": item} if isinstance(item, str) else item for item in value]

    origin: DataOrigin
    producer: str
    created_at: datetime

    @model_validator(mode="after")
    def _label_the_event(self) -> InsightOut:
        """Resolve the taxonomy label here rather than at every call site.

        `event_type_label` never raises on an unknown key -- a stored row may
        carry one from a taxonomy version since edited -- so this cannot turn
        a config change into a 500 on the feed.
        """
        if self.event_taxonomy_key and not self.event_taxonomy_label:
            object.__setattr__(
                self, "event_taxonomy_label", event_type_label(self.event_taxonomy_key)
            )
        return self


class FeedItemOut(ApiModel):
    """An insight plus why it reached this business."""

    insight: InsightOut
    relevance: float
    reasons: list[MatchReasonOut] = Field(default_factory=list)
    read_at: datetime | None = None
    dismissed_at: datetime | None = None


class FeedPageOut(ApiModel):
    items: list[FeedItemOut]
    total: int
    limit: int
    offset: int


class FacetValueOut(ApiModel):
    key: str
    label: str
    count: int


class SearchHitOut(ApiModel):
    """One result, with who published it and how far that goes.

    `relevance` and `reasons` are present only in `mine` scope, because only
    there is there a match row to read them from. A market-scope result has
    not been matched to anybody and does not pretend otherwise.
    """

    insight: InsightOut
    relevance: float | None = None
    reasons: list[MatchReasonOut] = Field(default_factory=list)
    read_at: datetime | None = None
    dismissed_at: datetime | None = None

    source_tier: str | None = None
    source_credibility: float
    source_credibility_reason: str


class SearchPageOut(ApiModel):
    items: list[SearchHitOut]
    total: int
    limit: int
    offset: int
    scope: str
    facets: dict[str, list[FacetValueOut]] = Field(default_factory=dict)

    # True when the relevance cliff cut the answer below what matched the
    # words. A short page is then a fact about the archive, not a bug.
    truncated_by_relevance: bool = False
    # True when more rows matched than one search reads. The answer is drawn
    # from the most recent of them, and the UI says to narrow the query.
    pool_exhausted: bool = False
    # Set only when a personalised search found nothing: how many rows the
    # market-wide archive holds for the same query. "Nothing happened" and
    # "nothing reached you" are different facts that look identical.
    market_total: int | None = None


class IndicatorPointOut(ApiModel):
    observed_on: date
    value: float
    origin: DataOrigin


class IndicatorOut(ApiModel):
    key: str
    label: str
    label_ur: str | None = None
    kind: IndicatorKind
    unit: str
    source_name: str
    source_url: str | None = None

    # False when no collector can currently reach the source. The UI says
    # "integration pending" rather than drawing an empty chart.
    is_live: bool
    latest: IndicatorPointOut | None = None
    previous: IndicatorPointOut | None = None
    change_absolute: float | None = None
    change_percent: float | None = None
    # Oldest first, ready to plot. Empty when nothing has been collected.
    series: list[IndicatorPointOut] = Field(default_factory=list)
    last_updated: date | None = None


class SourceStatusOut(ApiModel):
    key: str
    name: str
    domain: str
    enabled: bool
    last_fetched_at: datetime | None = None
    last_status: int | None = None
    consecutive_failures: int
    article_count: int

    # Standing, as two numbers rather than one. `authority` is the declared
    # tier and never moves; `reliability` is whether the feed is currently
    # delivering. Reported separately because an authoritative source that
    # is down is a different thing from a working source nobody should
    # quote, and a single average hides exactly that difference.
    tier: str
    authority: float
    reliability: float
    credibility: float
    credibility_reason: str


class CategoryCountOut(ApiModel):
    category: InsightCategory
    count: int


class DashboardOut(ApiModel):
    """Everything the landing page needs in one round trip."""

    business_name: str
    category_key: str
    city_key: str

    unread_count: int
    counts_by_category: list[CategoryCountOut] = Field(default_factory=list)
    top_items: list[FeedItemOut] = Field(default_factory=list)
    indicators: list[IndicatorOut] = Field(default_factory=list)

    # Honest reporting of how much the product actually knows right now.
    articles_collected: int
    insights_available: int
    last_collection_at: datetime | None = None
    live_indicator_count: int
    pending_indicator_count: int
