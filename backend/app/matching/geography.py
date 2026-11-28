"""Is this story about Pakistan?

Every source in the registry is a Pakistani outlet, and all of them run world
news next to domestic coverage. Wire copy mentions the same commodities as
local reporting, so the tagger alone will happily label a Spanish general
strike as construction because it says "housing".

The test applied here is asymmetric on purpose:

    foreign  =  a foreign marker appears in the HEADLINE
                AND nothing Pakistani appears anywhere in the story

Requiring the marker in the headline keeps stories that merely reference a
foreign counterparty — "Oman to supply petroleum products to PSO" is about
Pakistan. Letting any Pakistani signal rescue a story keeps the error on the
side of showing too much: a false negative hides real intelligence from a
business owner, a false positive only leaves noise in the feed they can skim.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from app.catalog.loader import load_categories, load_regions
from app.text.normalize import normalise_text

# The country itself, in both scripts. Region and entity names are collected
# from the catalog rather than repeated here.
_PAKISTAN_WORDS = ("pakistan", "pakistani", "pakistan's", "پاکستان")


@dataclass(frozen=True, slots=True)
class GeographyVerdict:
    is_foreign: bool
    # The headline marker that triggered the verdict, for the audit trail.
    foreign_marker: str | None = None
    # What kept the story, when something did.
    pakistan_signal: str | None = None

    @property
    def reason(self) -> str:
        if self.is_foreign:
            return f"headline names {self.foreign_marker!r} and the story names nothing Pakistani"
        if self.pakistan_signal:
            return f"Pakistani signal: {self.pakistan_signal!r}"
        return "no foreign marker in the headline"


def _compile(phrases: set[str]) -> re.Pattern[str] | None:
    cleaned = sorted({p for p in (normalise_text(x) for x in phrases) if p}, key=len, reverse=True)
    if not cleaned:
        return None
    # Bounded on both sides so "oman" cannot match "ottoman" and "india"
    # cannot match "indiana" mid-word. Plain \b will not do: several phrases
    # are multi-word or end in punctuation.
    joined = "|".join(re.escape(phrase) for phrase in cleaned)
    return re.compile(rf"(?<!\w)(?:{joined})(?!\w)", re.IGNORECASE)


@lru_cache
def _foreign_pattern() -> re.Pattern[str] | None:
    return _compile(set(load_regions().foreign_markers))


@lru_cache
def _pakistan_pattern() -> re.Pattern[str] | None:
    """Pakistan itself, every province and city, and every catalog entity.

    Entities are included because a story can be unmistakably Pakistani
    without naming a place: OGRA, PSO, FBR and the State Bank only exist here.
    """
    phrases: set[str] = set(_PAKISTAN_WORDS)

    regions = load_regions()
    for province in regions.provinces:
        phrases.add(province.label)
        phrases.update(province.aliases)
        if province.label_ur:
            phrases.add(province.label_ur)
    for city in regions.cities:
        phrases.add(city.label)
        if city.label_ur:
            phrases.add(city.label_ur)

    for category in load_categories():
        for entity in category.entities:
            phrases.update(entity.all_names)

    return _compile(phrases)


def classify(title: str, excerpt: str | None = None) -> GeographyVerdict:
    """Decide whether a story is foreign."""
    foreign = _foreign_pattern()
    local = _pakistan_pattern()

    headline = normalise_text(title)
    whole = f"{headline} {normalise_text(excerpt)}".strip()

    local_hit = local.search(whole) if local else None
    if local_hit:
        return GeographyVerdict(is_foreign=False, pakistan_signal=local_hit.group(0))

    foreign_hit = foreign.search(headline) if foreign else None
    if foreign_hit:
        return GeographyVerdict(is_foreign=True, foreign_marker=foreign_hit.group(0))

    return GeographyVerdict(is_foreign=False)


def reload_geography() -> None:
    """Drop the caches. Used by tests after the catalog is reloaded."""
    _foreign_pattern.cache_clear()
    _pakistan_pattern.cache_clear()
