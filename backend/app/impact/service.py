"""Turning model estimates into stored rows, and refusing the ones that cannot be.

This is the gate. Everything the model returned passes through here, and
three things can stop it:

1. **An estimate that cites nothing, or cites an event outside the batch it
   was shown, is dropped.** `event_refs` is checked against the list that was
   actually sent. This is the same ledger discipline the findings writer
   applies to `source_url`, for the same reason: a number attached to an
   event nobody retrieved is unfalsifiable.

2. **Money is computed, never accepted.** The model has no money field; the
   PKR columns are filled by `estimate.compute_money` from the owner's own
   turnover, or left NULL with a data gap explaining why.

3. **A supply link naming something that appears nowhere is dropped.** The
   prompt forbids inventing a supplier; this enforces it against the profile
   and the event text rather than trusting that it worked.

Re-analysis replaces an event's estimate rather than adding a second one, so
the dashboard never shows two contradictory numbers for one event and the
unique constraint carries the rule.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.ai import BusinessProfile, IntelligenceFinding, IntelligenceRun
from app.db.models.business import Business
from app.db.models.enums import (
    EventDirection,
    ImpactHorizon,
    ImpactLevel,
    SupplyChainStatus,
)
from app.db.models.impact import EventImpact, SupplyLink
from app.impact.accuracy import record_checks
from app.impact.analyst import (
    MAX_EVENTS_PER_CALL,
    PRODUCER,
    EventEstimate,
    estimate_impacts,
)
from app.impact.baseline import RevenueBaseline, baseline_from_profile_revenue
from app.impact.estimate import clamp_pct, compute_money
from app.intelligence.profile import get_profile, read_revenue
from app.providers.llm import get_llm_client
from app.providers.llm.base import LLMClient
from app.text.normalize import normalise_text

logger = logging.getLogger(__name__)

#: Supply-link names shorter than this are not checkable against the source
#: text without matching half of it by accident.
MIN_LINK_NAME_CHARS = 3


@dataclass(frozen=True, slots=True)
class ImpactResult:
    business_id: Any
    analysed: int = 0
    stored: int = 0
    skipped_irrelevant: int = 0
    rejected: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    note: str | None = None

    def summary(self) -> str:
        return (
            f"{self.stored} stored, {self.skipped_irrelevant} not relevant, "
            f"{self.rejected} rejected of {self.analysed} analysed"
        )


def _enum_or(value: str | None, enum_cls: Any, default: Any) -> Any:
    """Coerce a model string onto an enum, falling back rather than failing.

    The schema constrains these with `enum`, so a bad value means the
    provider did not enforce it -- worth a default, not worth discarding an
    otherwise complete estimate.
    """
    if not value:
        return default
    try:
        return enum_cls(str(value).strip().lower())
    except ValueError:
        return default


def _supportable(name: str, haystack: str) -> bool:
    """Is this name present in the material the model was given?

    Token containment rather than substring: "Lucky Cement Ltd" should match
    a profile that says "Lucky Cement", and "Attock Refinery" should not be
    matched by the word "refinery" alone.
    """
    tokens = [token for token in normalise_text(name).split() if len(token) > 2]
    if not tokens:
        return False
    return all(token in haystack for token in tokens)


def _supply_haystack(
    business: Business, profile: BusinessProfile | None, findings: list[IntelligenceFinding]
) -> str:
    """Everything a supply link is allowed to have come from."""
    parts: list[str] = [business.name]
    parts.extend(str(item) for item in (business.suppliers or []))
    parts.extend(str(item) for item in (business.products_services or []))
    parts.append(business.description or "")
    if profile is not None:
        for field in (
            profile.suppliers,
            profile.products_services,
            profile.major_expenses,
            profile.market_dependencies,
            profile.competitors,
        ):
            parts.extend(str(item) for item in (field or []))
        parts.append(profile.description or "")
    for finding in findings:
        parts.extend([finding.what_happened, finding.why_it_matters, finding.industry or ""])
    for item in business.inputs:
        parts.append(item.label)
    return normalise_text(" ".join(part for part in parts if part))


def _scenarios_payload(estimate: EventEstimate) -> list[dict[str, Any]]:
    """The three scenarios, normalised and bounded.

    Probabilities are not renormalised to sum to one: if the model returned
    something that does not add up, that is information about the estimate's
    quality and flattening it would hide it. They are only clamped.
    """
    return [
        {
            "name": scenario.name,
            "revenue_pct": clamp_pct(scenario.revenue_pct),
            "probability": max(0.0, min(1.0, scenario.probability)),
            "narrative": scenario.narrative,
        }
        for scenario in estimate.scenarios
    ]


def _write_impact(
    session: Session,
    *,
    business: Business,
    finding: IntelligenceFinding,
    estimate: EventEstimate,
    baseline: RevenueBaseline | None,
    haystack: str,
    run: IntelligenceRun | None,
    model: str | None,
) -> EventImpact:
    """Store one estimate, replacing any previous one for the same event."""
    horizon = _enum_or(estimate.horizon, ImpactHorizon, ImpactHorizon.SHORT_TERM)

    gaps: list[str] = []
    if finding.happened_on is None:
        gaps.append("The event's own date was not published, so the horizon starts from today.")

    maths = compute_money(
        baseline=baseline,
        revenue_pct=estimate.revenue_pct,
        revenue_pct_low=estimate.revenue_pct_low,
        revenue_pct_high=estimate.revenue_pct_high,
        operating_cost_pct=estimate.operating_cost_pct,
        horizon=horizon,
        model_confidence=estimate.confidence,
        extra_gaps=gaps,
    )

    existing = session.scalar(
        select(EventImpact).where(
            EventImpact.business_id == business.id,
            EventImpact.finding_id == finding.id,
        )
    )
    impact = existing or EventImpact(business_id=business.id, finding_id=finding.id)

    impact.run_id = run.id if run is not None else None
    impact.direction = _enum_or(estimate.direction, EventDirection, EventDirection.NEUTRAL)
    impact.severity = _enum_or(estimate.severity, ImpactLevel, ImpactLevel.MEDIUM)
    impact.horizon = horizon
    impact.duration_note = estimate.duration_note

    impact.revenue_pct = clamp_pct(estimate.revenue_pct)
    impact.revenue_pct_low = clamp_pct(estimate.revenue_pct_low)
    impact.revenue_pct_high = clamp_pct(estimate.revenue_pct_high)
    impact.profit_pct = clamp_pct(estimate.profit_pct)
    impact.operating_cost_pct = clamp_pct(estimate.operating_cost_pct)
    impact.supply_chain_pct = clamp_pct(estimate.supply_chain_pct)

    impact.revenue_amount_pkr = maths.revenue_amount_pkr
    impact.revenue_amount_low_pkr = maths.revenue_amount_low_pkr
    impact.revenue_amount_high_pkr = maths.revenue_amount_high_pkr
    impact.cost_amount_pkr = maths.cost_amount_pkr
    impact.estimate_basis = maths.basis
    impact.baseline_annual_revenue_pkr = maths.baseline_annual_revenue_pkr
    impact.baseline_note = maths.baseline_note

    impact.scenarios = _scenarios_payload(estimate)
    impact.supply_status = _enum_or(
        estimate.supply_status, SupplyChainStatus, SupplyChainStatus.UNKNOWN
    )
    impact.delivery_delay_days = estimate.delivery_delay_days
    impact.supply_note = estimate.supply_note

    impact.reasoning = estimate.reasoning or finding.why_it_matters
    impact.assumptions = list(estimate.assumptions)
    impact.recommended_actions = list(estimate.recommended_actions)
    # The finding already carries its own evidence; this records the link
    # back to it so an impact row is self-describing in an export.
    impact.evidence = [
        {
            "kind": "finding",
            "finding_id": str(finding.id),
            "source_url": finding.source_url,
            "source_name": finding.source_name,
            "published_on": finding.happened_on.isoformat() if finding.happened_on else None,
        },
        *list(finding.evidence or []),
    ]
    impact.data_gaps = maths.data_gaps
    impact.confidence = maths.confidence
    impact.analysed_at = datetime.now(UTC)
    impact.producer = PRODUCER
    impact.model = model

    if existing is None:
        session.add(impact)
    session.flush()

    # Replace the links wholesale. A re-analysis that found fewer affected
    # suppliers must not leave the old ones on screen.
    for link in list(impact.supply_links):
        session.delete(link)
    impact.supply_links.clear()

    for raw in estimate.supply_links:
        if len(raw.name.strip()) < MIN_LINK_NAME_CHARS:
            continue
        if not _supportable(raw.name, haystack):
            logger.info(
                "impact: dropped supply link %r for business %s; not named in the "
                "profile or the events",
                raw.name,
                business.id,
            )
            continue
        alternative = raw.alternative
        if alternative and not _supportable(alternative, haystack):
            # The prompt allows an alternative only when it is named in the
            # material. An unsupported one is dropped, keeping the rest of
            # the link, which is still useful.
            alternative = None
        impact.supply_links.append(
            SupplyLink(
                kind=(raw.kind or "input")[:32],
                name=raw.name.strip()[:200],
                change_pct=clamp_pct(raw.change_pct),
                availability=raw.availability,
                delay_days=raw.delay_days,
                alternative=alternative,
                note=raw.note,
            )
        )

    session.flush()

    # Write down the checkable claims this estimate just made, so they can
    # be scored later against prices nobody here controls. Best-effort: the
    # estimate is the deliverable and a scorecard that failed to record must
    # not lose it.
    try:
        record_checks(session, business, impact)
    except Exception:
        logger.exception(
            "impact: could not record forecast checks for business %s; "
            "the estimate itself is unaffected",
            business.id,
        )

    return impact


def analyse_findings(
    session: Session,
    business: Business,
    findings: list[IntelligenceFinding],
    *,
    client: LLMClient | None = None,
    run: IntelligenceRun | None = None,
) -> ImpactResult:
    """Estimate impacts for a batch of this business's findings."""
    client = client or get_llm_client()
    if not client.is_enabled:
        return ImpactResult(business_id=business.id, note="no model configured")
    if not findings:
        return ImpactResult(business_id=business.id, note="no events to analyse")

    profile = get_profile(session, business.id)
    baseline = baseline_from_profile_revenue(read_revenue(profile) if profile else None)
    if baseline is None:
        logger.info(
            "impact: no usable turnover for business %s; estimates will be percentage-only",
            business.id,
        )

    analysed = stored = skipped = rejected = 0
    prompt_tokens = completion_tokens = 0
    note: str | None = None

    for start in range(0, len(findings), MAX_EVENTS_PER_CALL):
        batch = findings[start : start + MAX_EVENTS_PER_CALL]
        analysis, model_name, used_prompt, used_completion = estimate_impacts(
            client, business, profile, batch
        )
        prompt_tokens += used_prompt
        completion_tokens += used_completion
        analysed += len(batch)
        if analysis is None:
            note = "estimation unavailable"
            continue
        note = analysis.note or note

        haystack = _supply_haystack(business, profile, batch)
        for estimate in analysis.estimates:
            refs = [ref for ref in estimate.event_refs if 1 <= ref <= len(batch)]
            if not refs:
                # Cites nothing we showed it. The ledger rule: no citation,
                # no row.
                rejected += 1
                logger.info(
                    "impact: rejected an estimate for business %s citing %s, "
                    "which is outside the batch of %d",
                    business.id,
                    estimate.event_refs,
                    len(batch),
                )
                continue
            if not estimate.relevant:
                skipped += 1
                continue

            # An estimate may cite several events; it is attached to the
            # first, which is the one it is primarily about.
            finding = batch[refs[0] - 1]
            _write_impact(
                session,
                business=business,
                finding=finding,
                estimate=estimate,
                baseline=baseline,
                haystack=haystack,
                run=run,
                model=model_name,
            )
            stored += 1

    result = ImpactResult(
        business_id=business.id,
        analysed=analysed,
        stored=stored,
        skipped_irrelevant=skipped,
        rejected=rejected,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        note=note,
    )
    logger.info("impact: business=%s %s", business.id, result.summary())
    return result


def unanalysed_findings(
    session: Session, business_id: uuid.UUID, *, limit: int = 24
) -> list[IntelligenceFinding]:
    """Findings for this business that have no impact estimate yet.

    Newest first: a backlog is worked from the most recent event, because an
    estimate about last month's news is worth less than one about today's.
    """
    estimated = select(EventImpact.finding_id).where(EventImpact.business_id == business_id)
    return list(
        session.scalars(
            select(IntelligenceFinding)
            .where(
                IntelligenceFinding.business_id == business_id,
                IntelligenceFinding.dismissed_at.is_(None),
                IntelligenceFinding.id.not_in(estimated),
            )
            .order_by(IntelligenceFinding.created_at.desc())
            .limit(limit)
        )
    )


__all__ = [
    "ImpactResult",
    "analyse_findings",
    "unanalysed_findings",
]
