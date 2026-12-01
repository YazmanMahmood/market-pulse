"""Turning a stated turnover into a number, or refusing to.

This parser is the sole basis for every PKR figure the impact feature shows,
which makes its refusals more important than its successes. A wrong parse
does not produce a wrong rupee figure in one place -- it rescales every
estimate on the dashboard, invisibly, and the reader has no way to tell.
"""

from __future__ import annotations

import pytest

from app.impact.baseline import (
    MAX_PLAUSIBLE_ANNUAL_PKR,
    baseline_from_profile_revenue,
    parse_annual_revenue_pkr,
)

LAKH = 100_000
CRORE = 10_000_000
MILLION = 1_000_000


class TestMagnitudes:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("PKR 12 million", 12 * MILLION),
            ("12m", 12 * MILLION),
            ("12 mn", 12 * MILLION),
            ("2 crore", 2 * CRORE),
            ("2cr", 2 * CRORE),
            ("80 lakh", 80 * LAKH),
            ("80 lac", 80 * LAKH),
            ("1.5 billion", 1_500 * MILLION),
            ("3 arab", 3e9),
        ],
    )
    def test_south_asian_and_international_units(self, raw: str, expected: float) -> None:
        """Answers arrive in crores as readily as in millions."""
        baseline = parse_annual_revenue_pkr(raw)
        assert baseline is not None
        assert baseline.low == pytest.approx(expected)
        assert baseline.high == pytest.approx(expected)

    @pytest.mark.parametrize(
        "raw", ["Rs. 4,50,00,000", "45,000,000", "PKR 45 000 000", "4,50,00,000"]
    )
    def test_digit_grouping_both_conventions(self, raw: str) -> None:
        """`4,50,00,000` and `45,000,000` are the same number."""
        baseline = parse_annual_revenue_pkr(raw)
        assert baseline is not None
        assert baseline.low == pytest.approx(45 * MILLION)


class TestRanges:
    def test_a_range_stays_a_range(self) -> None:
        """Collapsing to a midpoint here would discard the uncertainty."""
        baseline = parse_annual_revenue_pkr("PKR 50-80 million")
        assert baseline is not None
        assert (baseline.low, baseline.high) == (50 * MILLION, 80 * MILLION)
        assert baseline.midpoint == pytest.approx(65 * MILLION)

    def test_an_unqualified_first_number_inherits_the_magnitude(self) -> None:
        """ "50 to 80 million" means fifty million, not fifty rupees."""
        baseline = parse_annual_revenue_pkr("between 50 and 80 million")
        assert baseline is not None
        assert baseline.low == pytest.approx(50 * MILLION)

    def test_an_upper_bound_widens_downward(self) -> None:
        baseline = parse_annual_revenue_pkr("under 10 million")
        assert baseline is not None
        assert baseline.high == pytest.approx(10 * MILLION)
        assert baseline.low < baseline.high
        assert "upper bound" in baseline.note

    def test_a_lower_bound_widens_upward(self) -> None:
        baseline = parse_annual_revenue_pkr("over 50 million")
        assert baseline is not None
        assert baseline.low == pytest.approx(50 * MILLION)
        assert baseline.high > baseline.low
        assert "lower bound" in baseline.note


class TestPeriods:
    def test_a_monthly_figure_is_annualised_and_says_so(self) -> None:
        """Multiplying by twelve is an assumption even when it is obvious."""
        baseline = parse_annual_revenue_pkr("10 lakh a month")
        assert baseline is not None
        assert baseline.low == pytest.approx(10 * LAKH * 12)
        assert "multiplied by 12" in baseline.note

    def test_a_monthly_range_is_annualised_at_both_ends(self) -> None:
        baseline = parse_annual_revenue_pkr("between 10 and 20 lakh a month")
        assert baseline is not None
        assert (baseline.low, baseline.high) == (10 * LAKH * 12, 20 * LAKH * 12)


class TestRefusals:
    """The important half. None means the UI says "Insufficient data"."""

    @pytest.mark.parametrize(
        "raw",
        [
            None,
            "",
            "   ",
            "prefer not to say",
            "confidential",
            "not sure",
            "we would rather not share that",
            "no idea",
            "varies a lot",
            "depends on the season",
        ],
    )
    def test_a_refusal_is_not_a_number(self, raw: str | None) -> None:
        assert parse_annual_revenue_pkr(raw) is None

    def test_a_number_that_is_not_money_is_rejected(self) -> None:
        """ "5 male staff" must not become five million rupees.

        A bare letter suffix inside a longer word is the trap: without the
        guard, the `m` of "male" is read as the millions multiplier.
        """
        assert parse_annual_revenue_pkr("5 male staff") is None

    def test_a_bare_year_is_a_label_not_an_amount(self) -> None:
        assert parse_annual_revenue_pkr("founded in 2019") is None

    def test_a_year_alongside_an_amount_is_ignored(self) -> None:
        baseline = parse_annual_revenue_pkr("revenue in 2024 was 3 crore")
        assert baseline is not None
        assert baseline.low == pytest.approx(3 * CRORE)

    def test_an_implausibly_small_figure_is_rejected(self) -> None:
        """PKR 400 a year is a typo or a different unit, not a turnover."""
        assert parse_annual_revenue_pkr("400") is None

    def test_an_implausibly_large_figure_is_rejected(self) -> None:
        assert parse_annual_revenue_pkr(f"{MAX_PLAUSIBLE_ANNUAL_PKR * 10:.0f}") is None


class TestFromProfile:
    def test_the_stated_range_is_preferred(self) -> None:
        baseline = baseline_from_profile_revenue(
            {"revenue_range": "5 crore", "historical_revenue": ["2 crore"]}
        )
        assert baseline is not None
        assert baseline.low == pytest.approx(5 * CRORE)

    def test_history_is_a_fallback_and_is_labelled(self) -> None:
        """A past year is a weaker basis, so it says that it is one."""
        baseline = baseline_from_profile_revenue(
            {"revenue_range": "prefer not to say", "historical_revenue": ["2023: 2 crore"]}
        )
        assert baseline is not None
        assert baseline.low == pytest.approx(2 * CRORE)
        assert "past year" in baseline.note

    @pytest.mark.parametrize("payload", [None, {}, {"revenue_range": ""}])
    def test_nothing_usable_returns_none(self, payload: dict[str, object] | None) -> None:
        assert baseline_from_profile_revenue(payload) is None

    def test_the_note_quotes_what_the_owner_wrote(self) -> None:
        """So the arithmetic can be checked against the source answer."""
        baseline = baseline_from_profile_revenue({"revenue_range": "around 2 crore"})
        assert baseline is not None
        assert "around 2 crore" in baseline.note
