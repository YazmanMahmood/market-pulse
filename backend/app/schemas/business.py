"""Onboarding request and response shapes.

Every config-driven key is checked against the catalog here rather than in
the endpoint, so an unknown category or city is a 422 with a field name
instead of a row the matcher will never match.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Self

from pydantic import Field, model_validator

from app.catalog.loader import category_keys, city_keys, get_category, region_keys
from app.db.models.enums import BusinessSize
from app.schemas.common import ApiModel

MAX_REGIONS = 20
MAX_INPUTS = 25


class BusinessInputIn(ApiModel):
    key: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=120)
    is_custom: bool = False


# Free-text profile. Optional everywhere: a business that skips it still
# works, it just gives the analyst less to reason with.
MAX_LIST = 20
MAX_ITEM = 120


class BusinessCreate(ApiModel):
    name: str = Field(min_length=2, max_length=200)
    category_key: str = Field(min_length=2, max_length=64)
    subcategory_key: str | None = Field(default=None, max_length=64)
    city_key: str = Field(min_length=2, max_length=64)
    region_keys: list[str] = Field(default_factory=list, max_length=MAX_REGIONS)
    inputs: list[BusinessInputIn] = Field(default_factory=list, max_length=MAX_INPUTS)
    size: BusinessSize

    # What the owner says about themselves. The catalog keys say which
    # industry a business is in; these say what it actually does, which is
    # what the impact analyst needs to tell a cement supplier apart from a
    # builder in the same category.
    description: str | None = Field(default=None, max_length=2000)
    products_services: list[str] = Field(default_factory=list, max_length=MAX_LIST)
    target_customers: list[str] = Field(default_factory=list, max_length=MAX_LIST)
    suppliers: list[str] = Field(default_factory=list, max_length=MAX_LIST)

    @model_validator(mode="after")
    def _keys_exist_in_the_catalog(self) -> Self:
        if self.category_key not in category_keys():
            raise ValueError(f"unknown category_key: {self.category_key}")
        if self.city_key not in city_keys():
            raise ValueError(f"unknown city_key: {self.city_key}")

        category = get_category(self.category_key)
        if self.subcategory_key is not None:
            known = {sub.key for sub in category.subcategories}
            if self.subcategory_key not in known:
                raise ValueError(f"unknown subcategory_key: {self.subcategory_key}")

        unknown_regions = sorted(set(self.region_keys) - region_keys())
        if unknown_regions:
            raise ValueError(f"unknown region_keys: {unknown_regions}")

        # A non-custom input must exist in the category config, or nothing
        # downstream can attach keywords to it.
        catalog_inputs = {item.key for item in category.key_inputs}
        invalid = sorted(
            item.key
            for item in self.inputs
            if not item.is_custom and item.key not in catalog_inputs
        )
        if invalid:
            raise ValueError(f"unknown input keys for this category: {invalid}")

        keys = [item.key for item in self.inputs]
        duplicates = sorted({key for key in keys if keys.count(key) > 1})
        if duplicates:
            raise ValueError(f"duplicate input keys: {duplicates}")
        return self


class BusinessUpdate(ApiModel):
    """Partial edit. Only the fields present are changed."""

    name: str | None = Field(default=None, min_length=2, max_length=200)
    subcategory_key: str | None = Field(default=None, max_length=64)
    city_key: str | None = Field(default=None, max_length=64)
    region_keys: list[str] | None = Field(default=None, max_length=MAX_REGIONS)
    inputs: list[BusinessInputIn] | None = Field(default=None, max_length=MAX_INPUTS)
    size: BusinessSize | None = None

    description: str | None = Field(default=None, max_length=2000)
    products_services: list[str] | None = Field(default=None, max_length=MAX_LIST)
    target_customers: list[str] | None = Field(default=None, max_length=MAX_LIST)
    suppliers: list[str] | None = Field(default=None, max_length=MAX_LIST)

    @model_validator(mode="after")
    def _keys_exist_in_the_catalog(self) -> Self:
        if self.city_key is not None and self.city_key not in city_keys():
            raise ValueError(f"unknown city_key: {self.city_key}")
        if self.region_keys is not None:
            unknown = sorted(set(self.region_keys) - region_keys())
            if unknown:
                raise ValueError(f"unknown region_keys: {unknown}")
        return self


class BusinessInputOut(ApiModel):
    key: str
    label: str
    is_custom: bool


class BusinessOut(ApiModel):
    id: uuid.UUID
    name: str
    category_key: str
    subcategory_key: str | None
    city_key: str
    size: BusinessSize
    region_keys: list[str]
    inputs: list[BusinessInputOut]
    description: str | None = None
    products_services: list[str] = Field(default_factory=list)
    target_customers: list[str] = Field(default_factory=list)
    suppliers: list[str] = Field(default_factory=list)
    onboarding_completed: bool
    config_version: str | None
    created_at: datetime
