"""Subscription plans, subscriptions and usage counters.

No payment provider is wired up. `Subscription` records what a business is
entitled to and `provider`/`provider_ref` are the seam a Pakistani gateway
(Safepay, PayFast, JazzCash) plugs into later. Nothing here moves money or
pretends to have.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONBType, TimestampMixin, UUIDPrimaryKeyMixin, UUIDType, str_enum
from app.db.models.enums import PlanTier, SubscriptionStatus


class Plan(UUIDPrimaryKeyMixin, Base):
    """A purchasable tier. Seeded from config, not created by users."""

    __tablename__ = "plans"

    tier: Mapped[PlanTier] = mapped_column(
        str_enum(PlanTier, 16),
        unique=True,
        nullable=False,
    )
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False)

    price_pkr_monthly: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False, default=0)

    # Null means unlimited. Enforced in app code, not by the database, so a
    # limit change is a config change rather than a migration.
    max_competitors: Mapped[int | None] = mapped_column(Integer)
    max_analyst_queries_daily: Mapped[int | None] = mapped_column(Integer)
    max_alerts_daily: Mapped[int | None] = mapped_column(Integer)
    history_days: Mapped[int | None] = mapped_column(Integer)

    features: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    subscriptions: Mapped[list[Subscription]] = relationship(back_populates="plan")


class Subscription(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """What a business is currently entitled to. One active row per business."""

    __tablename__ = "subscriptions"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("plans.id", ondelete="RESTRICT"), nullable=False
    )

    status: Mapped[SubscriptionStatus] = mapped_column(
        str_enum(SubscriptionStatus, 16),
        nullable=False,
        default=SubscriptionStatus.TRIALING,
    )
    current_period_end: Mapped[date | None] = mapped_column(Date)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Seam for a payment gateway. Null until one is configured.
    provider: Mapped[str | None] = mapped_column(String(32))
    provider_ref: Mapped[str | None] = mapped_column(String(120))

    plan: Mapped[Plan] = relationship(back_populates="subscriptions")


class UsageCounter(UUIDPrimaryKeyMixin, Base):
    """Per-business, per-metric, per-day tally used to enforce plan limits."""

    __tablename__ = "usage_counters"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    metric: Mapped[str] = mapped_column(String(64), nullable=False)
    for_date: Mapped[date] = mapped_column(Date, nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("business_id", "metric", "for_date", name="uq_usage_counters_day"),
        Index("ix_usage_counters_lookup", "business_id", "for_date"),
    )
