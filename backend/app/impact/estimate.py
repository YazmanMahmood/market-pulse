"""The arithmetic. Every rupee figure in the product is produced here.

The model is asked for percentages and reasoning. It is never asked for a
money amount, and the schema gives it nowhere to put one. That is deliberate:
a language model writing "PKR 4.2 million" is producing a plausible-looking
string, not a calculation, and no amount of prompting makes it one.

So the conversion is arithmetic, done here, from two inputs that can both be
shown to the reader:

    amount = annual turnover (the owner's own figure) x percentage x share of
             the year the effect is expected to last

and if the first input is missing the result is `None`, which the UI renders
as "Insufficient data". There is no fallback, no sector average and no
default turnover, because a fabricated baseline would make every figure on
the dashboard fiction while looking exactly like the real thing.

Two further rules keep the output honest:

* **Bands, not points.** The turnover is a range and the percentage is a
  range, so the money is a range. Collapsing either into a midpoint before
  multiplying would throw away the uncertainty the reader most needs.
* **Bounded.** Percentages are clamped to a sane interval before they are
  used. A model that answers "+8000%" has misunderstood the question, and
  the right response is to clamp and record a data gap, not to render a
  number with nine digits.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from app.db.models.enums import HORIZON_DAYS, EstimateBasis, ImpactHorizon
from app.impact.baseline import RevenueBaseline

logger = logging.getLogger(__name__)

#: The widest single-event effect this will represent. An event that genuinely
#: halves or doubles a business's revenue is possible; one that moves it by
#: 500% is a misread question, and clamping it is more honest than rendering
#: it. The clamp is recorded as a data gap when it bites.
MAX_ABS_PCT = 100.0

#: Confidence floor and ceiling. Nothing here is ever certain -- the ceiling
#: exists so that no screen can show "100% confident" about a forecast.
MIN_CONFIDENCE = 0.05
MAX_CONFIDENCE = 0.9

#: How much the confidence is reduced when the estimate had no turnover to
#: work from. The percentages are still the model's best reading of the
#: event; what is weaker is everything built on top of them.
NO_BASELINE_CONFIDENCE_FACTOR = 0.75


def clamp_pct(value: float | None, limit: float = MAX_ABS_PCT) -> float | None:
    """Bound a percentage, or pass through None."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):  # NaN / inf
        return None
    return max(-limit, min(limit, number))


def horizon_year_fraction(horizon: ImpactHorizon | str) -> float:
    """What share of a year an effect of this horizon is taken to cover.

    A percentage effect on revenue is an effect on revenue *while it lasts*.
    Applying an annual turnover to a one-week disruption without scaling
    would overstate it by a factor of fifty, so the horizon's representative
    length is used -- as a band midpoint, not as a claim about a date.
    """
    key = horizon.value if isinstance(horizon, ImpactHorizon) else str(horizon)
    days = HORIZON_DAYS.get(key, HORIZON_DAYS[ImpactHorizon.SHORT_TERM])
    return min(1.0, days / 365.0)


@dataclass(frozen=True, slots=True)
class ImpactMath:
    """The computed money side of one estimate.

    `basis` is what the caller stores on the row and what the UI branches on:
    with `NO_REVENUE_BASELINE` every amount here is None by construction, and
    the screen must say so rather than render a blank where a figure goes.
    """

    basis: EstimateBasis
    revenue_amount_pkr: float | None = None
    revenue_amount_low_pkr: float | None = None
    revenue_amount_high_pkr: float | None = None
    cost_amount_pkr: float | None = None
    baseline_annual_revenue_pkr: float | None = None
    baseline_note: str | None = None
    confidence: float = 0.4
    data_gaps: list[str] = field(default_factory=list)

    @property
    def has_money(self) -> bool:
        return self.basis is EstimateBasis.OWNER_REVENUE


def _apply(baseline_value: float, pct: float | None, year_fraction: float) -> float | None:
    if pct is None:
        return None
    return baseline_value * (pct / 100.0) * year_fraction


def compute_money(
    *,
    baseline: RevenueBaseline | None,
    revenue_pct: float | None,
    revenue_pct_low: float | None,
    revenue_pct_high: float | None,
    operating_cost_pct: float | None,
    horizon: ImpactHorizon | str,
    model_confidence: float,
    extra_gaps: list[str] | None = None,
) -> ImpactMath:
    """Convert validated percentages into a PKR band, or decline to.

    The low end of the money band pairs the low percentage with the low
    turnover and the high end pairs high with high, so the band spans the
    full combined uncertainty rather than only one of the two sources.
    """
    gaps: list[str] = list(extra_gaps or [])

    raw_revenue = revenue_pct
    revenue_pct = clamp_pct(revenue_pct)
    if raw_revenue is not None and revenue_pct != raw_revenue:
        gaps.append(
            f"The estimated revenue change of {raw_revenue:.0f}% was outside the "
            f"plausible range and has been capped at {revenue_pct:.0f}%."
        )

    low_pct = clamp_pct(revenue_pct_low)
    high_pct = clamp_pct(revenue_pct_high)
    cost_pct = clamp_pct(operating_cost_pct)

    # A band that arrives the wrong way round is a model slip, not a reason to
    # discard an otherwise usable estimate.
    if low_pct is not None and high_pct is not None and low_pct > high_pct:
        low_pct, high_pct = high_pct, low_pct

    confidence = max(MIN_CONFIDENCE, min(MAX_CONFIDENCE, float(model_confidence)))

    if baseline is None:
        gaps.append(
            "No annual turnover on file, so the rupee value of this estimate "
            "cannot be calculated. Add a revenue range in your profile to see it."
        )
        return ImpactMath(
            basis=EstimateBasis.NO_REVENUE_BASELINE,
            confidence=max(MIN_CONFIDENCE, confidence * NO_BASELINE_CONFIDENCE_FACTOR),
            data_gaps=gaps,
        )

    year_fraction = horizon_year_fraction(horizon)
    midpoint = baseline.midpoint

    central = _apply(midpoint, revenue_pct, year_fraction)
    # Pair like with like: the pessimistic end of the percentage band against
    # the smaller turnover, the optimistic end against the larger.
    low_amount = _apply(
        baseline.low, low_pct if low_pct is not None else revenue_pct, year_fraction
    )
    high_amount = _apply(
        baseline.high, high_pct if high_pct is not None else revenue_pct, year_fraction
    )
    if low_amount is not None and high_amount is not None and low_amount > high_amount:
        low_amount, high_amount = high_amount, low_amount

    # An operating cost percentage moves costs, and costs are not turnover.
    # Without a cost base on file the only defensible proxy is the share of
    # turnover that costs represent, which we do not know -- so this is
    # applied to turnover and the assumption is stated rather than buried.
    cost_amount = _apply(midpoint, cost_pct, year_fraction)
    if cost_amount is not None:
        gaps.append(
            "Operating cost impact is expressed against turnover, because no "
            "separate cost base was supplied."
        )

    return ImpactMath(
        basis=EstimateBasis.OWNER_REVENUE,
        revenue_amount_pkr=central,
        revenue_amount_low_pkr=low_amount,
        revenue_amount_high_pkr=high_amount,
        cost_amount_pkr=cost_amount,
        baseline_annual_revenue_pkr=midpoint,
        baseline_note=baseline.note,
        confidence=confidence,
        data_gaps=gaps,
    )


__all__ = [
    "MAX_ABS_PCT",
    "MAX_CONFIDENCE",
    "MIN_CONFIDENCE",
    "ImpactMath",
    "clamp_pct",
    "compute_money",
    "horizon_year_fraction",
]
