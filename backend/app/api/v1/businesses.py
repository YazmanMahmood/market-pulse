"""Onboarding: create and edit the caller's business.

One business per user for now. Every read is scoped to the authenticated
owner; nothing here accepts a business id from the request body.

Creating a business also generates its intelligence configuration. That is
not a convenience: the configuration is what decides the search terms, the
watched commodities, the competitors and the social sources for this
business, so a business without one is monitored by nothing. Only the
assistant path used to generate it, which left every form-created business
-- including every account that tried the assistant and fell back to the
form -- with an empty monitoring plan and no visible reason why.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request, status
from sqlalchemy import select

from app.catalog.loader import catalog_version, get_category
from app.core.deps import CurrentUser, DbDep
from app.core.errors import ConflictError, NotFoundError
from app.db.models import Business
from app.db.models.business import BusinessInput, BusinessRegion
from app.db.models.enums import AuditAction
from app.intelligence.config import ConfigUnavailableError, generate_config
from app.schemas.business import (
    BusinessCreate,
    BusinessInputIn,
    BusinessInputOut,
    BusinessOut,
    BusinessUpdate,
)
from app.services import audit

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/businesses", tags=["businesses"])


def _to_out(business: Business) -> BusinessOut:
    return BusinessOut(
        id=business.id,
        name=business.name,
        category_key=business.category_key,
        subcategory_key=business.subcategory_key,
        city_key=business.city_key,
        size=business.size,
        region_keys=sorted(region.region_key for region in business.regions),
        inputs=[
            BusinessInputOut(key=item.input_key, label=item.label, is_custom=item.is_custom)
            for item in sorted(business.inputs, key=lambda item: item.label)
        ],
        description=business.description,
        products_services=list(business.products_services or []),
        target_customers=list(business.target_customers or []),
        suppliers=list(business.suppliers or []),
        onboarding_completed=business.onboarding_completed,
        config_version=business.config_version,
        created_at=business.created_at,
    )


def _owned_business(db: DbDep, user: CurrentUser) -> Business | None:
    return db.scalar(select(Business).where(Business.owner_user_id == user.id))


@router.post("", response_model=BusinessOut, status_code=status.HTTP_201_CREATED)
def create_business(
    payload: BusinessCreate, request: Request, db: DbDep, user: CurrentUser
) -> BusinessOut:
    if _owned_business(db, user) is not None:
        raise ConflictError("This account already has a business")

    category = get_category(payload.category_key)
    business = Business(
        owner_user_id=user.id,
        name=payload.name,
        category_key=payload.category_key,
        subcategory_key=payload.subcategory_key,
        city_key=payload.city_key,
        size=payload.size,
        description=payload.description,
        products_services=list(payload.products_services),
        target_customers=list(payload.target_customers),
        suppliers=list(payload.suppliers),
        config_version=catalog_version(),
        onboarding_completed=True,
    )

    # The home city always counts as a covered region, so the matcher does
    # not need a special case for it later.
    for region_key in sorted({*payload.region_keys, payload.city_key}):
        business.regions.append(BusinessRegion(region_key=region_key))

    # An empty selection falls back to the category defaults rather than
    # leaving a business that matches nothing.
    chosen = payload.inputs or [
        BusinessInputIn(key=item.key, label=item.label, is_custom=False)
        for item in category.key_inputs
        if item.default_selected
    ]
    for item in chosen:
        business.inputs.append(
            BusinessInput(input_key=item.key, label=item.label, is_custom=item.is_custom)
        )

    db.add(business)
    db.flush()

    audit.record(
        db,
        action=AuditAction.BUSINESS_CREATED,
        user_id=user.id,
        business_id=business.id,
        request=request,
        meta={"category": business.category_key, "city": business.city_key},
    )

    # Attempted in the same request, exactly as the assistant path does, and
    # reported rather than raised: the business is valid either way, and the
    # configuration can be regenerated from the profile page. Failing the
    # whole create because a model was unreachable would be worse than
    # landing on a dashboard that says what is missing.
    try:
        config = generate_config(db, business)
        logger.info(
            "config generated on form onboarding: business=%s category=%s version=%s",
            business.id,
            business.category_key,
            config.version,
        )
    except ConfigUnavailableError as exc:
        logger.warning(
            "config not generated on form onboarding: business=%s category=%s reason=%s",
            business.id,
            business.category_key,
            exc,
        )

    return _to_out(business)


@router.get("/me", response_model=BusinessOut)
def read_my_business(db: DbDep, user: CurrentUser) -> BusinessOut:
    business = _owned_business(db, user)
    if business is None:
        raise NotFoundError("No business yet")
    return _to_out(business)


@router.patch("/me", response_model=BusinessOut)
def update_my_business(
    payload: BusinessUpdate, request: Request, db: DbDep, user: CurrentUser
) -> BusinessOut:
    business = _owned_business(db, user)
    if business is None:
        raise NotFoundError("No business yet")

    category = get_category(business.category_key)

    if payload.name is not None:
        business.name = payload.name
    if payload.size is not None:
        business.size = payload.size
    if payload.city_key is not None:
        business.city_key = payload.city_key
    if payload.subcategory_key is not None:
        known = {sub.key for sub in category.subcategories}
        if payload.subcategory_key not in known:
            raise NotFoundError(f"unknown subcategory_key: {payload.subcategory_key}")
        business.subcategory_key = payload.subcategory_key

    if payload.description is not None:
        business.description = payload.description
    if payload.products_services is not None:
        business.products_services = list(payload.products_services)
    if payload.target_customers is not None:
        business.target_customers = list(payload.target_customers)
    if payload.suppliers is not None:
        business.suppliers = list(payload.suppliers)

    if payload.region_keys is not None:
        wanted = {*payload.region_keys, business.city_key}
        business.regions[:] = [BusinessRegion(region_key=key) for key in sorted(wanted)]

    if payload.inputs is not None:
        catalog_inputs = {item.key for item in category.key_inputs}
        unknown = sorted(
            item.key
            for item in payload.inputs
            if not item.is_custom and item.key not in catalog_inputs
        )
        if unknown:
            raise NotFoundError(f"unknown input keys for this category: {unknown}")
        business.inputs[:] = [
            BusinessInput(input_key=item.key, label=item.label, is_custom=item.is_custom)
            for item in payload.inputs
        ]

    db.flush()
    audit.record(
        db,
        action=AuditAction.BUSINESS_UPDATED,
        user_id=user.id,
        business_id=business.id,
        request=request,
        meta={},
    )
    return _to_out(business)
