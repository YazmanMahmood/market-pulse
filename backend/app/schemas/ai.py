"""Request and response shapes for the AI layer.

Two things these models are responsible for beyond serialisation.

**Separating what was collected from what was concluded.** `FindingOut` has a
`facts` block and an `interpretation` block, and the UI renders them
differently. Putting them in one flat object would let a reader take the
model's reading for the publisher's report, which is the specific confusion
this product exists not to cause.

**Keeping revenue behind an explicit request.** `ProfileOut.revenue` is filled
only for the owner reading their own profile. Nothing else serialises it.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import Field

from app.db.models.enums import (
    FindingStance,
    ImpactLevel,
    IntelligenceRunStatus,
    MessageRole,
)
from app.schemas.common import ApiModel

MAX_MESSAGE_CHARS = 2000


# ---------------------------------------------------------------------------
# Onboarding
# ---------------------------------------------------------------------------


class OnboardingMessageIn(ApiModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


class OnboardingTurnOut(ApiModel):
    """One exchange, plus everything the UI needs to render progress."""

    session_id: uuid.UUID
    reply: str
    suggestions: list[str] = Field(default_factory=list)
    collected: dict[str, Any] = Field(default_factory=dict)
    skipped: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    completeness: float
    ready: bool
    can_complete: bool
    turns: int


class OnboardingStateOut(ApiModel):
    session_id: uuid.UUID
    status: str
    messages: list[dict[str, Any]] = Field(default_factory=list)
    collected: dict[str, Any] = Field(default_factory=dict)
    skipped: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    completeness: float
    can_complete: bool
    turns: int


class OnboardingCompleteOut(ApiModel):
    business_id: uuid.UUID
    name: str
    category_key: str
    city_key: str
    # False when the industry or city the owner described matched nothing in
    # the catalog. The UI says so and offers the form, rather than letting a
    # business sit with a feed that can never match.
    catalog_mapped: bool
    # The configuration is generated in the same request when it can be. When
    # Groq is rate-limited it is not, and this says so instead of pretending.
    config_version: int | None = None
    config_generated: bool = False
    note: str | None = None


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------


class ProfileUpdateIn(ApiModel):
    """Partial edit. Only the fields present are changed."""

    industry: str | None = Field(default=None, max_length=200)
    sub_industry: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    operating_cities: list[str] | None = Field(default=None, max_length=25)
    operating_regions: list[str] | None = Field(default=None, max_length=25)
    products_services: list[str] | None = Field(default=None, max_length=25)
    suppliers: list[str] | None = Field(default=None, max_length=25)
    competitors: list[str] | None = Field(default=None, max_length=25)
    major_expenses: list[str] | None = Field(default=None, max_length=25)
    risks: list[str] | None = Field(default=None, max_length=25)
    goals: list[str] | None = Field(default=None, max_length=25)
    market_dependencies: list[str] | None = Field(default=None, max_length=25)
    revenue_range: str | None = Field(default=None, max_length=200)
    historical_revenue: list[str] | None = Field(default=None, max_length=25)


class ProfileOut(ApiModel):
    business_id: uuid.UUID
    industry: str | None = None
    sub_industry: str | None = None
    description: str | None = None
    operating_cities: list[str] = Field(default_factory=list)
    operating_regions: list[str] = Field(default_factory=list)
    products_services: list[str] = Field(default_factory=list)
    suppliers: list[str] = Field(default_factory=list)
    competitors: list[str] = Field(default_factory=list)
    major_expenses: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    goals: list[str] = Field(default_factory=list)
    market_dependencies: list[str] = Field(default_factory=list)
    # Owner-only, and only on their own profile.
    revenue_range: str | None = None
    historical_revenue: list[str] = Field(default_factory=list)

    category_key: str | None = None
    category_confidence: float | None = None
    category_rationale: str | None = None
    skipped_fields: list[str] = Field(default_factory=list)
    completeness: float = 0.0
    producer: str
    model: str | None = None
    updated_at: datetime | None = None


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


class ConfigOut(ApiModel):
    id: uuid.UUID
    version: int
    is_active: bool
    payload: dict[str, Any]
    category_keys: list[str] = Field(default_factory=list)
    region_keys: list[str] = Field(default_factory=list)
    monitoring_frequency_hours: int
    producer: str
    model: str | None = None
    created_at: datetime


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------


class FindingFactsOut(ApiModel):
    """Copied from a stored row. Nothing here was written by a model."""

    what_happened: str
    who_announced: str | None = None
    happened_on: date | None = None
    source_name: str
    source_url: str
    evidence: list[dict[str, Any]] = Field(default_factory=list)


class FindingInterpretationOut(ApiModel):
    """Written by the model, from the facts above and the business profile."""

    industry: str | None = None
    affected_cities: list[str] = Field(default_factory=list)
    why_it_matters: str
    positive_impact: str | None = None
    negative_impact: str | None = None
    recommended_action: str | None = None
    assumptions: list[str] = Field(default_factory=list)
    stance: FindingStance
    impact_level: ImpactLevel
    confidence: float | None = None
    producer: str
    model: str | None = None


class FindingOut(ApiModel):
    id: uuid.UUID
    facts: FindingFactsOut
    interpretation: FindingInterpretationOut
    created_at: datetime
    read_at: datetime | None = None
    dismissed_at: datetime | None = None


class FindingPageOut(ApiModel):
    items: list[FindingOut]
    total: int
    limit: int
    offset: int


# ---------------------------------------------------------------------------
# Runs and tool calls
# ---------------------------------------------------------------------------


class RunOut(ApiModel):
    id: uuid.UUID
    status: IntelligenceRunStatus
    trigger: str
    started_at: datetime
    finished_at: datetime | None = None
    tool_calls: int
    rows_returned: int
    findings_created: int
    findings_rejected: int
    duplicates_skipped: int
    prompt_tokens: int
    completion_tokens: int
    note: str | None = None


class ToolCallOut(ApiModel):
    id: uuid.UUID
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    ok: bool
    result_count: int
    duration_ms: int
    error: str | None = None
    created_at: datetime


class AIStatusOut(ApiModel):
    """Whether the AI layer can do anything, and what it has done.

    Exposed so the UI never offers a conversational flow that cannot run, and
    so "the assistant is unavailable" is a stated condition rather than a spinner.
    """

    llm_enabled: bool
    has_profile: bool
    has_config: bool
    config_version: int | None = None
    monitoring_frequency_hours: int | None = None
    findings_total: int = 0
    unread_findings: int = 0
    last_run_at: datetime | None = None
    last_run_status: IntelligenceRunStatus | None = None
    last_run_note: str | None = None


# ---------------------------------------------------------------------------
# The analyst's question answering
# ---------------------------------------------------------------------------


class AskIn(ApiModel):
    question: str = Field(min_length=3, max_length=500)
    #: Continue an existing thread. Omitted starts a new one, named after
    #: the question.
    conversation_id: uuid.UUID | None = None


class CitedFactOut(ApiModel):
    """Something a retrieved item says. Never an inference.

    `source_url` has been checked against this run's retrieval ledger before
    it reaches here: a citation the backend did not fetch is dropped rather
    than rendered as a link that goes somewhere unverified.
    """

    statement: str
    source_url: str


class EstimateOut(ApiModel):
    """Something the analyst worked out. Never presented as established."""

    statement: str
    reasoning: str
    assumptions: list[str] = Field(default_factory=list)


class CitationOut(ApiModel):
    url: str
    title: str
    source_name: str
    published_on: str | None = None
    kind: str


class AnswerOut(ApiModel):
    """One answer, with facts and estimates kept apart.

    The split is the contract: `facts` are attributed to a retrieved row and
    `estimates` are the model's own reasoning with its assumptions attached.
    A client that renders them identically has removed the only thing that
    lets a reader judge either, which is why they are two fields rather than
    one block of prose.
    """

    conversation_id: uuid.UUID
    message_id: uuid.UUID
    question: str
    answer: str
    facts: list[CitedFactOut] = Field(default_factory=list)
    estimates: list[EstimateOut] = Field(default_factory=list)
    citations: list[CitationOut] = Field(default_factory=list)

    # True when the archive did not hold enough to answer. A first-class
    # outcome, not an error: a question the data cannot answer should cost
    # one honest sentence rather than a confident paragraph.
    insufficient_evidence: bool = False
    follow_up: str | None = None

    # How the answer was produced, so a thin one can be told from a cheap
    # one. `rejected_citations` is how many claims were dropped for citing
    # something the run never retrieved.
    rows_retrieved: int = 0
    tool_calls: int = 0
    rejected_citations: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    retrieval_note: str = ""


class ConversationTurnOut(ApiModel):
    id: uuid.UUID
    role: MessageRole
    content: str
    citations: list[CitationOut] = Field(default_factory=list)
    insufficient_evidence: bool = False
    created_at: datetime


class ConversationOut(ApiModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class ConversationDetailOut(ConversationOut):
    messages: list[ConversationTurnOut] = Field(default_factory=list)
