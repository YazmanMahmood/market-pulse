"""A monitoring configuration built from the catalog, with no model involved.

`generate_config` asks Groq what a particular business should watch. That call
can fail -- the key is absent, the endpoint is down, the reply does not
validate twice in a row -- and before this module existed the answer to that
failure was *no configuration at all*. A business that onboarded during an
outage was monitored by nothing: the pipeline had no category keys to query,
no region keys to scope by and no search terms to match on, and the dashboard
had nothing to show but an error.

That is the wrong trade. The catalog already states, per industry, which cost
inputs move it, which bodies announce things that matter to it, which event
types are risks and which are opportunities, and which keywords identify it.
That is a weaker configuration than a good model call -- it is generic to the
industry where the model's is specific to the business -- but it is a real
one, and it is derived from data rather than invented.

So: every business gets a configuration. A model-written one where possible,
this one otherwise, and `IntelligenceConfig.producer` records which, so the
UI can offer to regenerate and nothing downstream has to guess.

What this does *not* do is fabricate specifics. It names only things the
catalog or the owner's own profile already states; where a model would say
"watch cement because they pour their own slabs", this says "watch cement
because it is a tracked cost input for construction" -- true, checkable, and
honest about being generic.
"""

from __future__ import annotations

import logging
from typing import Any

from app.catalog.loader import CatalogError, category_keys, get_category, region_keys
from app.catalog.schemas import Category
from app.db.models.ai import BusinessProfile
from app.db.models.business import Business
from app.intelligence.profile import profile_as_dict

logger = logging.getLogger(__name__)

PRODUCER = "catalog-fallback-1"

# Deliberately slower than the model's usual suggestion. A generic
# configuration matches more loosely, so running it more often mostly costs
# the owner noise; the model-written replacement can ask for more.
FALLBACK_FREQUENCY_HOURS = 24

# Mirrors the ceilings on `IntelligencePlan`. Imported from there would close
# an import cycle (config.py imports this module), and they are validated
# against that model in any case.
_LIST_MAX = 15
_SHORT_LIST_MAX = 10
_SEARCH_TERMS_MAX = 30

#: Catalog `insight_category` values that belong under `threats`, and under
#: `opportunities`. An event type carries its own classification in the YAML,
#: which is exactly the question this needs answered, so it is read rather
#: than re-decided here.
_THREAT_CATEGORIES = frozenset({"risk", "cost_change"})
_OPPORTUNITY_CATEGORIES = frozenset({"opportunity"})
_REGULATORY_CATEGORIES = frozenset({"regulatory_update"})
_TREND_CATEGORIES = frozenset({"market_trend"})

#: Catalog entity kinds that are bodies whose announcements we track, versus
#: kinds that are market participants.
_DEPARTMENT_KINDS = frozenset({"government", "regulator", "programme"})
_COMPETITOR_KINDS = frozenset({"company"})


def _clean(value: Any) -> str:
    return " ".join(str(value).split()).strip()


def _watched(name: str, reason: str) -> dict[str, str] | None:
    """One `{name, reason}` entry, or None if it cannot satisfy the schema.

    `IntelligencePlan` requires a name of 2-200 characters and a reason of
    5-400. A catalog label that falls outside that is dropped rather than
    padded: a truncated half-name in someone's configuration is worse than a
    slightly shorter list.
    """
    name = _clean(name)[:200]
    reason = _clean(reason)[:400]
    if len(name) < 2 or len(reason) < 5:
        return None
    return {"name": name, "reason": reason}


def _dedup(items: list[dict[str, str]], limit: int) -> list[dict[str, str]]:
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for item in items:
        key = item["name"].casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
        if len(out) >= limit:
            break
    return out


def _dedup_strings(values: list[str], limit: int, *, min_length: int = 2) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in values:
        value = _clean(raw)[:200]
        if len(value) < min_length:
            continue
        key = value.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(value)
        if len(out) >= limit:
            break
    return out


def _owner_stated(business: Business, profile: BusinessProfile | None) -> dict[str, list[str]]:
    """What the owner said about themselves, as plain string lists.

    The business row always carries some of this; a completed profile carries
    more. Nothing here is inferred -- these are the owner's own words, and
    they are the only thing that makes a fallback configuration specific to
    anyone.
    """
    stated: dict[str, list[str]] = {
        "products_services": [str(v) for v in (business.products_services or [])],
        "suppliers": [str(v) for v in (business.suppliers or [])],
        "target_customers": [str(v) for v in (business.target_customers or [])],
        "competitors": [],
        "major_expenses": [],
        "risks": [],
        "market_dependencies": [],
    }
    if profile is None:
        return stated

    data = profile_as_dict(profile, include_revenue=False)
    for field in (
        "products_services",
        "suppliers",
        "competitors",
        "major_expenses",
        "risks",
        "market_dependencies",
    ):
        value = data.get(field)
        if isinstance(value, list):
            stated[field] = [str(item) for item in value]
    return stated


def _commodities(
    business: Business, category: Category | None, stated: dict[str, list[str]]
) -> list[dict[str, str]]:
    """Cost inputs to watch: the owner's selections first, then the catalog's.

    The inputs the owner ticked during onboarding are the closest thing to a
    personal answer available without a model, so they lead. The category's
    remaining defaults follow, because an unticked input is still an input to
    that industry and a generic configuration is allowed to be generic.
    """
    items: list[dict[str, str]] = []

    for chosen in business.inputs:
        entry = _watched(
            chosen.label or chosen.input_key,
            (
                "Selected during onboarding as a cost input for this business."
                if not chosen.is_custom
                else "Named by the owner as one of their own cost inputs."
            ),
        )
        if entry:
            items.append(entry)

    for expense in stated["major_expenses"]:
        entry = _watched(expense, "Named by the owner as a major operating expense.")
        if entry:
            items.append(entry)

    if category is not None:
        for key_input in category.key_inputs:
            entry = _watched(
                key_input.label,
                f"Tracked cost input for the {category.label} industry "
                f"(priced in {key_input.unit}).",
            )
            if entry:
                items.append(entry)

    return _dedup(items, _LIST_MAX)


def _entities(
    category: Category | None, kinds: frozenset[str], reason: str
) -> list[dict[str, str]]:
    if category is None:
        return []
    items = []
    for entity in category.entities:
        if entity.kind not in kinds:
            continue
        entry = _watched(entity.name, reason.format(label=category.label, kind=entity.kind))
        if entry:
            items.append(entry)
    return items


def _event_types(category: Category | None, wanted: frozenset[str]) -> list[dict[str, str]]:
    if category is None:
        return []
    items = []
    for event in category.event_types:
        if event.insight_category not in wanted:
            continue
        entry = _watched(
            event.label,
            f"Event type the {category.label} catalog classifies as "
            f"'{event.insight_category.replace('_', ' ')}'.",
        )
        if entry:
            items.append(entry)
    return items


def _search_terms(
    business: Business, category: Category | None, stated: dict[str, list[str]]
) -> list[str]:
    """Strings the keyword matcher can actually look for.

    Order matters: the owner's own words first, then the catalog's, because
    the list is truncated and the specific terms are the ones worth keeping.
    """
    terms: list[str] = [business.name]
    terms.extend(stated["products_services"])
    terms.extend(stated["competitors"])
    terms.extend(stated["major_expenses"])
    terms.extend(stated["market_dependencies"])

    if category is not None:
        terms.extend(category.keywords_en)
        terms.extend(item.label for item in category.key_inputs)
        terms.extend(sub.label for sub in category.subcategories)

    return _dedup_strings(terms, _SEARCH_TERMS_MAX)


def _summary(business: Business, category: Category | None) -> str:
    """Why this configuration looks the way it does, in the owner's terms.

    The schema requires at least twenty characters, and the honest content is
    longer than that anyway: this has to say that it is a stand-in, or the
    owner has no way to tell a generic configuration from a considered one.
    """
    industry = category.label if category is not None else business.category_key
    where = ", ".join(
        sorted({business.city_key, *(region.region_key for region in business.regions)})
    )
    return _clean(
        f"Baseline monitoring for {business.name}, a {industry} business operating in "
        f"{where or 'Pakistan'}. Built from the platform's {industry} catalog and the "
        "details given at onboarding, because an AI-written configuration was not "
        "available. It watches this industry's tracked cost inputs, the bodies that "
        "regulate it and the event types it is exposed to. Regenerate it from the "
        "profile page for a configuration written around this business specifically."
    )[:1200]


def build_fallback_payload(
    business: Business, profile: BusinessProfile | None = None
) -> dict[str, Any]:
    """The `IntelligencePlan` document for `business`, derived from the catalog.

    Returned as a plain dict and validated by the caller against
    `IntelligencePlan`, so this module cannot produce a document the model
    path would have rejected.
    """
    try:
        category: Category | None = get_category(business.category_key)
    except (CatalogError, KeyError, LookupError, ValueError):
        # An unmapped business -- onboarding could not place it in the
        # catalog. It still gets a configuration, built from what it told us.
        category = None

    stated = _owner_stated(business, profile)

    known_regions = region_keys()
    regions = [
        key
        for key in (
            business.city_key,
            *(region.region_key for region in business.regions),
        )
        if key in known_regions
    ]
    catalog_regions = _dedup_strings(regions, _SHORT_LIST_MAX)

    categories = [business.category_key] if business.category_key in category_keys() else []

    return {
        "summary": _summary(business, category),
        "industry_categories": _dedup_strings(
            [category.label] if category is not None else [], _SHORT_LIST_MAX
        ),
        "catalog_category_keys": categories,
        "commodities": _commodities(business, category, stated),
        "competitors": _dedup(
            [
                *[
                    entry
                    for name in stated["competitors"]
                    if (entry := _watched(name, "Named by the owner as a competitor."))
                ],
                *_entities(
                    category,
                    _COMPETITOR_KINDS,
                    "Listed in the {label} catalog as a market participant.",
                ),
            ],
            _LIST_MAX,
        ),
        "government_departments": _dedup(
            _entities(
                category,
                _DEPARTMENT_KINDS,
                "Body whose announcements the {label} catalog tracks.",
            ),
            _LIST_MAX,
        ),
        # Left empty on purpose. Which publishers to read is a property of the
        # source registry, not of one business, and naming them here would
        # read as a per-business choice nobody made.
        "news_sources": [],
        "economic_indicators": [],
        "regulatory_changes": _dedup(_event_types(category, _REGULATORY_CATEGORIES), _LIST_MAX),
        "project_categories": [],
        "tender_categories": [],
        "threats": _dedup(
            [
                *[
                    entry
                    for risk in stated["risks"]
                    if (entry := _watched(risk, "Named by the owner as a risk to the business."))
                ],
                *_event_types(category, _THREAT_CATEGORIES),
            ],
            _LIST_MAX,
        ),
        "opportunities": _dedup(
            [
                *_event_types(category, _OPPORTUNITY_CATEGORIES),
                *_event_types(category, _TREND_CATEGORIES),
            ],
            _LIST_MAX,
        ),
        "geographical_regions": catalog_regions,
        "catalog_region_keys": catalog_regions,
        "monitoring_frequency_hours": FALLBACK_FREQUENCY_HOURS,
        "monitoring_frequency_reason": (
            "Default interval for a configuration built without a model. A "
            "regenerated configuration may ask for a shorter one."
        ),
        "search_terms": _search_terms(business, category, stated),
        "priority": "normal",
    }


__all__ = ["FALLBACK_FREQUENCY_HOURS", "PRODUCER", "build_fallback_payload"]
