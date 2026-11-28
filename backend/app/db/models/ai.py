"""Groq-driven intelligence: profile, onboarding, config, findings, audit.

Six tables, and the split between them is the product's honesty rule in
physical form.

`BusinessProfile` is **what the owner said**. Every field is their own answer,
or absent. Nothing here is inferred except `category_key`, which maps their
free-text industry onto the YAML catalog so the existing matcher can run, and
which stores its own confidence and rationale beside it.

`OnboardingSession` is the transcript of how that profile was collected. It is
kept so a profile can be audited back to the question that produced it, and so
an interrupted conversation can resume.

`IntelligenceConfig` is **what the model decided to watch** for that business:
commodities, competitors, departments, indicators, regions. Versioned rather
than updated in place, because a later config change must not silently rewrite
the basis of findings already produced.

`IntelligenceFinding` is one piece of analysed intelligence for one business.
Facts and interpretation are separate columns, not separate sentences in one
paragraph: the collected half holds only values copied from stored rows
(headline, publisher, URL, date) and the interpretation half holds everything
the model wrote. `source_url` is required and is checked against the URLs the
run actually retrieved, so a finding cannot cite a source the backend never
fetched.

`IntelligenceRun` is one monitoring pass: what triggered it, what it cost, what
it produced, and the watermarks it advanced -- which is what stops the next
pass re-analysing the same rows.

`AIToolCall` is every function the model asked the backend to run, with the
arguments it asked for and what came back. Without this an AI conclusion is
unauditable, which is the thing this product promises not to ship.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONBType, TimestampMixin, UUIDPrimaryKeyMixin, UUIDType, str_enum
from app.db.models.enums import (
    FindingStance,
    ImpactLevel,
    IntelligenceRunStatus,
    OnboardingStatus,
)


class BusinessProfile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """The conversational profile. One row per business.

    Separate from `businesses` rather than more columns on it: that table is
    the tenant root the whole schema hangs off, and it holds the handful of
    catalog keys the matcher needs. This holds what the owner told the
    assistant, which is free text, optional everywhere, and revised often.
    """

    __tablename__ = "business_profiles"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), unique=True, nullable=False
    )

    # --- What the owner said, in their own words ---------------------------
    industry: Mapped[str | None] = mapped_column(String(200))
    sub_industry: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)

    # Free-text place names as given. The catalog keys they were resolved to
    # live on `businesses` / `business_regions`, which is what matching reads.
    operating_cities: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    operating_regions: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    products_services: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    suppliers: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    competitors: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    major_expenses: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    risks: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    goals: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    market_dependencies: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    # --- Revenue: encrypted at rest ----------------------------------------
    # A turnover figure is the most sensitive thing a small business will tell
    # this product, and it is not needed in any query predicate -- only read
    # back whole, to size an impact estimate. So it is sealed with the same
    # envelope cipher as uploaded financials, bound by AAD to this business.
    revenue_sealed: Mapped[bytes | None] = mapped_column(LargeBinary)
    revenue_key_version: Mapped[str | None] = mapped_column(String(16))
    revenue_wrapped_dek: Mapped[bytes | None] = mapped_column(LargeBinary)
    revenue_nonce: Mapped[bytes | None] = mapped_column(LargeBinary)

    # --- How the free text was mapped onto the catalog ---------------------
    # Null when no catalog industry fit. The business still works: onboarding
    # records what it is, and the gap is visible rather than forced into the
    # nearest file.
    category_key: Mapped[str | None] = mapped_column(String(64))
    category_confidence: Mapped[float | None] = mapped_column(Float)
    category_rationale: Mapped[str | None] = mapped_column(Text)

    # Fields the owner chose to skip. Kept so the assistant does not ask again
    # and the UI can offer them later without pretending they were answered.
    skipped_fields: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    completeness: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    producer: Mapped[str] = mapped_column(String(64), nullable=False, default="groq-onboarding-1")
    model: Mapped[str | None] = mapped_column(String(64))

    configs: Mapped[list[IntelligenceConfig]] = relationship(
        back_populates="profile", cascade="all, delete-orphan"
    )

    __table_args__ = (Index("ix_business_profiles_business", "business_id"),)

    def __repr__(self) -> str:
        return f"BusinessProfile(business_id={self.business_id}, industry={self.industry!r})"


class OnboardingSession(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One conversational onboarding thread.

    Owned by the user rather than the business, because it runs *before* a
    business exists: the assistant's job is to collect enough to create one.
    """

    __tablename__ = "onboarding_sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    business_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="SET NULL")
    )

    status: Mapped[OnboardingStatus] = mapped_column(
        str_enum(OnboardingStatus, 16), nullable=False, default=OnboardingStatus.ACTIVE
    )

    # [{role, content, at}]. The assistant's side is model output and the
    # user's side is untrusted input; both are replayed as data, never as
    # instructions -- see app/intelligence/onboarding.py.
    messages: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    # The partial profile built so far, keyed by profile field name.
    collected: Mapped[dict[str, Any]] = mapped_column(JSONBType, nullable=False, default=dict)
    skipped_fields: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    turns: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    model: Mapped[str | None] = mapped_column(String(64))

    __table_args__ = (Index("ix_onboarding_sessions_user", "user_id", "status"),)

    def __repr__(self) -> str:
        return f"OnboardingSession(user_id={self.user_id}, status={self.status.value})"


class IntelligenceConfig(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """What to monitor for one business. Versioned, never edited in place."""

    __tablename__ = "intelligence_configs"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    profile_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("business_profiles.id", ondelete="SET NULL")
    )

    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Exactly one active config per business; superseding one deactivates it
    # in the same transaction that writes its replacement.
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # The validated document: industries, commodities, competitors,
    # departments, sources, indicators, regulations, project categories,
    # tenders, threats, opportunities, frequency, regions. Stored whole so a
    # finding can be read against the config that was live when it was made.
    payload: Mapped[dict[str, Any]] = mapped_column(JSONBType, nullable=False, default=dict)

    # Catalog keys the free-text config resolved to, so the backend can hand
    # the tool layer something it can actually query.
    category_keys: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    region_keys: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    monitoring_frequency_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=12)

    producer: Mapped[str] = mapped_column(String(64), nullable=False, default="groq-config-1")
    model: Mapped[str | None] = mapped_column(String(64))

    profile: Mapped[BusinessProfile | None] = relationship(back_populates="configs")

    __table_args__ = (
        UniqueConstraint("business_id", "version", name="uq_intelligence_configs_version"),
        Index("ix_intelligence_configs_active", "business_id", "is_active"),
    )

    def __repr__(self) -> str:
        return f"IntelligenceConfig(business_id={self.business_id}, v{self.version})"


class IntelligenceRun(UUIDPrimaryKeyMixin, Base):
    """One monitoring pass for one business."""

    __tablename__ = "intelligence_runs"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    config_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("intelligence_configs.id", ondelete="SET NULL")
    )

    status: Mapped[IntelligenceRunStatus] = mapped_column(
        str_enum(IntelligenceRunStatus, 16), nullable=False, default=IntelligenceRunStatus.RUNNING
    )
    # "scheduled", "manual", "onboarding". Plain text: the set grows and a
    # CHECK constraint on it would be a migration per trigger.
    trigger: Mapped[str] = mapped_column(String(32), nullable=False, default="scheduled")

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    tool_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_returned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    findings_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    findings_rejected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicates_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # What this run had already seen, so the next one can ask "anything newer?"
    # rather than re-reading the archive and re-paying for the same analysis.
    watermarks: Mapped[dict[str, Any]] = mapped_column(JSONBType, nullable=False, default=dict)
    # Why a run produced nothing: "no new data", "llm unavailable", a 429.
    # Never a stack trace and never the article text.
    note: Mapped[str | None] = mapped_column(String(400))

    __table_args__ = (
        Index("ix_intelligence_runs_business_started", "business_id", "started_at"),
        Index("ix_intelligence_runs_status", "status"),
    )

    def __repr__(self) -> str:
        return f"IntelligenceRun(business_id={self.business_id}, status={self.status.value})"


class IntelligenceFinding(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One personalised finding. Facts and interpretation stay separate."""

    __tablename__ = "intelligence_findings"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("intelligence_runs.id", ondelete="SET NULL")
    )
    config_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("intelligence_configs.id", ondelete="SET NULL")
    )

    # --- Collected: copied from a stored row, never written by the model ---
    what_happened: Mapped[str] = mapped_column(Text, nullable=False)
    who_announced: Mapped[str | None] = mapped_column(String(300))
    happened_on: Mapped[date | None] = mapped_column(Date)
    source_name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    # Where in the database the facts came from: insight ids, price rows,
    # project ids, each with the tool call that returned them.
    evidence: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    # --- Interpretation: everything the model concluded -------------------
    industry: Mapped[str | None] = mapped_column(String(120))
    affected_cities: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    why_it_matters: Mapped[str] = mapped_column(Text, nullable=False)
    positive_impact: Mapped[str | None] = mapped_column(Text)
    negative_impact: Mapped[str | None] = mapped_column(Text)
    recommended_action: Mapped[str | None] = mapped_column(Text)
    assumptions: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    stance: Mapped[FindingStance] = mapped_column(
        str_enum(FindingStance, 16), nullable=False, default=FindingStance.NEUTRAL
    )
    impact_level: Mapped[ImpactLevel] = mapped_column(
        str_enum(ImpactLevel, 16), nullable=False, default=ImpactLevel.MEDIUM
    )
    confidence: Mapped[float | None] = mapped_column(Float)

    # Normalised digest of the source URL plus the headline, scoped to the
    # business. A second monitoring pass that retrieves the same article does
    # not produce a second finding, and does not pay for the analysis again.
    dedupe_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    producer: Mapped[str] = mapped_column(String(64), nullable=False, default="groq-analyst-1")
    model: Mapped[str | None] = mapped_column(String(64))

    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("business_id", "dedupe_hash", name="uq_intelligence_findings_dedupe"),
        Index("ix_intelligence_findings_business_created", "business_id", "created_at"),
        Index("ix_intelligence_findings_impact", "business_id", "impact_level"),
    )

    def __repr__(self) -> str:
        return f"IntelligenceFinding(business_id={self.business_id}, url={self.source_url[:40]!r})"


class AIToolCall(UUIDPrimaryKeyMixin, Base):
    """One backend function the model asked for, and what it got.

    The arguments are stored as the validated form, not the raw string the
    model emitted: what matters for an audit is the query the backend
    actually ran.
    """

    __tablename__ = "ai_tool_calls"

    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("intelligence_runs.id", ondelete="CASCADE")
    )
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )

    name: Mapped[str] = mapped_column(String(64), nullable=False)
    arguments: Mapped[dict[str, Any]] = mapped_column(JSONBType, nullable=False, default=dict)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    result_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Why it was refused or failed: an unknown tool, invalid parameters, a
    # limit breach. Short, and never the row data.
    error: Mapped[str | None] = mapped_column(String(300))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_ai_tool_calls_run", "run_id"),
        Index("ix_ai_tool_calls_business", "business_id", "created_at"),
    )

    def __repr__(self) -> str:
        return f"AIToolCall(name={self.name!r}, ok={self.ok})"
