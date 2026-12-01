"""Validated shapes for the YAML catalog.

These models are the contract between the config files and the rest of the
app. Nothing outside this package parses YAML, and nothing anywhere hardcodes
a category: adding a file to `config/categories/` adds a category.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Mirrors InsightCategory in app.db.models.enums. Declared as a Literal so a
# typo in a config file is a validation error naming the file, not a row that
# silently lands in the wrong tab.
InsightCategoryLiteral = Literal[
    "opportunity",
    "risk",
    "market_trend",
    "regulatory_update",
    "competitor_update",
    "cost_change",
    "industry_intel",
]

KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")

# Keys end up in URLs, database rows and matcher output, so they are
# restricted to something that survives all three without escaping.
Key = Annotated[str, Field(pattern=KEY_PATTERN.pattern, min_length=2, max_length=64)]


class CatalogModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Subcategory(CatalogModel):
    key: Key
    label: str = Field(min_length=1, max_length=120)
    label_ur: str | None = Field(default=None, max_length=120)


class KeyInput(CatalogModel):
    """A commodity or cost line the business cares about."""

    key: Key
    label: str = Field(min_length=1, max_length=120)
    label_ur: str | None = Field(default=None, max_length=120)
    unit: str = Field(min_length=1, max_length=32)
    default_selected: bool = False
    keywords_en: list[str] = Field(default_factory=list)
    keywords_ur: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _needs_at_least_one_keyword(self) -> KeyInput:
        if not self.keywords_en and not self.keywords_ur:
            raise ValueError(f"key input '{self.key}' has no keywords, so it can never match")
        return self


class Entity(CatalogModel):
    """An organisation whose announcements move this market."""

    name: str = Field(min_length=2, max_length=200)
    aliases: list[str] = Field(default_factory=list)
    kind: str = Field(min_length=2, max_length=32)

    # True for bodies that act across the whole economy rather than this
    # industry: the Bureau of Statistics, the Competition Commission, the ECC.
    # They still count towards the score, because their announcements do move
    # these markets, but naming one is not on its own enough to decide an
    # article belongs to this category — otherwise a PBS release about textile
    # exports gets filed under food.
    cross_sector: bool = False

    @property
    def all_names(self) -> list[str]:
        return [self.name, *self.aliases]


class EventType(CatalogModel):
    key: Key
    label: str = Field(min_length=1, max_length=120)
    phrases_en: list[str] = Field(default_factory=list)
    phrases_ur: list[str] = Field(default_factory=list)

    # Which cross-industry business event this industry-specific type is an
    # instance of. `input_price_change` here, `commodity_price_change` in
    # agriculture and `fuel_price_change` in fuel are three names for one
    # thing, and without this field none of them can be filtered on across
    # the archive. Optional in the shape so this file stays readable on its
    # own; `catalog/events.py` requires it, because that is where the
    # taxonomy it points at is loaded.
    taxonomy: Key | None = None

    # Which tab in the product this kind of event belongs on. Declared here
    # rather than mapped in code so that adding a category does not mean
    # editing a lookup table in Python: a supply disruption is a risk and a
    # tender is an opportunity, and the config is where that is stated.
    insight_category: InsightCategoryLiteral = "industry_intel"


class Category(CatalogModel):
    key: Key
    label: str = Field(min_length=1, max_length=120)
    label_ur: str | None = Field(default=None, max_length=120)
    description: str = Field(min_length=1, max_length=600)
    version: int = Field(ge=1)
    subcategories: list[Subcategory] = Field(min_length=1)
    key_inputs: list[KeyInput] = Field(min_length=1)
    #: Which `material_products.category` values belong to this industry.
    #:
    #: Prices are market-wide facts -- a cement rate in Lahore is the same
    #: number for every owner -- so they are collected once and shared. That
    #: is correct for storage and wrong for display: without this mapping
    #: every business is served the whole catalogue, and a freight company
    #: opens "Prices & Costs" to a wall of cement and sariya.
    #:
    #: An industry with no entry here has no price data collected for it yet.
    #: That resolves to an empty, self-explaining section rather than to
    #: somebody else's commodities, which is the honest answer and the one
    #: the UI is built to show.
    price_categories: list[str] = Field(default_factory=list)
    entities: list[Entity] = Field(default_factory=list)
    event_types: list[EventType] = Field(min_length=1)
    keywords_en: list[str] = Field(default_factory=list)
    keywords_ur: list[str] = Field(default_factory=list)

    @field_validator("subcategories", "key_inputs", "event_types")
    @classmethod
    def _keys_are_unique(cls, value: list[Subcategory]) -> list[Subcategory]:
        keys = [item.key for item in value]
        duplicates = {key for key in keys if keys.count(key) > 1}
        if duplicates:
            raise ValueError(f"duplicate keys: {sorted(duplicates)}")
        return value

    @model_validator(mode="after")
    def _needs_category_level_keywords(self) -> Category:
        if not self.keywords_en and not self.keywords_ur:
            raise ValueError(f"category '{self.key}' has no keywords, so it can never match")
        return self

    def input_by_key(self, key: str) -> KeyInput | None:
        return next((item for item in self.key_inputs if item.key == key), None)

    @property
    def default_input_keys(self) -> list[str]:
        return [item.key for item in self.key_inputs if item.default_selected]


class Province(CatalogModel):
    key: Key
    label: str = Field(min_length=1, max_length=120)
    label_ur: str | None = Field(default=None, max_length=120)
    aliases: list[str] = Field(default_factory=list)


class City(CatalogModel):
    key: Key
    label: str = Field(min_length=1, max_length=120)
    label_ur: str | None = Field(default=None, max_length=120)
    province: Key


class Regions(CatalogModel):
    version: int = Field(ge=1)
    provinces: list[Province] = Field(min_length=1)
    cities: list[City] = Field(min_length=1)
    # Phrases that mark a headline as being about somewhere else. See the
    # commentary in regions.yaml for how the test is applied.
    foreign_markers: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _cities_point_at_real_provinces(self) -> Regions:
        known = {province.key for province in self.provinces}
        orphans = sorted({city.key for city in self.cities if city.province not in known})
        if orphans:
            raise ValueError(f"cities reference unknown provinces: {orphans}")
        return self

    @model_validator(mode="after")
    def _foreign_markers_do_not_collide_with_pakistan(self) -> Regions:
        """A marker that is also a Pakistani place would hide domestic news.

        Lahore and Hyderabad exist in more than one country; listing either as
        foreign would silently drop the Pakistani coverage this product is for.
        """
        local = {normalise(province.label) for province in self.provinces}
        local |= {normalise(alias) for province in self.provinces for alias in province.aliases}
        local |= {normalise(city.label) for city in self.cities}
        collisions = sorted({m for m in self.foreign_markers if normalise(m) in local})
        if collisions:
            raise ValueError(
                f"foreign_markers collide with Pakistani places: {collisions}. "
                f"A marker listed here would suppress domestic coverage."
            )
        return self


def normalise(value: str) -> str:
    """Lowercase and collapse whitespace, for comparing catalog labels.

    Deliberately local to this module: it compares config values against each
    other at load time and must not drift with the text pipeline's rules.
    """
    return " ".join(value.split()).strip().lower()
