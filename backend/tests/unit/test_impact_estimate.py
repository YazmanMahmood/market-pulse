"""The arithmetic that turns percentages into rupees, and refuses to guess.

The property under test throughout: a money figure exists if and only if the
owner supplied a turnover. There is no fallback, no sector average and no
default, because a fabricated baseline would rescale every figure on the
dashboard while looking exactly like a real one.
"""

from __future__ import annotations

import pytest

from app.db.models.enums import EstimateBasis, ImpactHorizon
from app.impact.baseline import RevenueBaseline
from app.impact.estimate import (
    MAX_ABS_PCT,
    MAX_CONFIDENCE,
    clamp_pct,
    compute_money,
    horizon_year_fraction,
)

MILLION = 1_000_000


@pytest.fixture
def baseline() -> RevenueBaseline:
    return RevenueBaseline(low=50 * MILLION, high=100 * MILLION, note="from '50-100 million'")


def _compute(**overrides):
    kwargs = {
        "baseline": None,
        "revenue_pct": -5.0,
        "revenue_pct_low": -9.0,
        "revenue_pct_high": -2.0,
        "operating_cost_pct": None,
        "horizon": ImpactHorizon.MEDIUM_TERM,
        "model_confidence": 0.4,
    }
    kwargs.update(overrides)
    return compute_money(**kwargs)  # type: ignore[arg-type]


class TestNoBaseline:
    """The case that must never produce a number."""

    def test_no_turnover_means_no_money_at_all(self) -> None:
        maths = _compute(baseline=None)

        assert maths.basis is EstimateBasis.NO_REVENUE_BASELINE
        assert maths.revenue_amount_pkr is None
        assert maths.revenue_amount_low_pkr is None
        assert maths.revenue_amount_high_pkr is None
        assert maths.cost_amount_pkr is None
        assert maths.has_money is False

    def test_the_reason_is_recorded_for_the_reader(self) -> None:
        """ "Insufficient data" has to come with why, and what to do."""
        maths = _compute(baseline=None)
        assert any("no annual turnover" in gap.lower() for gap in maths.data_gaps)
        assert any("profile" in gap.lower() for gap in maths.data_gaps)

    def test_confidence_is_reduced_but_not_erased(self) -> None:
        """The percentages are still the model's reading of the event.

        What is weaker without a turnover is everything built on top of
        them, so the confidence drops rather than the estimate vanishing.
        """
        with_baseline = _compute(
            baseline=RevenueBaseline(low=1 * MILLION, high=1 * MILLION, note="x"),
            model_confidence=0.6,
        )
        without = _compute(baseline=None, model_confidence=0.6)
        assert without.confidence < with_baseline.confidence
        assert without.confidence > 0


class TestWithBaseline:
    def test_the_amount_is_the_percentage_of_turnover_over_the_horizon(
        self, baseline: RevenueBaseline
    ) -> None:
        """A -5% effect over three months on a 75m midpoint turnover.

        75,000,000 x -0.05 x (90/365) = -924,657.53
        """
        maths = _compute(baseline=baseline, horizon=ImpactHorizon.MEDIUM_TERM)

        assert maths.basis is EstimateBasis.OWNER_REVENUE
        expected = 75 * MILLION * -0.05 * (90 / 365)
        assert maths.revenue_amount_pkr == pytest.approx(expected)
        assert maths.baseline_annual_revenue_pkr == pytest.approx(75 * MILLION)

    def test_a_shorter_horizon_scales_the_amount_down(self, baseline: RevenueBaseline) -> None:
        """Applying an annual turnover to a one-week event unscaled would
        overstate it by a factor of fifty."""
        week = _compute(baseline=baseline, horizon=ImpactHorizon.IMMEDIATE)
        quarter = _compute(baseline=baseline, horizon=ImpactHorizon.MEDIUM_TERM)
        assert abs(week.revenue_amount_pkr) < abs(quarter.revenue_amount_pkr)

    def test_the_band_spans_both_sources_of_uncertainty(self, baseline: RevenueBaseline) -> None:
        """Low percentage against low turnover, high against high.

        Pairing them the other way would understate the spread, which is the
        one thing the band exists to convey.
        """
        maths = _compute(baseline=baseline)
        fraction = horizon_year_fraction(ImpactHorizon.MEDIUM_TERM)

        assert maths.revenue_amount_low_pkr == pytest.approx(50 * MILLION * -0.09 * fraction)
        assert maths.revenue_amount_high_pkr == pytest.approx(100 * MILLION * -0.02 * fraction)
        assert maths.revenue_amount_low_pkr < maths.revenue_amount_high_pkr

    def test_a_reversed_band_is_corrected_not_discarded(self, baseline: RevenueBaseline) -> None:
        """A model slip on ordering should not cost an otherwise good estimate."""
        maths = _compute(baseline=baseline, revenue_pct_low=-2.0, revenue_pct_high=-9.0)
        assert maths.revenue_amount_low_pkr < maths.revenue_amount_high_pkr

    def test_the_baseline_note_travels_with_the_figures(self, baseline: RevenueBaseline) -> None:
        """So the reader can check the arithmetic against their own answer."""
        maths = _compute(baseline=baseline)
        assert maths.baseline_note == baseline.note

    def test_a_cost_percentage_states_its_assumption(self, baseline: RevenueBaseline) -> None:
        """Costs are not turnover, and no cost base is on file."""
        maths = _compute(baseline=baseline, operating_cost_pct=3.0)
        assert maths.cost_amount_pkr is not None
        assert any("cost base" in gap for gap in maths.data_gaps)

    def test_no_percentage_means_no_amount(self, baseline: RevenueBaseline) -> None:
        maths = _compute(
            baseline=baseline, revenue_pct=None, revenue_pct_low=None, revenue_pct_high=None
        )
        assert maths.basis is EstimateBasis.OWNER_REVENUE
        assert maths.revenue_amount_pkr is None


class TestBounds:
    def test_an_absurd_percentage_is_capped_and_the_cap_is_disclosed(
        self, baseline: RevenueBaseline
    ) -> None:
        """A model answering "+8000%" has misread the question.

        Clamping is more honest than rendering a nine-digit figure, but a
        silent clamp would hide that the estimate was unusable.
        """
        maths = _compute(baseline=baseline, revenue_pct=8000.0)
        expected = (
            75 * MILLION * (MAX_ABS_PCT / 100) * horizon_year_fraction(ImpactHorizon.MEDIUM_TERM)
        )
        assert maths.revenue_amount_pkr == pytest.approx(expected)
        assert any("capped" in gap for gap in maths.data_gaps)

    def test_confidence_can_never_reach_certainty(self, baseline: RevenueBaseline) -> None:
        """No screen may show "100% confident" about a forecast."""
        maths = _compute(baseline=baseline, model_confidence=1.0)
        assert maths.confidence <= MAX_CONFIDENCE
        assert maths.confidence < 1.0

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [(None, None), (5.0, 5.0), (-5.0, -5.0), (500.0, MAX_ABS_PCT), (-500.0, -MAX_ABS_PCT)],
    )
    def test_clamp(self, raw: float | None, expected: float | None) -> None:
        assert clamp_pct(raw) == expected

    def test_clamp_rejects_non_numbers(self) -> None:
        assert clamp_pct(float("nan")) is None
        assert clamp_pct(float("inf")) is None

    def test_every_horizon_is_at_most_a_full_year(self) -> None:
        for horizon in ImpactHorizon:
            assert 0 < horizon_year_fraction(horizon) <= 1.0
