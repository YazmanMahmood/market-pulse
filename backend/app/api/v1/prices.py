"""Material and machinery price endpoints.

These are market-wide facts, not per-tenant intelligence: a cement rate in
Lahore is the same number for every owner, so they are collected once and
shared rather than copied per tenant. Nothing here joins through
`InsightMatch`.

Shared storage is not the same as shared display. Every route is scoped to
the caller's industry through the catalog's `price_categories`, because the
alternative -- which is what this module did before -- serves the entire
collected catalogue to everybody, and a freight company opens "Prices &
Costs" to a wall of cement and sariya. An industry with no price collectors
resolves to an empty result. That is the honest answer, and it must never
fall back to "everything": falling back is the bug.

Scoping here is a relevance filter, not a confidentiality boundary -- no
tenant's private data lives in this table. The ownership check still runs on
every route, so a caller with no business gets a 404 rather than the market.

The "latest price" for a product is the newest row in an append-only table.
It is resolved with a correlated max(collected_at) rather than a flag column,
so no write path can leave a stale row marked current.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import InstrumentedAttribute, Session
from sqlalchemy.sql import Select

from app.catalog.loader import get_category
from app.core.deps import CurrentUser, DbDep
from app.core.errors import NotFoundError
from app.db.models import Business
from app.db.models.enums import PriceMovement
from app.db.models.materials import MaterialPrice, MaterialProduct
from app.schemas.prices import (
    BrandComparisonOut,
    CityComparisonOut,
    PriceFacetsOut,
    PriceHistoryOut,
    PriceMovementSummaryOut,
    PriceObservationOut,
    PriceOverviewOut,
    PricePageOut,
    PriceProductOut,
    PriceRowOut,
)

router = APIRouter(prefix="/prices", tags=["prices"])


def allowed_price_categories(db: DbDep, user: CurrentUser) -> list[str]:
    """Which price categories this caller's industry covers.

    Resolved from the catalog, so adding an industry's prices is a YAML
    change rather than a code change. An unmapped industry, or one with no
    collectors yet, yields an empty list -- and an empty list means no rows,
    never all rows.
    """
    business = db.scalar(select(Business).where(Business.owner_user_id == user.id))
    if business is None:
        raise NotFoundError("Complete onboarding before reading prices")
    if business.category_key == "unmapped":
        return []
    try:
        return list(get_category(business.category_key).price_categories)
    except KeyError:
        # The business names an industry the catalog no longer has. Showing
        # nothing is recoverable from the profile page; showing everything
        # would be the original defect wearing a different hat.
        return []


AllowedCategories = Annotated[list[str], Depends(allowed_price_categories)]


def _latest_ids(session: Session) -> Select[uuid.UUID]:
    """Subquery: the newest observation id per product."""
    newest = (
        select(
            MaterialPrice.product_id.label("product_id"),
            func.max(MaterialPrice.collected_at).label("at"),
        )
        .group_by(MaterialPrice.product_id)
        .subquery()
    )
    return select(MaterialPrice.id).join(
        newest,
        (MaterialPrice.product_id == newest.c.product_id)
        & (MaterialPrice.collected_at == newest.c.at),
    )


def _counts(session: Session) -> dict[uuid.UUID, int]:
    rows = session.execute(
        select(MaterialPrice.product_id, func.count()).group_by(MaterialPrice.product_id)
    ).all()
    return {row[0]: row[1] for row in rows}


def _rows(
    session: Session,
    pairs: list[tuple[MaterialProduct, MaterialPrice]],
) -> list[PriceRowOut]:
    counts = _counts(session)
    return [
        PriceRowOut(
            product=PriceProductOut.model_validate(product),
            latest=PriceObservationOut.model_validate(price),
            observation_count=counts.get(product.id, 1),
        )
        for product, price in pairs
    ]


@router.get("", response_model=PricePageOut)
def list_prices(
    allowed: AllowedCategories,
    session: DbDep,
    category: Annotated[str | None, Query()] = None,
    city: Annotated[str | None, Query()] = None,
    brand: Annotated[str | None, Query()] = None,
    source: Annotated[str | None, Query()] = None,
    movement: Annotated[PriceMovement | None, Query()] = None,
    since: Annotated[datetime | None, Query()] = None,
    until: Annotated[datetime | None, Query()] = None,
    search: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PricePageOut:
    """Latest price per product, filtered."""
    stmt = (
        select(MaterialProduct, MaterialPrice)
        .join(MaterialPrice, MaterialPrice.product_id == MaterialProduct.id)
        .where(
            MaterialPrice.id.in_(_latest_ids(session)),
            MaterialProduct.category.in_(allowed),
        )
    )

    # A category outside the caller's industry narrows to nothing rather
    # than widening past the scope, so a hand-edited query string cannot
    # reach another industry's rows.
    if category:
        stmt = stmt.where(MaterialProduct.category == category)
    if city:
        stmt = stmt.where(MaterialProduct.city == city)
    if brand:
        stmt = stmt.where(MaterialProduct.brand == brand)
    if source:
        stmt = stmt.where(MaterialPrice.source_name == source)
    if movement:
        stmt = stmt.where(MaterialPrice.movement == movement)
    if since:
        stmt = stmt.where(MaterialPrice.collected_at >= since)
    if until:
        stmt = stmt.where(MaterialPrice.collected_at <= until)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(MaterialProduct.name.ilike(pattern))

    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    page = session.execute(
        stmt.order_by(MaterialProduct.category, MaterialProduct.name).limit(limit).offset(offset)
    ).all()

    return PricePageOut(
        items=_rows(session, [(row[0], row[1]) for row in page]),
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/overview", response_model=PriceOverviewOut)
def overview(
    allowed: AllowedCategories,
    session: DbDep,
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
) -> PriceOverviewOut:
    """Movement counts plus the biggest movers and the newest readings."""
    latest = _latest_ids(session)
    in_scope = MaterialProduct.category.in_(allowed)

    # Every figure in the summary is counted over the caller's own slice.
    # Counting globally and listing locally would put "73 products tracked"
    # above an empty table, which is worse than either on its own.
    def _counted(movement: PriceMovement) -> int:
        return (
            session.scalar(
                select(func.count())
                .select_from(MaterialPrice)
                .join(MaterialProduct, MaterialProduct.id == MaterialPrice.product_id)
                .where(MaterialPrice.id.in_(latest), MaterialPrice.movement == movement, in_scope)
            )
            or 0
        )

    summary = PriceMovementSummaryOut(
        increased=_counted(PriceMovement.INCREASED),
        decreased=_counted(PriceMovement.DECREASED),
        unchanged=_counted(PriceMovement.UNCHANGED),
        new_record=_counted(PriceMovement.NEW_RECORD),
        products=session.scalar(select(func.count()).select_from(MaterialProduct).where(in_scope))
        or 0,
        observations=session.scalar(
            select(func.count())
            .select_from(MaterialPrice)
            .join(MaterialProduct, MaterialProduct.id == MaterialPrice.product_id)
            .where(in_scope)
        )
        or 0,
        last_collected_at=session.scalar(
            select(func.max(MaterialPrice.collected_at))
            .select_from(MaterialPrice)
            .join(MaterialProduct, MaterialProduct.id == MaterialPrice.product_id)
            .where(in_scope)
        ),
    )

    def _movers(descending: bool) -> list[PriceRowOut]:
        order = (
            MaterialPrice.percent_change.desc()
            if descending
            else MaterialPrice.percent_change.asc()
        )
        rows = session.execute(
            select(MaterialProduct, MaterialPrice)
            .join(MaterialPrice, MaterialPrice.product_id == MaterialProduct.id)
            .where(
                MaterialPrice.id.in_(latest),
                MaterialPrice.percent_change.is_not(None),
                MaterialPrice.movement
                == (PriceMovement.INCREASED if descending else PriceMovement.DECREASED),
                in_scope,
            )
            .order_by(order)
            .limit(limit)
        ).all()
        return _rows(session, [(row[0], row[1]) for row in rows])

    recent = session.execute(
        select(MaterialProduct, MaterialPrice)
        .join(MaterialPrice, MaterialPrice.product_id == MaterialProduct.id)
        .where(MaterialPrice.id.in_(latest), in_scope)
        .order_by(MaterialPrice.collected_at.desc())
        .limit(limit)
    ).all()

    return PriceOverviewOut(
        summary=summary,
        top_increases=_movers(True),
        top_decreases=_movers(False),
        recently_updated=_rows(session, [(row[0], row[1]) for row in recent]),
    )


@router.get("/facets", response_model=PriceFacetsOut)
def facets(allowed: AllowedCategories, session: DbDep) -> PriceFacetsOut:
    """Filter options, derived from what this industry has stored.

    Scoped like everything else: offering "cement" to a freight company
    would be a filter that returns nothing, which reads as a broken filter
    rather than as an empty industry.
    """
    in_scope = MaterialProduct.category.in_(allowed)

    def _distinct(column: InstrumentedAttribute[str | None]) -> list[str]:
        rows = session.execute(
            select(column).select_from(MaterialProduct).where(in_scope).distinct().order_by(column)
        ).scalars()
        return [value for value in rows if value]

    sources = session.execute(
        select(MaterialPrice.source_name)
        .join(MaterialProduct, MaterialProduct.id == MaterialPrice.product_id)
        .where(in_scope)
        .distinct()
        .order_by(MaterialPrice.source_name)
    ).scalars()

    return PriceFacetsOut(
        categories=_distinct(MaterialProduct.category),
        cities=_distinct(MaterialProduct.city),
        brands=_distinct(MaterialProduct.brand),
        sources=[value for value in sources if value],
    )


@router.get("/compare/brands", response_model=BrandComparisonOut)
def compare_brands(
    allowed: AllowedCategories,
    session: DbDep,
    category: Annotated[str, Query(min_length=2, max_length=48)],
    unit: Annotated[str | None, Query(max_length=64)] = None,
) -> BrandComparisonOut:
    """Brands quoted for one category, cheapest first.

    Constrained to a single unit, because comparing a per-kg rate with a
    per-tonne rate would rank them nonsensically. When no unit is given the
    most commonly quoted one for that category is used.
    """
    # Asking about a category outside the caller's industry is a 404, not an
    # empty comparison: the category genuinely does not exist for them, and
    # saying so is what stops the parameter being used to read across.
    if category not in allowed:
        raise NotFoundError(f"no prices stored for category {category!r}")

    resolved = unit
    if resolved is None:
        row = session.execute(
            select(MaterialProduct.unit, func.count().label("n"))
            .where(MaterialProduct.category == category)
            .group_by(MaterialProduct.unit)
            .order_by(func.count().desc())
            .limit(1)
        ).first()
        if row is None:
            raise NotFoundError(f"no prices stored for category {category!r}")
        resolved = row[0]

    rows = session.execute(
        select(MaterialProduct, MaterialPrice)
        .join(MaterialPrice, MaterialPrice.product_id == MaterialProduct.id)
        .where(
            MaterialPrice.id.in_(_latest_ids(session)),
            MaterialProduct.category == category,
            MaterialProduct.unit == resolved,
        )
        .order_by(MaterialPrice.price.asc())
    ).all()

    return BrandComparisonOut(
        category=category,
        unit=resolved,
        rows=_rows(session, [(row[0], row[1]) for row in rows]),
    )


@router.get("/compare/cities", response_model=list[CityComparisonOut])
def compare_cities(
    allowed: AllowedCategories,
    session: DbDep,
    category: Annotated[str, Query(min_length=2, max_length=48)],
) -> list[CityComparisonOut]:
    """The same category priced in each city that has a quote."""
    if category not in allowed:
        raise NotFoundError(f"no prices stored for category {category!r}")

    rows = session.execute(
        select(MaterialProduct, MaterialPrice)
        .join(MaterialPrice, MaterialPrice.product_id == MaterialProduct.id)
        .where(
            MaterialPrice.id.in_(_latest_ids(session)),
            MaterialProduct.category == category,
        )
        .order_by(MaterialProduct.city, MaterialPrice.price)
    ).all()

    return [
        CityComparisonOut(
            city=product.city,
            product_name=product.name,
            unit=product.unit,
            price=float(price.price),
            source_name=price.source_name,
            collected_at=price.collected_at,
        )
        for product, price in rows
    ]


@router.get("/{product_id}/history", response_model=PriceHistoryOut)
def history(allowed: AllowedCategories, session: DbDep, product_id: uuid.UUID) -> PriceHistoryOut:
    """Every stored observation for one product, oldest first."""
    product = session.get(MaterialProduct, product_id)
    if product is None:
        raise NotFoundError("product not found")
    # Same 404 for "no such product" and "not in your industry". A distinct
    # error would confirm which ids exist, and the id is the only thing a
    # caller needs to guess.
    if product.category not in allowed:
        raise NotFoundError("product not found")

    observations = list(
        session.execute(
            select(MaterialPrice)
            .where(MaterialPrice.product_id == product_id)
            .order_by(MaterialPrice.collected_at)
        ).scalars()
    )
    return PriceHistoryOut(
        product=PriceProductOut.model_validate(product),
        observations=[PriceObservationOut.model_validate(row) for row in observations],
    )
