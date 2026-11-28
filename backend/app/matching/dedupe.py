"""Deciding whether two headlines describe the same event.

Articles are deduplicated on URL and content hash during ingestion. That
catches a story republished verbatim; it does not catch the same event written
up independently by Dawn, Business Recorder and The News, which is the normal
case for anything that moves a market. Consolidating those is what makes the
feed read as one item per event with several sources behind it.

Why fuzzy title matching alone is not safe
------------------------------------------
Measured on real headlines from these feeds:

    "Govt cuts petrol price by Rs3 per litre, keeps diesel rate unchanged"
    "Petrol price reduced by Rs3 per litre; diesel remains unchanged"
        -> token_set_ratio 85.2   (the same event, must merge)

    "Govt cuts petrol price by Rs3 per litre, keeps diesel rate unchanged"
    "Govt raises petrol price by Rs8 per litre, diesel up Rs5"
        -> token_set_ratio 80.4   (opposite events, must NOT merge)

Five points of similarity separate "prices fell" from "prices rose". No
threshold sits safely in that gap, and merging those two would have the
product tell a user that fuel got cheaper when it got more expensive.

So the numbers decide first. In commodity and price reporting the figures are
the content: if two headlines both quote amounts and share none of them, they
are different events regardless of how similar the prose is.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from app.text.normalize import title_fingerprint

# Tuned against the pairs in the module docstring. Below this, genuine
# rewrites of the same story start being missed.
SIMILARITY_THRESHOLD = 80.0

# Digit groups, with thousands separators and decimals folded away so that
# "1,068" and "1068" compare equal.
_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")

# Years and percentages that appear in almost every business headline carry no
# identifying information, so they are excluded from the numeric comparison.
_UNINFORMATIVE_NUMBERS = frozenset({"2024", "2025", "2026", "2027", "100"})


@dataclass(frozen=True, slots=True)
class DuplicateVerdict:
    is_duplicate: bool
    similarity: float
    reason: str


def extract_numbers(text: str) -> set[str]:
    """Significant figures quoted in a headline."""
    found = set()
    for raw in _NUMBER_RE.findall(text):
        cleaned = raw.replace(",", "").rstrip(".")
        if not cleaned or cleaned in _UNINFORMATIVE_NUMBERS:
            continue
        # Normalise 3.0 and 3 to the same token.
        if "." in cleaned:
            cleaned = cleaned.rstrip("0").rstrip(".")
        found.add(cleaned)
    return found


def same_story(title_a: str, title_b: str) -> DuplicateVerdict:
    """Decide whether two headlines report one event."""
    fingerprint_a = title_fingerprint(title_a)
    fingerprint_b = title_fingerprint(title_b)

    if not fingerprint_a or not fingerprint_b:
        return DuplicateVerdict(False, 0.0, "one headline is empty after normalisation")

    numbers_a = extract_numbers(fingerprint_a)
    numbers_b = extract_numbers(fingerprint_b)

    # The decisive test. Only applied when both headlines quote figures:
    # if one is a bare headline and the other carries the number, prose
    # similarity is all we have to go on.
    if numbers_a and numbers_b and not (numbers_a & numbers_b):
        return DuplicateVerdict(
            False,
            0.0,
            f"headlines quote different figures ({sorted(numbers_a)} vs {sorted(numbers_b)})",
        )

    similarity = fuzz.token_set_ratio(fingerprint_a, fingerprint_b)
    if similarity >= SIMILARITY_THRESHOLD:
        shared = sorted(numbers_a & numbers_b)
        detail = f" and share the figures {shared}" if shared else ""
        return DuplicateVerdict(
            True, similarity, f"headlines are {similarity:.0f}% similar{detail}"
        )
    return DuplicateVerdict(False, similarity, f"headlines are only {similarity:.0f}% similar")
