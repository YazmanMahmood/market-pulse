"""What a detected event is estimated to do to one business's numbers.

One row per (business, finding). `IntelligenceFinding` already says *what
happened* and *why it matters*; this says *how much*, and it is kept in its
own table because the two have different truth values and must not be read as
one paragraph.

The separation this schema exists to enforce
--------------------------------------------

**Collected facts** live on the finding and on the rows it cites: a headline,
a publisher, a URL, a date, a price observation. They were fetched and stored
and can be checked.

**Estimates** live here. Every number in this table is a projection, and the
columns are named and typed so that nothing downstream can forget it:

* The percentages are what the model concluded, bounded and validated.
* The **PKR figures are computed by the backend**, never written by the
  model: a percentage multiplied by the turnover the owner actually gave us.
  `estimate_basis` records which input produced them, and when there is no
  turnover on file the money columns are NULL and the UI is required to say
  "Insufficient data" rather than show a figure nobody can support.
* `confidence`, together with the best/worst band, is the uncertainty, stored
  rather than implied.
* `reasoning` and `assumptions` are why, so an owner can disagree with the
  working rather than only with the conclusion.
* `evidence` and the finding's `source_url` are the citations, and
  `analysed_at` is the timestamp of the estimate itself -- which is not the
  same moment as the event, and is shown separately.

`SupplyLink` is the supply-chain half, one row per affected supplier, route,
or material, because a single event commonly touches several and flattening
them into prose loses the one the reader needed.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONBType, TimestampMixin, UUIDPrimaryKeyMixin, UUIDType, str_enum
from app.db.models.enums import (
    EstimateBasis,
    EventDirection,
    ForecastCheckStatus,
    ImpactHorizon,
    ImpactLevel,
    SupplyChainStatus,
)

if TYPE_CHECKING:
    from app.db.models.ai import IntelligenceFinding


class EventImpact(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One event's estimated effect on one business."""

    __tablename__ = "event_impacts"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    # The finding is the event. Cascade rather than SET NULL: an impact
    # estimate with no event behind it is uncitable, and an uncitable
    # estimate is exactly what this product refuses to display.
    finding_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("intelligence_findings.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("intelligence_runs.id", ondelete="SET NULL")
    )

    # --- Direction and size -------------------------------------------------
    direction: Mapped[EventDirection] = mapped_column(
        str_enum(EventDirection, 16), nullable=False, default=EventDirection.NEUTRAL
    )
    severity: Mapped[ImpactLevel] = mapped_column(
        str_enum(ImpactLevel, 16), nullable=False, default=ImpactLevel.MEDIUM
    )
    horizon: Mapped[ImpactHorizon] = mapped_column(
        str_enum(ImpactHorizon, 16), nullable=False, default=ImpactHorizon.SHORT_TERM
    )
    # Free text for the duration, so "until the subsidy is reviewed in March"
    # survives instead of being rounded into a band.
    duration_note: Mapped[str | None] = mapped_column(String(300))

    # --- Percentage estimates (the model's, validated and bounded) ---------
    # Signed: negative is a decrease. Stored as percent, not a fraction.
    revenue_pct: Mapped[float | None] = mapped_column(Float)
    revenue_pct_low: Mapped[float | None] = mapped_column(Float)
    revenue_pct_high: Mapped[float | None] = mapped_column(Float)
    profit_pct: Mapped[float | None] = mapped_column(Float)
    operating_cost_pct: Mapped[float | None] = mapped_column(Float)
    supply_chain_pct: Mapped[float | None] = mapped_column(Float)

    # --- Money (computed here, from the owner's own turnover) ---------------
    # Numeric, not Float: these are currency amounts that get summed across
    # events for the dashboard, and binary floating point is the wrong tool
    # for money that a person will read as a total.
    revenue_amount_pkr: Mapped[float | None] = mapped_column(Numeric(18, 2))
    revenue_amount_low_pkr: Mapped[float | None] = mapped_column(Numeric(18, 2))
    revenue_amount_high_pkr: Mapped[float | None] = mapped_column(Numeric(18, 2))
    cost_amount_pkr: Mapped[float | None] = mapped_column(Numeric(18, 2))
    estimate_basis: Mapped[EstimateBasis] = mapped_column(
        str_enum(EstimateBasis, 24), nullable=False, default=EstimateBasis.MODEL_ONLY
    )
    # The turnover the money columns were derived from, and over what period,
    # so the arithmetic is reproducible by the reader.
    baseline_annual_revenue_pkr: Mapped[float | None] = mapped_column(Numeric(18, 2))
    baseline_note: Mapped[str | None] = mapped_column(String(300))

    # --- Scenarios ----------------------------------------------------------
    # [{name, revenue_pct, probability, narrative}] for best / most likely /
    # worst. Stored whole because the three are read together or not at all.
    scenarios: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    # --- Supply chain -------------------------------------------------------
    supply_status: Mapped[SupplyChainStatus] = mapped_column(
        str_enum(SupplyChainStatus, 16), nullable=False, default=SupplyChainStatus.UNKNOWN
    )
    delivery_delay_days: Mapped[float | None] = mapped_column(Float)
    supply_note: Mapped[str | None] = mapped_column(Text)

    # --- Reasoning and provenance -------------------------------------------
    reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    assumptions: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    recommended_actions: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    # Which stored rows the estimate leaned on, beyond the finding itself:
    # price observations, projects, tenders. Same shape as a finding's.
    evidence: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    # What was missing. Shown verbatim, because "estimated without a turnover
    # figure" is the single most useful caveat this screen can carry.
    data_gaps: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.4)
    # When the *estimate* was made. Distinct from the event's own date, which
    # lives on the finding, and from `created_at`, which is a row fact.
    analysed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    producer: Mapped[str] = mapped_column(String(64), nullable=False, default="groq-impact-1")
    model: Mapped[str | None] = mapped_column(String(64))

    finding: Mapped[IntelligenceFinding] = relationship()
    supply_links: Mapped[list[SupplyLink]] = relationship(
        back_populates="impact", cascade="all, delete-orphan", lazy="selectin"
    )

    __table_args__ = (
        # One estimate per event per business. A re-analysis replaces the row
        # rather than adding a second opinion nobody asked for.
        UniqueConstraint("business_id", "finding_id", name="uq_event_impacts_finding"),
        Index("ix_event_impacts_business_analysed", "business_id", "analysed_at"),
        Index("ix_event_impacts_business_direction", "business_id", "direction"),
    )

    def __repr__(self) -> str:
        return f"EventImpact(business_id={self.business_id}, direction={self.direction})"


class SupplyLink(UUIDPrimaryKeyMixin, Base):
    """One supplier, route or material an event is estimated to affect.

    A row rather than a sentence, because the dashboard has to count them,
    group them by kind and show which are still unresolved -- none of which
    is possible once they are prose.
    """

    __tablename__ = "supply_links"

    impact_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("event_impacts.id", ondelete="CASCADE"), nullable=False
    )

    # "supplier", "route", "material", "input". Free-form on purpose: the
    # catalog decides what an industry's inputs are called, and a database
    # enum here would need a migration per industry.
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)

    # Signed percent for a material's price move, or the capacity change for
    # a route. Null when the event is qualitative.
    change_pct: Mapped[float | None] = mapped_column(Float)
    availability: Mapped[str | None] = mapped_column(String(64))
    delay_days: Mapped[float | None] = mapped_column(Float)

    # An alternative the owner could actually move to, if the model found one
    # in the retrieved rows. Never invented: the prompt requires it to come
    # from a cited row or be left null.
    alternative: Mapped[str | None] = mapped_column(String(300))
    note: Mapped[str | None] = mapped_column(Text)

    # Set when the figure came from a stored `material_prices` row rather
    # than from the model, which is what lets the UI badge it as observed.
    observed_price_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("material_prices.id", ondelete="SET NULL")
    )

    impact: Mapped[EventImpact] = relationship(back_populates="supply_links")

    __table_args__ = (Index("ix_supply_links_impact", "impact_id"),)

    def __repr__(self) -> str:
        return f"SupplyLink(kind={self.kind!r}, name={self.name!r})"


class ForecastCheck(UUIDPrimaryKeyMixin, Base):
    """One prediction, kept so it can later be scored against what happened.

    This is the table that stops the product grading its own homework. When
    an estimate says a named material will move by a percentage, that claim
    is written here with the price it was made against and the date it comes
    due. Later, `app.impact.accuracy` finds an observation collected after
    the due date and fills in what actually happened.

    Why only material prices
    ------------------------
    A prediction is worth storing here only if it can be checked against
    something this product independently collects. A business's actual
    revenue is not: nobody reports it to us, and asking the owner to grade
    the forecast would make the accuracy figure a survey. A material price
    is: `material_prices` is append-only, every row carries a source URL and
    a collection timestamp, and the same series the estimate was made from is
    the one it is scored against.

    So `predicted_pct` is the supply link's `change_pct`, `baseline_price` is
    the last observation before the estimate, and `observed_pct` is the move
    from that baseline to the first observation after `due_at`. The error is
    stored rather than computed on read, so a resolved check is a permanent
    record of a judgement made at a point in time.

    A row is never deleted to improve a score. `UNVERIFIABLE` exists so that
    a prediction nobody could check is counted as such.
    """

    __tablename__ = "forecast_checks"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    impact_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("event_impacts.id", ondelete="CASCADE"), nullable=False
    )
    # SET NULL rather than CASCADE: a re-analysis replaces the supply links,
    # and a prediction already made must survive the row that expressed it.
    # Losing the scorecard every time the estimate is refreshed would mean
    # the hit rate only ever covers predictions nobody revisited.
    supply_link_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("supply_links.id", ondelete="SET NULL")
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("material_products.id", ondelete="SET NULL")
    )

    #: What was predicted. One value today ("material_price_pct"); a column
    #: rather than an assumption so a second checkable metric does not need
    #: a new table.
    metric: Mapped[str] = mapped_column(String(32), nullable=False, default="material_price_pct")
    #: The material as the estimate named it, kept verbatim for display even
    #: if the product row is later removed.
    subject: Mapped[str] = mapped_column(String(200), nullable=False)

    predicted_pct: Mapped[float] = mapped_column(Float, nullable=False)
    predicted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    horizon: Mapped[ImpactHorizon] = mapped_column(
        str_enum(ImpactHorizon, 16), nullable=False, default=ImpactHorizon.SHORT_TERM
    )
    #: When the prediction becomes checkable: the horizon's representative
    #: length after it was made.
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # --- What it was measured from (collected, not estimated) --------------
    baseline_price: Mapped[float | None] = mapped_column(Numeric(16, 4))
    baseline_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # --- What actually happened (collected, filled in on resolution) -------
    observed_price: Mapped[float | None] = mapped_column(Numeric(16, 4))
    observed_pct: Mapped[float | None] = mapped_column(Float)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    #: |predicted - observed|, in percentage points. The headline error.
    absolute_error: Mapped[float | None] = mapped_column(Float)
    #: Did the forecast at least get the direction right? Tracked separately
    #: because for most decisions it matters more than the magnitude, and a
    #: small mean error hides a coin-flip on sign.
    direction_correct: Mapped[bool | None] = mapped_column(Boolean)

    status: Mapped[ForecastCheckStatus] = mapped_column(
        str_enum(ForecastCheckStatus, 16), nullable=False, default=ForecastCheckStatus.PENDING
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(String(300))

    impact: Mapped[EventImpact] = relationship()

    __table_args__ = (
        # The natural key is the *claim*: this event, this material, this
        # metric. Not the supply-link row that expressed it -- a re-analysis
        # deletes and recreates those, so keying on the link would file a
        # second pending check for a claim already being tracked and then
        # count one prediction twice in the hit rate.
        UniqueConstraint("impact_id", "product_id", "metric", name="uq_forecast_checks_claim"),
        Index("ix_forecast_checks_business_status", "business_id", "status"),
        Index("ix_forecast_checks_due", "status", "due_at"),
        Index("ix_forecast_checks_business_resolved", "business_id", "resolved_at"),
    )

    def __repr__(self) -> str:
        return (
            f"ForecastCheck(subject={self.subject!r}, predicted={self.predicted_pct}, "
            f"status={self.status})"
        )


__all__ = ["EventImpact", "ForecastCheck", "SupplyLink"]
