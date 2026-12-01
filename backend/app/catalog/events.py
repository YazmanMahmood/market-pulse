"""The business-event taxonomy: validated shapes and loader.

The second classification axis. `schemas.Category` says which industry a
story belongs to; this says what kind of thing happened, across industries.
See the header of `config/event_taxonomy.yaml` for why the two are separate
and what is allowed into this one.

Nothing outside `app.catalog` parses the YAML, and a malformed file stops the
process at startup rather than producing a filter that silently matches
nothing. Two cross-file rules are enforced here, because both failures are
invisible at runtime:

* every category event-type must point at a taxonomy key that exists, so the
  per-industry vocabulary and the cross-industry axis cannot drift apart;
* every taxonomy type must declare at least one phrase, so a type can always
  be reached by the scanner rather than existing only as an empty filter.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.catalog.loader import CONFIG_DIR, CatalogError, _read_yaml, load_categories
from app.catalog.schemas import KEY_PATTERN, InsightCategoryLiteral

TAXONOMY_FILE = CONFIG_DIR / "event_taxonomy.yaml"

Key = Annotated[str, Field(pattern=KEY_PATTERN.pattern, min_length=2, max_length=64)]

#: The direction a *type* carries by definition — never a reading of one
#: article. `mixed` means the direction depends on which side of the market
#: the reader sits on: a support price is income to a grower and a cost to a
#: mill, so the type cannot decide it and the reader's profile must.
Polarity = Literal["positive", "negative", "neutral", "mixed"]


class TaxonomyModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EventGroup(TaxonomyModel):
    """A heading the UI groups types under. Presentation only."""

    key: Key
    label: str = Field(min_length=2, max_length=120)
    label_ur: str | None = Field(default=None, max_length=120)


class BusinessEventType(TaxonomyModel):
    """One kind of thing that can happen to a business."""

    key: Key
    label: str = Field(min_length=2, max_length=120)
    label_ur: str | None = Field(default=None, max_length=120)
    group: Key
    polarity: Polarity = "mixed"
    insight_category: InsightCategoryLiteral = "industry_intel"
    description: str = Field(min_length=20, max_length=800)
    phrases_en: list[str] = Field(default_factory=list)
    phrases_ur: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _must_be_detectable(self) -> BusinessEventType:
        # A type with no phrases is a filter that is always empty, which
        # reads to a user as "this never happens" rather than as "we cannot
        # see it". The file header says so; this makes it true.
        if not self.phrases_en and not self.phrases_ur:
            raise ValueError(f"event type '{self.key}' has no phrases, so it can never be detected")
        return self

    @property
    def all_phrases(self) -> list[str]:
        return [*self.phrases_en, *self.phrases_ur]


class EventTaxonomy(TaxonomyModel):
    version: int = Field(ge=1)
    groups: list[EventGroup] = Field(min_length=1)
    types: list[BusinessEventType] = Field(min_length=1)

    @model_validator(mode="after")
    def _keys_are_unique_and_grouped(self) -> EventTaxonomy:
        group_keys = [group.key for group in self.groups]
        duplicate_groups = sorted({key for key in group_keys if group_keys.count(key) > 1})
        if duplicate_groups:
            raise ValueError(f"duplicate group keys: {duplicate_groups}")

        type_keys = [item.key for item in self.types]
        duplicates = sorted({key for key in type_keys if type_keys.count(key) > 1})
        if duplicates:
            raise ValueError(f"duplicate event type keys: {duplicates}")

        known = set(group_keys)
        orphans = sorted({item.key for item in self.types if item.group not in known})
        if orphans:
            raise ValueError(f"event types in an undeclared group: {orphans}")
        return self


@lru_cache
def load_event_taxonomy() -> EventTaxonomy:
    data = _read_yaml(TAXONOMY_FILE)
    try:
        taxonomy = EventTaxonomy.model_validate(data)
    except ValidationError as exc:
        raise CatalogError(f"{TAXONOMY_FILE.name} is invalid:\n{exc}") from exc

    known = {item.key for item in taxonomy.types}
    # The cross-file rule. A category event-type whose `taxonomy:` points at
    # nothing would classify under the industry axis and vanish from every
    # cross-industry filter -- a hole that no single file is wrong enough to
    # reveal on its own.
    for category in load_categories():
        for event_type in category.event_types:
            if event_type.taxonomy is None:
                raise CatalogError(
                    f"{category.key}.yaml: event type '{event_type.key}' declares no "
                    f"`taxonomy:` key; every industry event type must map onto "
                    f"{TAXONOMY_FILE.name}"
                )
            if event_type.taxonomy not in known:
                raise CatalogError(
                    f"{category.key}.yaml: event type '{event_type.key}' maps to unknown "
                    f"business event '{event_type.taxonomy}'"
                )
    return taxonomy


def event_types() -> tuple[BusinessEventType, ...]:
    return tuple(load_event_taxonomy().types)


def event_type_keys() -> set[str]:
    return {item.key for item in load_event_taxonomy().types}


def get_event_type(key: str) -> BusinessEventType:
    found = next((item for item in load_event_taxonomy().types if item.key == key), None)
    if found is None:
        raise CatalogError(f"unknown business event type: {key}")
    return found


def event_type_label(key: str | None) -> str | None:
    """The display label, or the key itself if it is not in the taxonomy.

    Never raises: a stored row may carry a key from a taxonomy version that
    has since been edited, and a feed that 500s because a label is missing is
    worse than one that shows the raw key.
    """
    if not key:
        return None
    found = next((item for item in load_event_taxonomy().types if item.key == key), None)
    return found.label if found is not None else key


def reload_event_taxonomy() -> None:
    """Drop the cache. Used by tests; a running process never calls it."""
    load_event_taxonomy.cache_clear()
