"""The category and region catalog the onboarding form is built from.

Public and unauthenticated on purpose: the signup page needs it before a
session exists, and it contains nothing user-specific.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.catalog.loader import catalog_version, load_categories, load_regions
from app.catalog.schemas import Category
from app.schemas.catalog import (
    CatalogOut,
    CategoryOut,
    CityOut,
    EventTypeOut,
    KeyInputOut,
    ProvinceOut,
    RegionsOut,
    SubcategoryOut,
)

router = APIRouter(prefix="/catalog", tags=["catalog"])


def _to_out(category: Category) -> CategoryOut:
    keyword_count = (
        len(category.keywords_en)
        + len(category.keywords_ur)
        + sum(len(item.keywords_en) + len(item.keywords_ur) for item in category.key_inputs)
        + sum(len(item.phrases_en) + len(item.phrases_ur) for item in category.event_types)
    )
    return CategoryOut(
        key=category.key,
        label=category.label,
        label_ur=category.label_ur,
        description=category.description,
        subcategories=[SubcategoryOut.model_validate(sub) for sub in category.subcategories],
        key_inputs=[
            KeyInputOut(
                key=item.key,
                label=item.label,
                label_ur=item.label_ur,
                unit=item.unit,
                default_selected=item.default_selected,
                keyword_count=len(item.keywords_en) + len(item.keywords_ur),
            )
            for item in category.key_inputs
        ],
        event_types=[
            EventTypeOut(
                key=item.key,
                label=item.label,
                phrase_count=len(item.phrases_en) + len(item.phrases_ur),
            )
            for item in category.event_types
        ],
        entity_count=len(category.entities),
        keyword_count=keyword_count,
    )


@router.get("", response_model=CatalogOut)
def get_catalog() -> CatalogOut:
    regions = load_regions()
    return CatalogOut(
        version=catalog_version(),
        categories=[_to_out(category) for category in load_categories()],
        regions=RegionsOut(
            provinces=[ProvinceOut.model_validate(p) for p in regions.provinces],
            cities=[CityOut.model_validate(c) for c in regions.cities],
        ),
    )
