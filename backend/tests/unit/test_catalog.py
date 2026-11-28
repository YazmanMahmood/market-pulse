"""The shipped config files must load, validate and stay internally consistent.

These run against the real `config/` directory rather than fixtures: the point
is to catch a broken category file before it reaches a running process.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.catalog.loader import (
    CatalogError,
    catalog_version,
    category_keys,
    city_keys,
    get_category,
    load_categories,
    load_regions,
    region_keys,
)
from app.catalog.schemas import Category, KeyInput

# Derived from the directory rather than frozen as a literal. The product is
# industry-agnostic and adding an industry is a config change, so a hardcoded
# list here would turn every new YAML file into a failing test -- the opposite
# of what this suite should be protecting.
SHIPPED_DIR = Path(__file__).resolve().parents[2] / "config" / "categories"
EXPECTED_CATEGORIES = {path.stem for path in SHIPPED_DIR.glob("*.yaml")}


def test_every_shipped_category_loads() -> None:
    """Every YAML in the directory parses, and nothing else is registered."""
    assert EXPECTED_CATEGORIES, "no category files found"
    assert category_keys() == EXPECTED_CATEGORIES


def test_the_platform_is_not_single_industry() -> None:
    """A regression guard on the direction of the product, not a count."""
    assert len(EXPECTED_CATEGORIES) >= 4
    assert "construction" in EXPECTED_CATEGORIES


def test_categories_are_returned_in_a_stable_order() -> None:
    keys = [category.key for category in load_categories()]
    assert keys == sorted(keys)


@pytest.mark.parametrize("key", sorted(EXPECTED_CATEGORIES))
def test_category_has_usable_content(key: str) -> None:
    category = get_category(key)
    assert category.subcategories, "a category with no subcategories cannot be onboarded"
    assert category.key_inputs
    assert category.event_types
    assert category.entities


@pytest.mark.parametrize("key", sorted(EXPECTED_CATEGORIES))
def test_category_has_at_least_one_default_input(key: str) -> None:
    # An empty default means the onboarding form starts blank and a careless
    # signup produces a business that matches nothing.
    assert get_category(key).default_input_keys


@pytest.mark.parametrize("key", sorted(EXPECTED_CATEGORIES))
def test_category_carries_urdu_terms(key: str) -> None:
    # Two of the eight sources publish in Urdu; a category with no Urdu
    # keywords silently ignores them.
    category = get_category(key)
    assert category.keywords_ur, f"{key} has no Urdu category keywords"
    assert any(item.keywords_ur for item in category.key_inputs)


def test_unknown_category_raises() -> None:
    with pytest.raises(CatalogError, match="unknown category"):
        get_category("nonexistent")


def test_regions_load_and_cities_belong_to_provinces() -> None:
    regions = load_regions()
    province_keys = {province.key for province in regions.provinces}
    assert all(city.province in province_keys for city in regions.cities)


def test_region_keys_cover_both_provinces_and_cities() -> None:
    regions = load_regions()
    assert region_keys() >= city_keys()
    assert len(region_keys()) == len(regions.provinces) + len(regions.cities)


def test_catalog_version_is_stable_and_short() -> None:
    assert catalog_version() == catalog_version()
    assert len(catalog_version()) == 12


def test_key_input_without_keywords_is_rejected() -> None:
    with pytest.raises(ValueError, match="no keywords"):
        KeyInput(key="ghost", label="Ghost", unit="PKR", keywords_en=[], keywords_ur=[])


def test_category_rejects_duplicate_input_keys() -> None:
    base = get_category("fuel").model_dump()
    base["key_inputs"] = [base["key_inputs"][0], base["key_inputs"][0]]
    with pytest.raises(ValueError, match="duplicate keys"):
        Category.model_validate(base)


def test_category_key_must_be_a_safe_identifier() -> None:
    base = get_category("fuel").model_dump()
    base["key"] = "Fuel Category!"
    with pytest.raises(ValueError, match="key"):
        Category.model_validate(base)


def test_catalog_models_reject_unknown_fields() -> None:
    base = get_category("food").model_dump()
    base["surprise"] = True
    with pytest.raises(ValueError, match="surprise"):
        Category.model_validate(base)


def test_enum_columns_store_values_not_member_names() -> None:
    """A `StrEnum` column must persist "small", never "SMALL".

    SQLAlchemy stores member names by default, which would diverge from the
    lowercase keys used in the API, the config files and every CHECK
    constraint. `str_enum` overrides that; this proves it stayed overridden.
    """
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.schema import CreateTable

    from app.db.models import Base

    ddl = str(CreateTable(Base.metadata.tables["insights"]).compile(dialect=postgresql.dialect()))
    assert "'opportunity'" in ddl
    assert "'OPPORTUNITY'" not in ddl


def test_every_enum_column_has_a_check_constraint() -> None:
    # Without create_constraint the column is a bare VARCHAR that accepts
    # anything a migration or manual query cares to write.
    from sqlalchemy import Enum as SAEnum

    from app.db.models import Base

    unconstrained = [
        f"{table.name}.{column.name}"
        for table in Base.metadata.tables.values()
        for column in table.columns
        if isinstance(column.type, SAEnum) and not column.type.create_constraint
    ]
    assert not unconstrained, f"enum columns without a CHECK: {unconstrained}"
