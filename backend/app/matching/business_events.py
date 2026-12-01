"""Classify an article onto the cross-industry business-event axis.

Two routes, tried in that order, because they are trustworthy in that order:

1. **The industry mapping.** The tagger already matched this article's
   category event-type phrases, and every category event-type declares which
   business event it is an instance of. That mapping was written by hand
   against the industry's own vocabulary, so when it fires it is the better
   answer.
2. **The taxonomy's own phrases.** When an article matched an industry but
   none of its event vocabulary -- which `tagger.build_event` already notes is
   common for background pieces -- a second scanner, built only from
   `config/event_taxonomy.yaml`, looks for the cross-industry phrasing. This
   is what reaches the twelve types no industry file names: a contract award,
   an acquisition, a results announcement, a recall.

Both routes return the phrases that decided, and `build_event` stores them,
so "why is this filed as a supply shortage?" is answerable from the row
rather than from a re-run.

Ties are broken by phrase count, then by how specific the longest matching
phrase was, then alphabetically. The last clause is not a quality rule; it is
there so the same article classifies the same way on every run, which a
`set`-ordered tie-break would not give.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache

from app.catalog.events import event_types
from app.catalog.loader import load_categories
from app.matching.keywords import MIN_TERM_LENGTH, is_standalone_match
from app.text.normalize import fold_separators

# A headline is worth more than a summary, for the same reason it is in the
# tagger: a publisher puts the event in the headline and the context below.
TITLE_WEIGHT = 2
EXCERPT_WEIGHT = 1


@dataclass(frozen=True, slots=True)
class EventVerdict:
    """Which business event this is, and what said so."""

    key: str
    #: The phrases that produced the verdict, best-specific first.
    matched_phrases: tuple[str, ...] = ()
    #: `industry_map` when the category event-type decided it, `phrases` when
    #: the taxonomy scanner did. Stored so a later accuracy review can tell
    #: the hand-written mapping's output from the scanner's.
    via: str = "phrases"


@dataclass(slots=True)
class _Scanner:
    """Compiled alternation over every taxonomy phrase."""

    by_phrase: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    pattern: re.Pattern[str] | None = None

    def scan(self, text: str | None) -> dict[str, set[str]]:
        """Event-type key -> the phrases of it found in `text`."""
        found: dict[str, set[str]] = defaultdict(set)
        if not text or self.pattern is None:
            return found
        folded = fold_separators(text)
        for match in self.pattern.finditer(folded):
            phrase = match.group(0)
            if not is_standalone_match(folded, match.start(), match.end()):
                continue
            for key in self.by_phrase.get(phrase, ()):
                found[key].add(phrase)
        return found


@lru_cache
def _scanner() -> _Scanner:
    scanner = _Scanner()
    for event_type in event_types():
        for phrase in event_type.all_phrases:
            folded = fold_separators(phrase)
            if len(folded) < MIN_TERM_LENGTH:
                continue
            scanner.by_phrase[folded].add(event_type.key)

    phrases = sorted(scanner.by_phrase, key=len, reverse=True)
    scanner.pattern = (
        re.compile(
            "|".join(f"(?:{re.escape(phrase)})" for phrase in phrases),
            re.IGNORECASE | re.UNICODE,
        )
        if phrases
        else None
    )
    return scanner


@lru_cache
def _industry_map() -> dict[tuple[str, str], str]:
    """(category key, category event-type key) -> business event key."""
    return {
        (category.key, event_type.key): event_type.taxonomy
        for category in load_categories()
        for event_type in category.event_types
        if event_type.taxonomy is not None
    }


def map_industry_event(category_key: str, event_type_key: str | None) -> str | None:
    """The business event an industry event-type is an instance of."""
    if event_type_key is None:
        return None
    return _industry_map().get((category_key, event_type_key))


def classify_text(title: str, excerpt: str | None) -> EventVerdict | None:
    """Scan for taxonomy phrases alone. None when nothing matched.

    Deliberately returns one key rather than a list. A story is filed under
    the event it is mainly about, the way a newsroom would file it; a set of
    four weakly-matched types would make every cross-industry filter return
    almost everything, which is the same as having no filter.
    """
    scanner = _scanner()
    scores: dict[str, int] = defaultdict(int)
    phrases: dict[str, set[str]] = defaultdict(set)

    for text, weight in ((title, TITLE_WEIGHT), (excerpt, EXCERPT_WEIGHT)):
        for key, found in scanner.scan(text).items():
            # Weighted by field, counted once per distinct phrase: a headline
            # repeating "price hike" twice is one signal, not two.
            scores[key] += weight * len(found - phrases[key])
            phrases[key] |= found

    if not scores:
        return None

    def rank(key: str) -> tuple[int, int, str]:
        longest = max((len(phrase) for phrase in phrases[key]), default=0)
        return (-scores[key], -longest, key)

    winner = sorted(scores, key=rank)[0]
    return EventVerdict(
        key=winner,
        matched_phrases=tuple(sorted(phrases[winner], key=lambda p: (-len(p), p))),
        via="phrases",
    )


def classify(
    title: str,
    excerpt: str | None,
    *,
    category_key: str | None = None,
    event_type_key: str | None = None,
) -> EventVerdict | None:
    """The business event for one article, industry mapping first."""
    if category_key is not None:
        mapped = map_industry_event(category_key, event_type_key)
        if mapped is not None:
            # The phrases that produced the industry event-type are already
            # in the tagger's `matched_keywords`; re-scanning for this type's
            # own phrasing only adds evidence where there is any.
            scanner = _scanner()
            own = scanner.scan(title).get(mapped, set()) | scanner.scan(excerpt).get(mapped, set())
            return EventVerdict(
                key=mapped,
                matched_phrases=tuple(sorted(own, key=lambda p: (-len(p), p))),
                via="industry_map",
            )
    return classify_text(title, excerpt)


def reload_business_events() -> None:
    """Drop the caches. Used by tests after the catalog is reloaded."""
    _scanner.cache_clear()
    _industry_map.cache_clear()
