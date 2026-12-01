"""The keyword index: one compiled scanner over the whole catalog.

Every term in `config/categories/*.yaml` — category keywords, key-input
keywords, entity names and event-type phrases, in English and Urdu — is folded
into a single alternation regex. Scanning an article is then one pass over the
text rather than several thousand individual searches.

Matching is deliberately literal. Nothing here infers, translates or guesses:
a term either appears in the publisher's own words or it does not, and the
term that matched is recorded so that any downstream claim about an article
can be traced back to the exact phrase that produced it.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache

from app.catalog.loader import load_categories, load_regions
from app.text.normalize import normalise_text


class TermKind(StrEnum):
    CATEGORY = "category"
    INPUT = "input"
    ENTITY = "entity"
    EVENT_TYPE = "event_type"
    REGION = "region"


@dataclass(frozen=True, slots=True)
class Term:
    """One catalog phrase and what it points at."""

    kind: TermKind
    # The thing matched: a category key, input key, entity name, event-type
    # key or region key.
    key: str
    # Which category this term belongs to. None for regions, which are
    # category-independent.
    category_key: str | None
    language: str
    # Whether finding this term is on its own enough to decide the article
    # belongs to its category. False for inputs and event phrases, which are
    # too generic alone, and for cross-sector entities. See tagger.py.
    is_gate: bool = False


@dataclass(slots=True)
class FieldHits:
    """Terms found in one field of an article."""

    terms: dict[str, set[Term]] = field(default_factory=lambda: defaultdict(set))

    def add(self, phrase: str, term: Term) -> None:
        self.terms[phrase].add(term)

    def __bool__(self) -> bool:
        return bool(self.terms)


# A term shorter than this matches too much to be useful on its own. Urdu
# words are frequently 3 characters, so the floor is lower than it would be
# for English alone, and short terms still only count via the scoring rules
# in tagger.py rather than tagging a category by themselves.
MIN_TERM_LENGTH = 3


def _iter_catalog_terms() -> list[tuple[str, Term]]:
    """Flatten the whole catalog into (phrase, Term) pairs."""
    pairs: list[tuple[str, Term]] = []

    for category in load_categories():
        for phrase in category.keywords_en:
            pairs.append(
                (phrase, Term(TermKind.CATEGORY, category.key, category.key, "en", is_gate=True))
            )
        for phrase in category.keywords_ur:
            pairs.append(
                (phrase, Term(TermKind.CATEGORY, category.key, category.key, "ur", is_gate=True))
            )

        for key_input in category.key_inputs:
            for phrase in key_input.keywords_en:
                pairs.append((phrase, Term(TermKind.INPUT, key_input.key, category.key, "en")))
            for phrase in key_input.keywords_ur:
                pairs.append((phrase, Term(TermKind.INPUT, key_input.key, category.key, "ur")))

        for entity in category.entities:
            for phrase in entity.all_names:
                pairs.append(
                    (
                        phrase,
                        Term(
                            TermKind.ENTITY,
                            entity.name,
                            category.key,
                            "en",
                            is_gate=not entity.cross_sector,
                        ),
                    )
                )

        for event_type in category.event_types:
            for phrase in event_type.phrases_en:
                pairs.append(
                    (phrase, Term(TermKind.EVENT_TYPE, event_type.key, category.key, "en"))
                )
            for phrase in event_type.phrases_ur:
                pairs.append(
                    (phrase, Term(TermKind.EVENT_TYPE, event_type.key, category.key, "ur"))
                )

    regions = load_regions()
    for province in regions.provinces:
        for phrase in [province.label, *province.aliases]:
            pairs.append((phrase, Term(TermKind.REGION, province.key, None, "en")))
        if province.label_ur:
            pairs.append((province.label_ur, Term(TermKind.REGION, province.key, None, "ur")))
    for city in regions.cities:
        pairs.append((city.label, Term(TermKind.REGION, city.key, None, "en")))
        if city.label_ur:
            pairs.append((city.label_ur, Term(TermKind.REGION, city.key, None, "ur")))

    return pairs


class KeywordIndex:
    """Compiled scanner over every catalog term."""

    def __init__(self, pairs: list[tuple[str, Term]]) -> None:
        self._by_phrase: dict[str, set[Term]] = defaultdict(set)
        for phrase, term in pairs:
            folded = normalise_text(phrase)
            if len(folded) < MIN_TERM_LENGTH:
                continue
            self._by_phrase[folded].add(term)

        # Longest first, so "cement price" wins over "cement" at the same
        # position and the recorded evidence is the most specific phrase.
        phrases = sorted(self._by_phrase, key=len, reverse=True)
        self._pattern = (
            re.compile(
                "|".join(f"(?:{re.escape(phrase)})" for phrase in phrases),
                re.IGNORECASE | re.UNICODE,
            )
            if phrases
            else None
        )

    @property
    def size(self) -> int:
        return len(self._by_phrase)

    def scan(self, text: str | None) -> FieldHits:
        """Find every catalog term in `text`."""
        hits = FieldHits()
        if not text or self._pattern is None:
            return hits

        folded = normalise_text(text)
        for match in self._pattern.finditer(folded):
            phrase = match.group(0)
            if not is_standalone_match(folded, match.start(), match.end()):
                continue
            for term in self._by_phrase.get(phrase, ()):
                hits.add(phrase, term)
        return hits


def is_standalone_match(text: str, start: int, end: int) -> bool:
    """Reject a match that is part of a longer word.

    `re` word boundaries cannot be baked into the alternation because several
    catalog terms contain punctuation and spaces, so the check happens here
    against the characters on either side. "sand" must not match "thousand",
    and "gas" must not match "gasoline".
    """
    before = text[start - 1] if start > 0 else " "
    after = text[end] if end < len(text) else " "
    return not (before.isalnum() or before == "_") and not (after.isalnum() or after == "_")


@lru_cache
def get_keyword_index() -> KeywordIndex:
    """Build the index once per process."""
    return KeywordIndex(_iter_catalog_terms())


def reload_keyword_index() -> None:
    """Drop the cache. Used by tests after the catalog is reloaded."""
    get_keyword_index.cache_clear()
