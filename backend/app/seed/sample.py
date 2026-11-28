"""Clearly-labelled sample intelligence for development.

Why this exists: until ingestion runs, every feed, chart and analyst answer is
empty, which makes the product impossible to evaluate. These rows fill it in.

How it stays honest:

* every row is written with ``origin=DataOrigin.SAMPLE``
* the API returns that field and the UI renders a "Sample data" badge
* ``/api/v1/dev/sample`` only exists when ``ENVIRONMENT`` is ``development``
* the analyst refuses to cite sample rows as evidence about the real market

Nothing here is a real market observation, and nothing here is reachable in
production. The text is written to be plausible for the category so layout and
matching can be judged; the numbers are illustrative, not researched.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import Business, Insight, InsightMatch, Recommendation
from app.db.models.enums import DataOrigin, ImpactLevel, InsightCategory

PRODUCER = "sample-1"


@dataclass(frozen=True)
class SampleInsight:
    category: InsightCategory
    title: str
    summary: str
    why_it_matters: str
    impact: ImpactLevel
    source_name: str
    days_ago: int
    input_keys: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    financial_note: str | None = None
    deadline_days: int | None = None
    reference: str | None = None
    value_pkr: float | None = None
    confidence: float = 0.6


_CONSTRUCTION: tuple[SampleInsight, ...] = (
    SampleInsight(
        category=InsightCategory.COST_CHANGE,
        title="Cement prices rise again in northern markets",
        summary=(
            "Retail cement in Punjab moved up for a third consecutive week, with "
            "dealers citing higher coal and freight costs."
        ),
        why_it_matters=(
            "Cement is one of your tracked inputs. A sustained rise feeds straight "
            "into quoted project costs on anything not yet locked in."
        ),
        impact=ImpactLevel.HIGH,
        source_name="Business Recorder",
        days_ago=1,
        input_keys=["cement"],
        actions=[
            "Re-check quotes still open on fixed-price terms.",
            "Ask suppliers to hold current rates in writing for 30 days.",
        ],
        financial_note=(
            "Illustrative only: at 2,000 bags a month, a PKR 30/bag move is roughly "
            "PKR 60,000 a month. Assumes volume and mix unchanged."
        ),
        confidence=0.72,
    ),
    SampleInsight(
        category=InsightCategory.OPPORTUNITY,
        title="Provincial roads authority invites bids for a resurfacing package",
        summary=(
            "A works department has advertised a tender for carriageway resurfacing "
            "across several districts, with bids closing in three weeks."
        ),
        why_it_matters=(
            "You are a general contractor in Punjab, which matches both the work "
            "type and the region."
        ),
        impact=ImpactLevel.MEDIUM,
        source_name="Public procurement notice",
        days_ago=2,
        actions=["Confirm your PEC licence category covers this package."],
        deadline_days=21,
        reference="SAMPLE-TENDER-0000",
        value_pkr=48_000_000,
        confidence=0.55,
    ),
    SampleInsight(
        category=InsightCategory.RISK,
        title="Brick kiln operators warn of a seasonal shutdown",
        summary=(
            "Kiln associations have signalled closures during the smog control "
            "period, which typically tightens brick supply in the region."
        ),
        why_it_matters=(
            "Bricks are on your watchlist. A supply squeeze during an active build "
            "is a schedule risk before it is a price one."
        ),
        impact=ImpactLevel.HIGH,
        source_name="Dawn",
        days_ago=3,
        input_keys=["bricks"],
        actions=["Confirm brick deliveries for the next six weeks."],
        confidence=0.6,
    ),
    SampleInsight(
        category=InsightCategory.REGULATORY_UPDATE,
        title="Revised withholding rates proposed for construction contracts",
        summary=(
            "A proposal under discussion would change withholding treatment on "
            "certain contractor payments."
        ),
        why_it_matters="Changes here affect your net receipt per invoice.",
        impact=ImpactLevel.MEDIUM,
        source_name="The Express Tribune",
        days_ago=5,
        actions=["Ask your tax adviser whether current contracts are affected."],
        confidence=0.45,
    ),
)

_FUEL: tuple[SampleInsight, ...] = (
    SampleInsight(
        category=InsightCategory.COST_CHANGE,
        title="Fortnightly petroleum price review due this week",
        summary=(
            "The regulator's scheduled price review falls at the end of this week, "
            "with trade press pointing to upward pressure."
        ),
        why_it_matters=(
            "Petrol and diesel are your two largest tracked inputs. A revision "
            "changes both your purchase cost and your pump margin on the same day."
        ),
        impact=ImpactLevel.CRITICAL,
        source_name="Business Recorder",
        days_ago=1,
        input_keys=["petrol", "diesel"],
        actions=[
            "Plan tank top-ups ahead of the notification date.",
            "Check that pump display updates are ready for the new rates.",
        ],
        confidence=0.7,
    ),
    SampleInsight(
        category=InsightCategory.RISK,
        title="Tanker association threatens a strike over freight rates",
        summary=(
            "A transporters' body has warned of a work stoppage if freight rates are not revised."
        ),
        why_it_matters="A stoppage means dry pumps within days, not weeks.",
        impact=ImpactLevel.HIGH,
        source_name="Geo",
        days_ago=2,
        actions=["Confirm your next two deliveries are scheduled and acknowledged."],
        confidence=0.5,
    ),
    SampleInsight(
        category=InsightCategory.MARKET_TREND,
        title="LPG demand climbing ahead of winter",
        summary="Seasonal demand is building, with dealers reporting firmer rates.",
        why_it_matters="LPG is on your watchlist and margins move with demand.",
        impact=ImpactLevel.MEDIUM,
        source_name="ProPakistani",
        days_ago=4,
        input_keys=["lpg"],
        confidence=0.5,
    ),
)

_FOOD: tuple[SampleInsight, ...] = (
    SampleInsight(
        category=InsightCategory.COST_CHANGE,
        title="Flour mills signal higher atta rates",
        summary=(
            "Mill associations have indicated upward revision in flour rates, "
            "citing wheat procurement costs."
        ),
        why_it_matters="Atta is your largest tracked input by volume.",
        impact=ImpactLevel.HIGH,
        source_name="Daily Jang",
        days_ago=1,
        input_keys=["wheat_flour"],
        actions=["Review menu or shelf pricing on flour-heavy lines."],
        confidence=0.65,
    ),
    SampleInsight(
        category=InsightCategory.REGULATORY_UPDATE,
        title="Food authority announces an inspection drive",
        summary=(
            "The provincial food authority has announced stepped-up inspections "
            "across food businesses in the district."
        ),
        why_it_matters="A failed inspection closes you for days, not hours.",
        impact=ImpactLevel.HIGH,
        source_name="Dawn",
        days_ago=2,
        actions=["Check that licences and staff medical records are current."],
        confidence=0.6,
    ),
    SampleInsight(
        category=InsightCategory.OPPORTUNITY,
        title="Utility Stores invites supplier registrations",
        summary="A registration window has opened for packaged-goods suppliers.",
        why_it_matters="A route to volume that does not depend on footfall.",
        impact=ImpactLevel.MEDIUM,
        source_name="Public procurement notice",
        days_ago=6,
        deadline_days=14,
        reference="SAMPLE-REG-0000",
        confidence=0.4,
    ),
)

_EDUCATION: tuple[SampleInsight, ...] = (
    SampleInsight(
        category=InsightCategory.REGULATORY_UPDATE,
        title="Regulator reiterates the cap on annual fee increases",
        summary=(
            "The provincial regulator has restated limits on fee increases without prior approval."
        ),
        why_it_matters=(
            "Your fee schedule is your revenue line. An increase above the cap "
            "without approval is refundable and fineable."
        ),
        impact=ImpactLevel.CRITICAL,
        source_name="The News",
        days_ago=1,
        actions=["Check next term's fee notice against the stated cap."],
        confidence=0.7,
    ),
    SampleInsight(
        category=InsightCategory.RISK,
        title="Smog advisory raises the prospect of school closures",
        summary="Air quality measures under discussion include temporary closures.",
        why_it_matters="Closure days cost you transport and staff cost with no fee relief.",
        impact=ImpactLevel.HIGH,
        source_name="The Express Tribune",
        days_ago=2,
        actions=["Confirm your online fallback works for every class."],
        confidence=0.55,
    ),
    SampleInsight(
        category=InsightCategory.COST_CHANGE,
        title="Paper costs push textbook and copy prices up",
        summary="Printers report higher input costs feeding into stationery prices.",
        why_it_matters="Textbooks and stationery are tracked inputs for your campus.",
        impact=ImpactLevel.MEDIUM,
        source_name="ProPakistani",
        days_ago=5,
        input_keys=["textbooks", "stationery"],
        confidence=0.5,
    ),
)

BY_CATEGORY: dict[str, tuple[SampleInsight, ...]] = {
    "construction": _CONSTRUCTION,
    "fuel": _FUEL,
    "food": _FOOD,
    "education": _EDUCATION,
}


def clear_sample_data(db: Session, business: Business) -> int:
    """Remove every sample row for one business. Live rows are untouched."""
    insight_ids = list(
        db.scalars(
            select(Insight.id)
            .join(InsightMatch, InsightMatch.insight_id == Insight.id)
            .where(
                InsightMatch.business_id == business.id,
                Insight.origin == DataOrigin.SAMPLE,
            )
        )
    )
    db.execute(
        delete(Recommendation).where(
            Recommendation.business_id == business.id,
            Recommendation.origin == DataOrigin.SAMPLE,
        )
    )
    if insight_ids:
        db.execute(delete(Insight).where(Insight.id.in_(insight_ids)))
    db.flush()
    return len(insight_ids)


def generate_sample_data(db: Session, business: Business) -> int:
    """Create sample insights and recommendations for one business.

    Replaces any previous sample rows so the result is the same whether this
    runs once or ten times.
    """
    clear_sample_data(db, business)

    specs = BY_CATEGORY.get(business.category_key, ())
    tracked = {item.input_key for item in business.inputs}
    now = datetime.now(UTC)
    created = 0

    for spec in specs:
        insight = Insight(
            category=spec.category,
            title=spec.title,
            summary=spec.summary,
            why_it_matters=spec.why_it_matters,
            impact_level=spec.impact,
            confidence=spec.confidence,
            source_name=spec.source_name,
            source_url=None,  # a fake link would invite someone to click it
            published_at=now - timedelta(days=spec.days_ago),
            category_key=business.category_key,
            region_keys=[region.region_key for region in business.regions],
            input_keys=spec.input_keys,
            opportunity_deadline=(
                date.today() + timedelta(days=spec.deadline_days) if spec.deadline_days else None
            ),
            opportunity_reference=spec.reference,
            estimated_value_pkr=spec.value_pkr,
            financial_impact_note=spec.financial_note,
            recommended_actions=list(spec.actions),
            evidence=[],
            origin=DataOrigin.SAMPLE,
            producer=PRODUCER,
        )
        # Relevance rewards an insight touching an input this business tracks.
        overlap = tracked.intersection(spec.input_keys)
        relevance = min(0.95, 0.45 + 0.2 * len(overlap) + (0.1 if spec.impact else 0))
        reasons = [f"category: {business.category_key}"]
        reasons += [f"tracked input: {key}" for key in sorted(overlap)]

        insight.matches.append(
            InsightMatch(business_id=business.id, relevance=relevance, reasons=reasons)
        )
        db.add(insight)
        created += 1

    db.flush()

    top = sorted(specs, key=lambda s: (s.impact != ImpactLevel.CRITICAL, s.days_ago))[:3]
    for position, spec in enumerate(top):
        if not spec.actions:
            continue
        db.add(
            Recommendation(
                business_id=business.id,
                for_date=date.today(),
                title=spec.actions[0],
                rationale=spec.why_it_matters,
                priority=position + 1,
                insight_ids=[],
                origin=DataOrigin.SAMPLE,
                producer=PRODUCER,
            )
        )

    db.flush()
    return created
