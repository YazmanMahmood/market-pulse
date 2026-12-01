"""Response shapes for the config catalog.

Deliberately not the catalog models themselves: the YAML carries matcher
internals (keyword lists, entity aliases) that the browser has no use for and
that would hand a scraper-evader the exact match rules.
"""

from __future__ import annotations

from app.schemas.common import ApiModel


class SubcategoryOut(ApiModel):
    key: str
    label: str
    label_ur: str | None


class KeyInputOut(ApiModel):
    key: str
    label: str
    label_ur: str | None
    unit: str
    default_selected: bool
    # How many phrases the matcher will look for. A count is safe to publish;
    # the phrases themselves are not.
    keyword_count: int


class EventTypeOut(ApiModel):
    key: str
    label: str
    phrase_count: int
    #: Which cross-industry business event this is an instance of, so a
    #: client can offer the industry's own wording and still filter on the
    #: axis that crosses industries.
    taxonomy: str | None = None


class BusinessEventGroupOut(ApiModel):
    key: str
    label: str
    label_ur: str | None


class BusinessEventTypeOut(ApiModel):
    """One entry in the cross-industry business-event taxonomy.

    The description is published, unlike the category keyword lists, because
    it is what tells a reader *which* filter to pick, and it says what the
    type excludes as well as what it covers. The phrases stay behind a count
    for the same reason they do everywhere else.
    """

    key: str
    label: str
    label_ur: str | None
    group: str
    polarity: str
    insight_category: str
    description: str
    phrase_count: int


class EventTaxonomyOut(ApiModel):
    version: int
    groups: list[BusinessEventGroupOut]
    types: list[BusinessEventTypeOut]


class CategoryOut(ApiModel):
    key: str
    label: str
    label_ur: str | None
    description: str
    subcategories: list[SubcategoryOut]
    key_inputs: list[KeyInputOut]
    event_types: list[EventTypeOut]
    # Counts, not contents: enough to show coverage without publishing the
    # matching rules.
    entity_count: int
    keyword_count: int


class ProvinceOut(ApiModel):
    key: str
    label: str
    label_ur: str | None


class CityOut(ApiModel):
    key: str
    label: str
    label_ur: str | None
    province: str


class RegionsOut(ApiModel):
    provinces: list[ProvinceOut]
    cities: list[CityOut]


class CatalogOut(ApiModel):
    version: str
    categories: list[CategoryOut]
    regions: RegionsOut
    event_taxonomy: EventTaxonomyOut
