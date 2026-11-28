"""The conversational business profile: fields, sealing, catalog resolution.

Three jobs.

**Define the fields once.** `PROFILE_FIELDS` is the single list of what
onboarding collects. The assistant reads it to decide what is still missing,
the API reads it to decide what can be edited, and `completeness` scores
against it. A field added here appears in all three without further edits.

**Keep revenue out of the clear.** `revenue_range` and `historical_revenue`
are the only answers in the profile a competitor would pay for. They are not
used in any query predicate -- only read back whole to size an estimate -- so
they are sealed with the existing envelope cipher, AAD-bound to the business
id, exactly as uploaded financials are. A row copied into another tenant then
fails to decrypt instead of quietly revealing itself.

**Resolve free text onto the catalog.** The matcher, the tagger and the feed
all key on `category_key` and region keys from `config/*.yaml`. A business
describes itself as "we run a cold chain out of Karachi", so something has to
map that onto `transport` and `karachi`. The mapping is done by the model, but
it is only ever a *choice from the catalog*: the candidate list comes from the
loader, and a key outside it is rejected rather than created. A business whose
industry genuinely has no file is left with `category_key = None` and said to
be unmapped, which is the honest answer and visible in the UI -- better than
filing a software house under manufacturing because something had to be
written.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog.loader import city_keys, load_categories, load_regions, region_keys
from app.core.crypto import SealedBlob, get_cipher
from app.db.models.ai import BusinessProfile
from app.db.models.business import Business

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ProfileField:
    """One thing onboarding asks about.

    `weight` feeds `completeness`: the fields the intelligence configuration
    cannot be built without count for more than the ones that merely sharpen
    it. `sensitive` fields are sealed at rest and omitted from prompts that
    do not need them.
    """

    name: str
    question: str
    kind: str  # "text" | "list"
    weight: float = 1.0
    sensitive: bool = False


PROFILE_FIELDS: tuple[ProfileField, ...] = (
    ProfileField("name", "the registered or trading name of the business", "text", 2.0),
    ProfileField("industry", "which industry it operates in", "text", 2.0),
    ProfileField("sub_industry", "the more specific line of work within that industry", "text"),
    ProfileField("description", "what the business actually does, in its own words", "text", 2.0),
    ProfileField("operating_cities", "the cities it operates in or sells into", "list", 2.0),
    ProfileField("operating_regions", "the wider provinces or regions it covers", "list"),
    ProfileField("products_services", "the products or services it sells", "list", 1.5),
    ProfileField("suppliers", "its main suppliers", "list"),
    ProfileField("competitors", "its main competitors", "list", 1.5),
    ProfileField("major_expenses", "its largest operating expenses", "list", 1.5),
    ProfileField("revenue_range", "its approximate annual revenue range", "text", 0.5, True),
    ProfileField(
        "historical_revenue",
        "revenue in previous years, if it wants to share it",
        "list",
        0.5,
        True,
    ),
    ProfileField("risks", "the main risks to the business", "list", 1.5),
    ProfileField("goals", "what it is trying to achieve over the next year", "list"),
    ProfileField(
        "market_dependencies",
        "what it depends on in the wider market: imports, a commodity, "
        "government spending, a single large customer",
        "list",
        1.5,
    ),
)

FIELD_NAMES: frozenset[str] = frozenset(field.name for field in PROFILE_FIELDS)
SENSITIVE_FIELDS: frozenset[str] = frozenset(f.name for f in PROFILE_FIELDS if f.sensitive)
LIST_FIELDS: frozenset[str] = frozenset(f.name for f in PROFILE_FIELDS if f.kind == "list")

# Without these there is nothing to build a monitoring configuration from: no
# industry means no catalog category, and no location means every regional
# filter matches everything.
REQUIRED_FIELDS: tuple[str, ...] = ("name", "industry", "operating_cities")

MAX_LIST_ITEMS = 25
MAX_ITEM_CHARS = 200
MAX_TEXT_CHARS = 2000


# ---------------------------------------------------------------------------
# Sealing
# ---------------------------------------------------------------------------


def _aad(business_id: Any, column: str) -> bytes:
    """Bind a ciphertext to its tenant and column."""
    return f"business:{business_id}:{column}".encode()


def seal_revenue(profile: BusinessProfile, payload: dict[str, Any] | None) -> None:
    """Store the revenue answers encrypted, or clear them.

    One blob for both fields rather than two: they are read together, and a
    second sealed column would double the key metadata for no gain.
    """
    if not payload:
        profile.revenue_sealed = None
        profile.revenue_key_version = None
        profile.revenue_wrapped_dek = None
        profile.revenue_nonce = None
        return

    blob = get_cipher().seal_text(
        json.dumps(payload, ensure_ascii=False),
        aad=_aad(profile.business_id, "revenue"),
    )
    profile.revenue_sealed = blob.ciphertext
    profile.revenue_key_version = blob.key_version
    profile.revenue_wrapped_dek = blob.wrapped_dek
    profile.revenue_nonce = blob.nonce


def read_revenue(profile: BusinessProfile) -> dict[str, Any]:
    """Decrypt the revenue answers, or return an empty mapping.

    A failure to decrypt is logged and swallowed: a rotated-away key must not
    make the whole profile unreadable, and the caller treats a missing figure
    as "not supplied", which is already a supported state everywhere.
    """
    if not (
        profile.revenue_sealed
        and profile.revenue_key_version
        and profile.revenue_wrapped_dek
        and profile.revenue_nonce
    ):
        return {}
    blob = SealedBlob(
        key_version=profile.revenue_key_version,
        wrapped_dek=profile.revenue_wrapped_dek,
        nonce=profile.revenue_nonce,
        ciphertext=profile.revenue_sealed,
    )
    try:
        raw = get_cipher().open_text(blob, aad=_aad(profile.business_id, "revenue"))
        data = json.loads(raw)
    except Exception:
        logger.warning("profile %s: revenue blob could not be opened", profile.id)
        return {}
    return data if isinstance(data, dict) else {}


# ---------------------------------------------------------------------------
# Normalising what the assistant collected
# ---------------------------------------------------------------------------


def normalise_value(field: ProfileField, value: Any) -> Any:
    """Coerce one collected answer into the shape its column expects.

    The model is asked for a list and sometimes returns a comma-joined
    string, or a string and sometimes returns a one-item list. Both are
    repaired here rather than rejected: the answer is the owner's, and losing
    it over a type would be the wrong trade.
    """
    if value is None:
        return None
    if field.kind == "list":
        if isinstance(value, str):
            parts = [part.strip() for part in value.split(",")]
        elif isinstance(value, list):
            parts = [str(part).strip() for part in value]
        else:
            parts = [str(value).strip()]
        seen: list[str] = []
        for part in parts:
            if part and part.lower() not in {s.lower() for s in seen}:
                seen.append(part[:MAX_ITEM_CHARS])
        return seen[:MAX_LIST_ITEMS]

    if isinstance(value, list):
        value = ", ".join(str(part) for part in value)
    text = " ".join(str(value).split())
    return text[:MAX_TEXT_CHARS] or None


def normalise_collected(collected: dict[str, Any]) -> dict[str, Any]:
    """Drop unknown keys and coerce every known one. Unknown keys are dropped
    rather than stored: the model proposing a field name nobody defined is a
    prompt failure, and persisting it would make the profile shape untrustable.
    """
    by_name = {field.name: field for field in PROFILE_FIELDS}
    clean: dict[str, Any] = {}
    for key, value in (collected or {}).items():
        field = by_name.get(key)
        if field is None:
            continue
        normalised = normalise_value(field, value)
        if normalised:
            clean[key] = normalised
    return clean


def completeness(collected: dict[str, Any], skipped: list[str] | None = None) -> float:
    """0..1, weighted. A skipped field counts as answered.

    Skipping is a decision, not a gap: a profile where the owner declined to
    name suppliers is finished, and showing it as 80% complete forever would
    nag them about a question they have already closed.
    """
    done = set(collected or {}) | set(skipped or ())
    total = sum(field.weight for field in PROFILE_FIELDS)
    have = sum(field.weight for field in PROFILE_FIELDS if field.name in done)
    return round(have / total, 4) if total else 0.0


def missing_fields(collected: dict[str, Any], skipped: list[str] | None = None) -> list[str]:
    done = set(collected or {}) | set(skipped or ())
    return [field.name for field in PROFILE_FIELDS if field.name not in done]


def ready_to_complete(collected: dict[str, Any]) -> bool:
    """Whether a business row can be created from what has been collected.

    Only the three fields a business row cannot exist without. Everything
    else can arrive later through a profile edit, which is the point of
    letting a question be skipped at all.
    """
    return all(collected.get(name) for name in REQUIRED_FIELDS)


# ---------------------------------------------------------------------------
# Catalog resolution
# ---------------------------------------------------------------------------


def category_choices() -> list[dict[str, str]]:
    """Every catalog industry, as the options the model must choose between."""
    return [
        {
            "key": category.key,
            "label": category.label,
            "description": " ".join((category.description or "").split()),
            "subcategories": ", ".join(sub.label for sub in category.subcategories),
        }
        for category in load_categories()
    ]


def city_choices() -> list[dict[str, str]]:
    regions = load_regions()
    return [
        {"key": city.key, "label": city.label, "province": city.province} for city in regions.cities
    ]


def region_choices() -> list[dict[str, str]]:
    regions = load_regions()
    return [{"key": province.key, "label": province.label} for province in regions.provinces]


def resolve_city_keys(values: list[str] | None) -> list[str]:
    """Map free-text place names onto catalog city keys, by exact label match.

    Deliberately strict and deliberately dumb. A fuzzy match here would file
    "Islamabad Expressway" under the capital and silently widen someone's
    feed; the model is given the catalog and asked to choose, and this is only
    the fallback for the obvious cases it does not need help with.
    """
    known_cities = {city["label"].lower(): city["key"] for city in city_choices()}
    known_cities.update({key: key for key in city_keys()})
    found: list[str] = []
    for value in values or ():
        key = known_cities.get(" ".join(str(value).split()).lower())
        if key and key not in found:
            found.append(key)
    return found


def resolve_region_keys(values: list[str] | None) -> list[str]:
    known = {region["label"].lower(): region["key"] for region in region_choices()}
    known.update({key: key for key in region_keys()})
    found: list[str] = []
    for value in values or ():
        key = known.get(" ".join(str(value).split()).lower())
        if key and key not in found:
            found.append(key)
    return found


# ---------------------------------------------------------------------------
# Reading a profile back
# ---------------------------------------------------------------------------


def get_profile(session: Session, business_id: Any) -> BusinessProfile | None:
    return session.scalar(select(BusinessProfile).where(BusinessProfile.business_id == business_id))


def profile_as_dict(profile: BusinessProfile, *, include_revenue: bool = False) -> dict[str, Any]:
    """The profile as plain data.

    `include_revenue` defaults to false and every caller has to ask: a
    turnover figure should travel only where it is needed, which is the
    impact estimate and the owner's own profile page.
    """
    data: dict[str, Any] = {
        "industry": profile.industry,
        "sub_industry": profile.sub_industry,
        "description": profile.description,
        "operating_cities": list(profile.operating_cities or []),
        "operating_regions": list(profile.operating_regions or []),
        "products_services": list(profile.products_services or []),
        "suppliers": list(profile.suppliers or []),
        "competitors": list(profile.competitors or []),
        "major_expenses": list(profile.major_expenses or []),
        "risks": list(profile.risks or []),
        "goals": list(profile.goals or []),
        "market_dependencies": list(profile.market_dependencies or []),
    }
    if include_revenue:
        data.update(read_revenue(profile))
    return data


def _render(label: str, value: Any) -> str | None:
    if value is None or value == [] or value == "":
        return None
    if isinstance(value, list):
        return f"{label}: " + "; ".join(str(item) for item in value[:MAX_LIST_ITEMS])
    return f"{label}: {value}"


def profile_brief(
    business: Business,
    profile: BusinessProfile | None,
    *,
    include_revenue: bool = False,
) -> str:
    """The profile as prompt context.

    Absent answers are omitted rather than rendered as "not stated": a wall of
    "not stated" teaches the model that empty is normal and invites it to fill
    the gaps itself.
    """
    lines: list[str] = [f"Business: {business.name}"]
    region_list = sorted(region.region_key for region in business.regions)
    lines.append(f"Based in: {business.city_key}")
    if region_list:
        lines.append("Catalog regions covered: " + ", ".join(region_list))
    lines.append(f"Size: {business.size.value}")
    if business.category_key:
        lines.append(f"Catalog industry: {business.category_key}")
    if business.subcategory_key:
        lines.append(f"Catalog sub-industry: {business.subcategory_key}")

    if profile is None:
        extra = [
            _render("Describes itself as", business.description),
            _render("Products / services", list(business.products_services or [])),
            _render("Suppliers", list(business.suppliers or [])),
        ]
        lines.extend(line for line in extra if line)
        return "\n".join(lines)

    data = profile_as_dict(profile, include_revenue=include_revenue)
    labelled = [
        ("Industry, as stated", data["industry"]),
        ("Sub-industry", data["sub_industry"]),
        ("Describes itself as", data["description"]),
        ("Operating cities", data["operating_cities"]),
        ("Operating regions", data["operating_regions"]),
        ("Products / services", data["products_services"]),
        ("Suppliers", data["suppliers"]),
        ("Competitors", data["competitors"]),
        ("Major operating expenses", data["major_expenses"]),
        ("Market dependencies", data["market_dependencies"]),
        ("Stated risks", data["risks"]),
        ("Stated goals", data["goals"]),
    ]
    if include_revenue:
        labelled.extend(
            [
                ("Revenue range", data.get("revenue_range")),
                ("Historical revenue", data.get("historical_revenue")),
            ]
        )
    for label, value in labelled:
        line = _render(label, value)
        if line:
            lines.append(line)

    tracked = ", ".join(item.label for item in business.inputs[:15])
    if tracked:
        lines.append(f"Cost inputs tracked in the catalog: {tracked}")
    return "\n".join(lines)


__all__ = [
    "FIELD_NAMES",
    "LIST_FIELDS",
    "PROFILE_FIELDS",
    "REQUIRED_FIELDS",
    "SENSITIVE_FIELDS",
    "ProfileField",
    "category_choices",
    "city_choices",
    "completeness",
    "get_profile",
    "missing_fields",
    "normalise_collected",
    "normalise_value",
    "profile_as_dict",
    "profile_brief",
    "read_revenue",
    "ready_to_complete",
    "region_choices",
    "resolve_city_keys",
    "resolve_region_keys",
    "seal_revenue",
]
