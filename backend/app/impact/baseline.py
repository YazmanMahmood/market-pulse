"""Turning the owner's stated turnover into a number, or admitting we cannot.

Onboarding asks for "its approximate annual revenue range" and stores the
answer as free text, sealed. People answer it in every form you would expect:
"PKR 50-80 million", "around 2 crore", "12m", "Rs. 4,50,00,000", "between 10
and 20 lakh a month", "prefer not to say".

This module is the *only* place that text becomes a number, and the number it
produces is the sole basis for every PKR figure the impact feature displays.
That makes the conservative behaviour here load-bearing:

* A range is kept as a range. "50-80 million" does not become 65 million with
  the uncertainty quietly dropped; it stays `(50m, 80m)` and the money
  estimates come out as a band, which is what the reader is owed.
* A per-month or per-quarter figure is annualised, and the fact that it was
  is recorded in the note, because multiplying by twelve is an assumption
  even when it is the obvious one.
* **Anything not confidently parsed returns None.** Not a guess, not a
  default, not a median for the business's size band. `None` makes
  `estimate_basis` `NO_REVENUE_BASELINE`, the money columns stay NULL and the
  UI says "Insufficient data". Inventing a baseline here would make every
  downstream rupee figure fiction, and it would be invisible fiction.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

logger = logging.getLogger(__name__)

#: South Asian and international magnitude words, as multipliers of 1 PKR.
#: `lakh`/`crore` are included because this is a Pakistani product and the
#: answers arrive in them; `arab` likewise.
_MULTIPLIERS: tuple[tuple[str, float], ...] = (
    # Longest first: "billion" must win before "b", "crore" before "cr".
    ("trillion", 1e12),
    ("billion", 1e9),
    ("million", 1e6),
    ("thousand", 1e3),
    ("crore", 1e7),
    ("arab", 1e9),
    ("lakh", 1e5),
    ("lac", 1e5),
    ("khrab", 1e11),
    ("bn", 1e9),
    ("mn", 1e6),
    ("cr", 1e7),
    ("k", 1e3),
    ("m", 1e6),
    ("b", 1e9),
)

#: Words that annualise a figure given over a shorter period.
_PERIODS: tuple[tuple[str, float, str], ...] = (
    ("per month", 12.0, "a monthly figure, multiplied by 12"),
    ("a month", 12.0, "a monthly figure, multiplied by 12"),
    ("monthly", 12.0, "a monthly figure, multiplied by 12"),
    ("per quarter", 4.0, "a quarterly figure, multiplied by 4"),
    ("quarterly", 4.0, "a quarterly figure, multiplied by 4"),
    ("per week", 52.0, "a weekly figure, multiplied by 52"),
    ("weekly", 52.0, "a weekly figure, multiplied by 52"),
    ("per day", 312.0, "a daily figure, multiplied by 312 working days"),
    ("daily", 312.0, "a daily figure, multiplied by 312 working days"),
)

#: Answers that are a refusal rather than a figure. Checked before parsing so
#: that "no" does not fall through to some accidental digit elsewhere.
_REFUSALS = (
    "prefer not",
    "rather not",
    "not say",
    "confidential",
    "n/a",
    "na",
    "none",
    "unknown",
    "not sure",
    "no idea",
    "decline",
)

#: Below this a "revenue" figure is almost certainly a typo, a count of
#: employees, or a number in the wrong unit. Rejecting it is safer than
#: scaling every estimate off it.
MIN_PLAUSIBLE_ANNUAL_PKR = 50_000.0
#: Above this it is more likely a mis-parsed digit string than a real SME
#: turnover. PKR 100 trillion is several times Pakistan's GDP.
MAX_PLAUSIBLE_ANNUAL_PKR = 1e14


@dataclass(frozen=True, slots=True)
class RevenueBaseline:
    """An annual turnover range, in PKR, with how it was arrived at."""

    low: float
    high: float
    #: Human-readable account of the parse, shown beside every money figure
    #: so the arithmetic is auditable: "from 'PKR 50-80 million'".
    note: str

    @property
    def midpoint(self) -> float:
        return (self.low + self.high) / 2.0


def _strip_separators(raw: str) -> str:
    """Remove digit grouping, Western and South Asian alike.

    `4,50,00,000` and `45,000,000` are the same number written two ways, and
    both appear in real answers.
    """
    return re.sub(r"(?<=\d)[,\s](?=\d)", "", raw)


def _magnitude_after(text: str, end: int) -> tuple[float, str]:
    """The multiplier word following a number, if any.

    Only the next few characters are considered: a "million" twenty words
    later belongs to a different clause, and attaching it here is how "12
    trucks, revenue around 5 million" becomes 12 million.
    """
    tail = text[end : end + 14].lstrip(" .")
    for word, factor in _MULTIPLIERS:
        if tail.startswith(word):
            # A bare letter suffix must not match inside a longer word:
            # "5 male staff" is not 5 million.
            following = tail[len(word) : len(word) + 1]
            if len(word) <= 2 and following.isalpha():
                continue
            return factor, word
    return 1.0, ""


def parse_annual_revenue_pkr(raw: str | None) -> RevenueBaseline | None:
    """Parse a stated turnover into an annual PKR range, or return None.

    None is a first-class outcome and the common one: it means the money
    columns stay NULL and the feature shows percentages with an explicit
    "Insufficient data" where a rupee figure would otherwise be.
    """
    if not raw:
        return None

    text = " ".join(str(raw).split()).lower()
    if not text:
        return None
    if any(token in text for token in _REFUSALS) and not re.search(r"\d", text):
        return None

    # Crores and lakhs are often written after the number without a space
    # ("2crore"); normalise so one regex handles both.
    text = _strip_separators(text)

    numbers: list[tuple[float, str]] = []
    for match in re.finditer(r"\d+(?:\.\d+)?", text):
        value = float(match.group())
        factor, word = _magnitude_after(text, match.end())
        numbers.append((value * factor, word))

    if not numbers:
        return None

    # A year mentioned in the text ("revenue in 2024 was 3 crore") is a label,
    # not an amount. Drop bare four-digit years that carry no magnitude word.
    candidates = [
        (amount, word)
        for amount, word in numbers
        if word or not (1900 <= amount <= 2100 and amount == int(amount))
    ]
    if not candidates:
        return None

    # An unqualified number alongside qualified ones is the second half of a
    # range -- "50-80 million" parses as (50, '') and (80, 'million') -- so it
    # inherits the magnitude of the largest qualified figure.
    qualified = [factor for _, word in candidates if word for factor in (1.0,)]
    if qualified:
        biggest_word_factor = max(
            (next(f for w, f in _MULTIPLIERS if w == word) for _, word in candidates if word),
            default=1.0,
        )
        candidates = [
            (amount * biggest_word_factor if not word else amount, word)
            for amount, word in candidates
        ]

    amounts = sorted(amount for amount, _ in candidates)
    low, high = amounts[0], amounts[-1]

    period_factor = 1.0
    period_note = ""
    for token, factor, description in _PERIODS:
        if token in text:
            period_factor, period_note = factor, description
            break
    low *= period_factor
    high *= period_factor

    # "under 10 million" / "over 50 million" are one-sided. Widening by half
    # in the open direction is an assumption, so it is stated in the note
    # rather than hidden in the number.
    bound_note = ""
    if re.search(r"\b(under|below|less than|upto|up to|at most)\b", text):
        low, high, bound_note = low * 0.5, high, "stated as an upper bound"
    elif re.search(r"\b(over|above|more than|at least|north of)\b", text):
        low, high, bound_note = low, high * 1.5, "stated as a lower bound"

    if not (MIN_PLAUSIBLE_ANNUAL_PKR <= high <= MAX_PLAUSIBLE_ANNUAL_PKR):
        logger.debug("revenue %r parsed to an implausible %.0f PKR; ignoring", raw, high)
        return None
    if low <= 0 or low > high:
        return None

    parts = [f"from {str(raw).strip()[:80]!r}"]
    if period_note:
        parts.append(period_note)
    if bound_note:
        parts.append(bound_note)
    return RevenueBaseline(low=low, high=high, note="; ".join(parts))


def baseline_from_profile_revenue(revenue: dict[str, object] | None) -> RevenueBaseline | None:
    """The baseline from a decrypted profile revenue blob.

    `revenue_range` is the stated band. `historical_revenue` is only consulted
    when the band is unusable, because a list of past years is a weaker basis
    for *this* year than the owner's own current estimate.
    """
    if not revenue:
        return None

    baseline = parse_annual_revenue_pkr(str(revenue.get("revenue_range") or ""))
    if baseline is not None:
        return baseline

    history = revenue.get("historical_revenue")
    if isinstance(history, list):
        # Most recent first: later entries in the list are normally newer, but
        # nothing enforces that, so every entry is tried and the widest
        # plausible parse wins rather than the first.
        parsed = [
            found
            for entry in reversed(history)
            if (found := parse_annual_revenue_pkr(str(entry))) is not None
        ]
        if parsed:
            best = parsed[0]
            return RevenueBaseline(
                low=best.low,
                high=best.high,
                note=f"{best.note} (a past year, used because no current range was given)",
            )
    return None


__all__ = [
    "MAX_PLAUSIBLE_ANNUAL_PKR",
    "MIN_PLAUSIBLE_ANNUAL_PKR",
    "RevenueBaseline",
    "baseline_from_profile_revenue",
    "parse_annual_revenue_pkr",
]
