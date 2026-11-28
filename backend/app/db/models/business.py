"""Tenant root. Every business-owned row hangs off `businesses.id`."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import (
    Base,
    JSONBType,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    UUIDType,
    str_enum,
)
from app.db.models.enums import BusinessSize

if TYPE_CHECKING:
    from app.db.models.user import User


class Business(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "businesses"

    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)

    # Config-driven keys validated against the YAML registry at write time,
    # not by a database enum, so a new category needs no migration.
    category_key: Mapped[str] = mapped_column(String(64), nullable=False)
    subcategory_key: Mapped[str | None] = mapped_column(String(64))

    city_key: Mapped[str] = mapped_column(String(64), nullable=False)
    size: Mapped[BusinessSize] = mapped_column(
        str_enum(BusinessSize, 16),
        nullable=False,
    )

    # --- Free-text profile -------------------------------------------------
    # What the owner says about themselves. Used to steer the analyst: the
    # same motorway means something different to a cement supplier and to a
    # haulier, and the catalog keys alone do not carry that.
    description: Mapped[str | None] = mapped_column(Text)
    products_services: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    target_customers: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    suppliers: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    # Which revision of the category config seeded this business, so a later
    # config change is traceable rather than silently retroactive.
    config_version: Mapped[str | None] = mapped_column(String(32))
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    owner: Mapped[User] = relationship(back_populates="businesses")
    regions: Mapped[list[BusinessRegion]] = relationship(
        back_populates="business", cascade="all, delete-orphan"
    )
    inputs: Mapped[list[BusinessInput]] = relationship(
        back_populates="business", cascade="all, delete-orphan"
    )

    __table_args__ = (Index("ix_businesses_owner", "owner_user_id"),)

    def __repr__(self) -> str:
        return f"Business(id={self.id}, category={self.category_key!r})"


class BusinessRegion(UUIDPrimaryKeyMixin, Base):
    """Regions a business operates in, beyond its home city."""

    __tablename__ = "business_regions"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    region_key: Mapped[str] = mapped_column(String(64), nullable=False)

    business: Mapped[Business] = relationship(back_populates="regions")

    __table_args__ = (
        UniqueConstraint("business_id", "region_key", name="uq_business_regions_pair"),
    )


class BusinessInput(UUIDPrimaryKeyMixin, Base):
    """Key inputs (wheat, sugar, diesel...) seeded from the category config.

    `is_custom` marks inputs the owner typed themselves, which have no
    keywords in the config and so match on their own label only.
    """

    __tablename__ = "business_inputs"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    input_key: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    is_custom: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    business: Mapped[Business] = relationship(back_populates="inputs")

    __table_args__ = (UniqueConstraint("business_id", "input_key", name="uq_business_inputs_pair"),)
