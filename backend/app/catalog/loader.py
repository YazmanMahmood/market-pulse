"""Reads and validates the YAML catalog, once per process.

A bad config should stop the process at startup rather than produce a feed
that silently matches nothing, so every failure here is fatal and names the
file that caused it.
"""

from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from app.catalog.schemas import Category, Regions

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
CATEGORIES_DIR = CONFIG_DIR / "categories"
REGIONS_FILE = CONFIG_DIR / "regions.yaml"
EVENT_TAXONOMY_FILE = CONFIG_DIR / "event_taxonomy.yaml"


class CatalogError(RuntimeError):
    """Raised when a config file is missing, unreadable or invalid."""


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CatalogError(f"cannot read {path.name}: {exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise CatalogError(f"{path.name} is not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise CatalogError(f"{path.name} must contain a mapping at the top level")
    return data


@lru_cache
def load_categories() -> tuple[Category, ...]:
    """Every category file, ordered by key so the UI order is stable."""
    if not CATEGORIES_DIR.is_dir():
        raise CatalogError(f"category directory not found: {CATEGORIES_DIR}")

    categories: list[Category] = []
    for path in sorted(CATEGORIES_DIR.glob("*.yaml")):
        data = _read_yaml(path)
        try:
            category = Category.model_validate(data)
        except ValidationError as exc:
            raise CatalogError(f"{path.name} is invalid:\n{exc}") from exc
        if category.key != path.stem:
            raise CatalogError(
                f"{path.name} declares key '{category.key}'; file name and key must match"
            )
        categories.append(category)

    if not categories:
        raise CatalogError(f"no category files in {CATEGORIES_DIR}")

    keys = [category.key for category in categories]
    duplicates = {key for key in keys if keys.count(key) > 1}
    if duplicates:
        raise CatalogError(f"duplicate category keys: {sorted(duplicates)}")

    return tuple(sorted(categories, key=lambda category: category.key))


@lru_cache
def load_regions() -> Regions:
    data = _read_yaml(REGIONS_FILE)
    try:
        return Regions.model_validate(data)
    except ValidationError as exc:
        raise CatalogError(f"{REGIONS_FILE.name} is invalid:\n{exc}") from exc


def get_category(key: str) -> Category:
    category = next((item for item in load_categories() if item.key == key), None)
    if category is None:
        raise CatalogError(f"unknown category: {key}")
    return category


def category_keys() -> set[str]:
    return {category.key for category in load_categories()}


def city_keys() -> set[str]:
    return {city.key for city in load_regions().cities}


def region_keys() -> set[str]:
    """Provinces and cities both count as regions a business can cover."""
    regions = load_regions()
    return {province.key for province in regions.provinces} | {city.key for city in regions.cities}


@lru_cache
def catalog_version() -> str:
    """Short digest of every config file.

    Stored on the business row at onboarding, so a later change to a category
    is detectable: the row says which revision of the config produced it.
    """
    digest = hashlib.sha256()
    for path in [REGIONS_FILE, EVENT_TAXONOMY_FILE, *sorted(CATEGORIES_DIR.glob("*.yaml"))]:
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def reload_catalog() -> None:
    """Drop the caches. Used by tests; a running process never calls it."""
    load_categories.cache_clear()
    load_regions.cache_clear()
    catalog_version.cache_clear()

    # Imported here rather than at module scope: both modules read this one,
    # so a top-level import would be a cycle. A test that reloads the
    # categories and leaves a scanner compiled from the old ones behind would
    # be worse than the indirection.
    from app.catalog.events import reload_event_taxonomy
    from app.matching.business_events import reload_business_events

    reload_event_taxonomy()
    reload_business_events()
