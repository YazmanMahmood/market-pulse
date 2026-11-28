"""Subscription plans, seeded from code rather than typed into the database.

Prices are placeholders until commercial terms are set. Limits are enforced in
`app.services.limits`, not by the schema, so changing a number here is a deploy
rather than a migration.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Plan
from app.db.models.enums import PlanTier


@dataclass(frozen=True)
class PlanSpec:
    tier: PlanTier
    label: str
    description: str
    price_pkr_monthly: int
    max_competitors: int | None
    max_analyst_queries_daily: int | None
    max_alerts_daily: int | None
    history_days: int | None
    sort_order: int
    features: list[str] = field(default_factory=list)


PLANS: tuple[PlanSpec, ...] = (
    PlanSpec(
        tier=PlanTier.FREE,
        label="Free",
        description="One category, daily feed and a taste of the analyst.",
        price_pkr_monthly=0,
        max_competitors=3,
        max_analyst_queries_daily=5,
        max_alerts_daily=5,
        history_days=14,
        sort_order=0,
        features=[
            "Daily intelligence feed",
            "3 competitors",
            "5 analyst questions a day",
            "14 days of history",
        ],
    ),
    PlanSpec(
        tier=PlanTier.GROWTH,
        label="Growth",
        description="For a business that needs the full picture every morning.",
        price_pkr_monthly=4500,
        max_competitors=15,
        max_analyst_queries_daily=50,
        max_alerts_daily=50,
        history_days=180,
        sort_order=1,
        features=[
            "Everything in Free",
            "15 competitors",
            "50 analyst questions a day",
            "Opportunity and tender tracking",
            "180 days of history",
            "Email alerts",
        ],
    ),
    PlanSpec(
        tier=PlanTier.BUSINESS,
        label="Business",
        description="Unlimited monitoring, full history, priority alerting.",
        price_pkr_monthly=12000,
        max_competitors=None,
        max_analyst_queries_daily=None,
        max_alerts_daily=None,
        history_days=None,
        sort_order=2,
        features=[
            "Everything in Growth",
            "Unlimited competitors",
            "Unlimited analyst questions",
            "Full history",
            "WhatsApp alerts when available",
        ],
    ),
)


def seed_plans(db: Session) -> int:
    """Insert or update every plan. Safe to run repeatedly."""
    changed = 0
    for spec in PLANS:
        plan = db.scalar(select(Plan).where(Plan.tier == spec.tier))
        if plan is None:
            plan = Plan(tier=spec.tier)
            db.add(plan)
            changed += 1
        plan.label = spec.label
        plan.description = spec.description
        plan.price_pkr_monthly = spec.price_pkr_monthly
        plan.max_competitors = spec.max_competitors
        plan.max_analyst_queries_daily = spec.max_analyst_queries_daily
        plan.max_alerts_daily = spec.max_alerts_daily
        plan.history_days = spec.history_days
        plan.features = list(spec.features)
        plan.sort_order = spec.sort_order
        plan.is_active = True
    db.flush()
    return changed


def default_plan(db: Session) -> Plan:
    """The plan a new business starts on."""
    plan = db.scalar(select(Plan).where(Plan.tier == PlanTier.FREE))
    if plan is None:
        seed_plans(db)
        plan = db.scalar(select(Plan).where(Plan.tier == PlanTier.FREE))
    if plan is None:  # pragma: no cover - seed_plans just created it
        raise RuntimeError("free plan missing after seeding")
    return plan
