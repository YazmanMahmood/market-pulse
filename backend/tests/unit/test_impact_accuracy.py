"""Scoring forecasts against prices collected afterwards.

The point of this module is that the product can be shown to be wrong. These
tests pin the three things that make the score worth reading:

1. A check is measured from the last price observed *before* the forecast,
   and settled by the first one collected *after* it came due. Using any
   other pair would let the score drift with whatever arrived last.
2. A resolved check is never rescored, and a prediction nobody could check
   is recorded as unverifiable rather than dropped. Both rules exist to stop
   the hit rate being flattered.
3. Revenue forecasts are not scored at all, because no actual revenue is
   collected -- so the reported accuracy must never claim to cover them.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.models import *  # noqa: F403 - register every table
from app.db.models.business import Business, BusinessInput, BusinessRegion
from app.db.models.enums import (
    BusinessSize,
    EventDirection,
    ForecastCheckStatus,
    ImpactHorizon,
    ImpactLevel,
    PriceType,
)
from app.db.models.impact import EventImpact, ForecastCheck, SupplyLink
from app.db.models.materials import MaterialPrice, MaterialProduct
from app.db.models.user import User
from app.impact import accuracy, series
from app.impact.accuracy import (
    GRACE_DAYS,
    accuracy_report,
    record_checks,
    resolve_due_checks,
)

NOW = datetime(2026, 6, 1, tzinfo=UTC)


@pytest.fixture
def session(tmp_path):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'accuracy.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as s:
        yield s


def make_business(session, *, category: str = "construction") -> Business:
    """A construction business, because that is the industry with collectors.

    The category is a parameter rather than a constant so the "industry with
    no price sources" case can be exercised against the same helper.
    """
    user = User(email=f"owner-{category}@example.com", password_hash="x", full_name="Owner")
    session.add(user)
    session.flush()
    business = Business(
        owner_user_id=user.id,
        name="Ravi Builders",
        category_key=category,
        city_key="lahore",
        size=BusinessSize.SMALL,
        description="Contractor working on commercial projects in Lahore.",
        products_services=["structural works"],
        suppliers=["Lucky Cement"],
        target_customers=["developers"],
    )
    business.regions.append(BusinessRegion(region_key="punjab"))
    business.inputs.append(BusinessInput(input_key="cement", label="Cement", is_custom=False))
    session.add(business)
    session.flush()
    return business


def make_product(session, *, name: str = "Cement", category: str = "cement") -> MaterialProduct:
    product = MaterialProduct(
        category=category,
        name=name,
        brand="Lucky",
        unit="50kg bag",
        city="lahore",
        identity_key=f"{category}|lucky|{name}|50kg|lahore".lower(),
    )
    session.add(product)
    session.flush()
    return product


def add_price(session, product, *, price: float, at: datetime) -> MaterialPrice:
    row = MaterialPrice(
        product_id=product.id,
        price=price,
        currency="PKR",
        price_type=PriceType.MARKET_RATE,
        source_name="Rate board",
        source_url="https://example.test/rates",
        collected_at=at,
        content_hash=f"{product.id}-{price}-{at.isoformat()}",
    )
    session.add(row)
    session.flush()
    return row


def make_impact(
    session,
    business,
    *,
    horizon: ImpactHorizon = ImpactHorizon.SHORT_TERM,
    analysed_at: datetime = NOW,
) -> EventImpact:
    """An impact row with no finding behind it.

    `finding_id` is not nullable in the schema, but SQLite does not enforce
    the foreign key unless asked, and nothing under test reads the finding.
    Building a whole intelligence run here would test the fixture, not the
    scoring. It is still a fresh id per impact, because the table holds one
    estimate per (business, event) and reusing one would collide.
    """
    impact = EventImpact(
        business_id=business.id,
        finding_id=uuid.uuid4(),
        direction=EventDirection.NEGATIVE,
        severity=ImpactLevel.MEDIUM,
        horizon=horizon,
        reasoning="Cement rates were raised at the mill.",
        confidence=0.5,
        analysed_at=analysed_at,
    )
    session.add(impact)
    session.flush()
    return impact


def add_link(
    session, impact, *, name: str = "Cement", change_pct: float | None = 6.0
) -> SupplyLink:
    link = SupplyLink(impact_id=impact.id, kind="material", name=name, change_pct=change_pct)
    session.add(link)
    session.flush()
    session.refresh(impact)
    return link


class TestRecording:
    def test_a_priced_material_claim_becomes_a_pending_check(self, session) -> None:
        business = make_business(session)
        product = make_product(session)
        add_price(session, product, price=1000.0, at=NOW - timedelta(days=3))
        impact = make_impact(session, business)
        add_link(session, impact, change_pct=6.0)

        assert record_checks(session, business, impact) == 1

        check = session.query(ForecastCheck).one()
        assert check.status is ForecastCheckStatus.PENDING
        assert check.predicted_pct == 6.0
        # Measured from the price that existed when the forecast was made.
        assert float(check.baseline_price) == 1000.0
        assert check.product_id == product.id
        # Short term is 30 days, so it comes due a month out. Normalised
        # because SQLite hands timestamps back without a timezone.
        assert check.due_at.replace(tzinfo=UTC) == NOW + timedelta(days=30)

    def test_the_baseline_is_the_last_price_before_the_forecast(self, session) -> None:
        """A later price must not become the baseline it is measured against."""
        business = make_business(session)
        product = make_product(session)
        add_price(session, product, price=900.0, at=NOW - timedelta(days=10))
        add_price(session, product, price=1000.0, at=NOW - timedelta(days=2))
        add_price(session, product, price=1200.0, at=NOW + timedelta(days=5))
        impact = make_impact(session, business)
        add_link(session, impact)

        record_checks(session, business, impact)

        assert float(session.query(ForecastCheck).one().baseline_price) == 1000.0

    def test_a_claim_with_no_recent_price_is_not_scored(self, session) -> None:
        """A stale baseline would attribute months of drift to one event."""
        business = make_business(session)
        product = make_product(session)
        add_price(session, product, price=1000.0, at=NOW - timedelta(days=400))
        impact = make_impact(session, business)
        add_link(session, impact)

        assert record_checks(session, business, impact) == 0
        assert session.query(ForecastCheck).count() == 0

    def test_a_qualitative_claim_is_not_scored(self, session) -> None:
        business = make_business(session)
        product = make_product(session)
        add_price(session, product, price=1000.0, at=NOW - timedelta(days=3))
        impact = make_impact(session, business)
        add_link(session, impact, change_pct=None)

        assert record_checks(session, business, impact) == 0

    def test_a_material_nobody_collects_a_price_for_is_not_scored(self, session) -> None:
        business = make_business(session)
        make_product(session)
        impact = make_impact(session, business)
        add_link(session, impact, name="Imported Italian marble slab")

        assert record_checks(session, business, impact) == 0

    def test_an_industry_with_no_price_sources_records_nothing(self, session) -> None:
        """Catalog-driven, not construction-specific: no categories, no checks."""
        business = make_business(session, category="technology")
        product = make_product(session)
        add_price(session, product, price=1000.0, at=NOW - timedelta(days=3))
        impact = make_impact(session, business)
        add_link(session, impact)

        assert record_checks(session, business, impact) == 0


class TestResolution:
    def _pending(self, session, *, predicted: float, baseline: float = 1000.0):
        business = make_business(session)
        product = make_product(session)
        add_price(session, product, price=baseline, at=NOW - timedelta(days=3))
        impact = make_impact(session, business)
        add_link(session, impact, change_pct=predicted)
        record_checks(session, business, impact)
        return business, product

    def test_an_observation_after_the_due_date_settles_the_check(self, session) -> None:
        _business, product = self._pending(session, predicted=6.0)
        # Cement actually moved 10%, not the 6% that was forecast.
        due = NOW + timedelta(days=30)
        add_price(session, product, price=1100.0, at=due + timedelta(days=1))

        result = resolve_due_checks(session, now=due + timedelta(days=2))

        assert (result.resolved, result.unverifiable) == (1, 0)
        check = session.query(ForecastCheck).one()
        assert check.status is ForecastCheckStatus.RESOLVED
        assert check.observed_pct == pytest.approx(10.0)
        assert check.absolute_error == pytest.approx(4.0)
        assert check.direction_correct is True

    def test_a_forecast_that_called_the_wrong_way_is_marked_wrong(self, session) -> None:
        _business, product = self._pending(session, predicted=6.0)
        due = NOW + timedelta(days=30)
        add_price(session, product, price=900.0, at=due + timedelta(days=1))

        resolve_due_checks(session, now=due + timedelta(days=2))

        check = session.query(ForecastCheck).one()
        assert check.observed_pct == pytest.approx(-10.0)
        assert check.direction_correct is False
        assert check.absolute_error == pytest.approx(16.0)

    def test_a_price_collected_before_the_due_date_does_not_settle_it(self, session) -> None:
        """The horizon has to elapse, or the check scores a different question."""
        _business, product = self._pending(session, predicted=6.0)
        add_price(session, product, price=1100.0, at=NOW + timedelta(days=5))

        result = resolve_due_checks(session, now=NOW + timedelta(days=31))

        assert (result.resolved, result.still_waiting) == (0, 1)
        assert session.query(ForecastCheck).one().status is ForecastCheckStatus.PENDING

    def test_a_check_waits_through_the_grace_period(self, session) -> None:
        self._pending(session, predicted=6.0)
        due = NOW + timedelta(days=30)

        result = resolve_due_checks(session, now=due + timedelta(days=GRACE_DAYS - 1))

        assert result.still_waiting == 1
        assert session.query(ForecastCheck).one().status is ForecastCheckStatus.PENDING

    def test_an_unobserved_forecast_becomes_unverifiable_not_forgotten(self, session) -> None:
        """Deleting it instead would flatter every number on the page."""
        self._pending(session, predicted=6.0)
        due = NOW + timedelta(days=30)

        result = resolve_due_checks(session, now=due + timedelta(days=GRACE_DAYS + 1))

        assert result.unverifiable == 1
        check = session.query(ForecastCheck).one()
        assert check.status is ForecastCheckStatus.UNVERIFIABLE
        assert check.absolute_error is None
        assert "could not be checked" in (check.note or "")

    def test_a_resolved_check_is_never_rescored(self, session) -> None:
        _business, product = self._pending(session, predicted=6.0)
        due = NOW + timedelta(days=30)
        add_price(session, product, price=1100.0, at=due + timedelta(days=1))
        resolve_due_checks(session, now=due + timedelta(days=2))

        # A later price must not move a score that was already settled.
        add_price(session, product, price=1060.0, at=due + timedelta(days=20))
        again = resolve_due_checks(session, now=due + timedelta(days=30))

        assert again.checked == 0
        assert session.query(ForecastCheck).one().absolute_error == pytest.approx(4.0)

    def test_re_analysing_an_event_does_not_overwrite_a_settled_score(self, session) -> None:
        """Otherwise only the forecasts nobody revisited would ever be graded."""
        business, product = self._pending(session, predicted=6.0)
        due = NOW + timedelta(days=30)
        add_price(session, product, price=1100.0, at=due + timedelta(days=1))
        resolve_due_checks(session, now=due + timedelta(days=2))

        check = session.query(ForecastCheck).one()
        impact = session.get(EventImpact, check.impact_id)
        record_checks(session, business, impact)

        reread = session.query(ForecastCheck).one()
        assert reread.status is ForecastCheckStatus.RESOLVED
        assert reread.absolute_error == pytest.approx(4.0)

    def test_re_analysis_updates_the_pending_claim_rather_than_duplicating_it(
        self, session
    ) -> None:
        """Two rows for one claim would count one prediction twice later."""
        business = make_business(session)
        product = make_product(session)
        add_price(session, product, price=1000.0, at=NOW - timedelta(days=3))
        impact = make_impact(session, business)
        add_link(session, impact, change_pct=6.0)
        record_checks(session, business, impact)

        # What `_write_impact` does on a re-analysis: the links are replaced
        # wholesale, so the check can no longer be found by its link id.
        for link in list(impact.supply_links):
            session.delete(link)
        impact.supply_links.clear()
        session.flush()
        add_link(session, impact, change_pct=7.0)
        record_checks(session, business, impact)

        check = session.query(ForecastCheck).one()
        assert check.predicted_pct == 7.0

    def test_a_flat_forecast_against_a_flat_outcome_counts_as_called(self, session) -> None:
        """Without a dead band a 0.01% drift would count as a confident call."""
        _business, product = self._pending(session, predicted=0.2)
        due = NOW + timedelta(days=30)
        add_price(session, product, price=1001.0, at=due + timedelta(days=1))

        resolve_due_checks(session, now=due + timedelta(days=2))

        assert session.query(ForecastCheck).one().direction_correct is True


class TestReport:
    #: Distinct materials, so each forecast is scored against its own price
    #: series. Near-identical names would all match the first product and
    #: every check would silently measure the same move.
    MATERIALS = (("Cement", "cement"), ("Steel bar", "steel"), ("Floor tile", "tiles"))

    def _scored(self, session, pairs: list[tuple[float, float]]) -> Business:
        """Build `pairs` of (predicted pct, actual pct) as resolved checks."""
        business = make_business(session)
        assert len(pairs) <= len(self.MATERIALS)
        for (predicted, actual), (name, category) in zip(pairs, self.MATERIALS, strict=False):
            product = make_product(session, name=name, category=category)
            add_price(session, product, price=1000.0, at=NOW - timedelta(days=3))
            impact = make_impact(session, business)
            add_link(session, impact, name=name, change_pct=predicted)
            record_checks(session, business, impact)
            due = NOW + timedelta(days=30)
            add_price(
                session,
                product,
                price=1000.0 * (1 + actual / 100.0),
                at=due + timedelta(days=1),
            )
        resolve_due_checks(session, now=NOW + timedelta(days=32))
        return business

    def test_the_track_record_reports_error_and_direction(self, session) -> None:
        business = self._scored(session, [(6.0, 10.0), (-4.0, -5.0), (3.0, -2.0)])

        report = accuracy_report(session, business, "all")

        assert report.has_data is True
        assert report.scored == 3
        # Errors are 4, 1 and 5 points.
        assert report.mean_absolute_error == pytest.approx(10 / 3, abs=1e-3)
        assert report.median_absolute_error == pytest.approx(4.0)
        # Two of three called the direction.
        assert report.direction_hit_rate == pytest.approx(2 / 3, abs=1e-4)

    def test_pending_forecasts_do_not_count_as_misses(self, session) -> None:
        """A 0% hit rate would read as 'always wrong' rather than 'not yet due'."""
        business = make_business(session)
        product = make_product(session)
        add_price(session, product, price=1000.0, at=NOW - timedelta(days=3))
        impact = make_impact(session, business)
        add_link(session, impact)
        record_checks(session, business, impact)

        report = accuracy_report(session, business, "all")

        assert report.has_data is False
        assert (report.scored, report.pending) == (0, 1)
        assert report.direction_hit_rate is None

    def test_the_scope_note_says_revenue_is_not_scored(self, session) -> None:
        business = self._scored(session, [(6.0, 10.0)])

        report = accuracy_report(session, business, "all")

        assert "Revenue and profit estimates are not scored" in report.scope_note

    def test_an_industry_without_price_sources_explains_itself(self, session) -> None:
        business = make_business(session, category="technology")

        report = accuracy_report(session, business, "all")

        assert report.has_data is False
        assert "No input prices are collected for this industry" in report.scope_note

    def test_a_window_scopes_by_when_the_forecast_was_made(self, session) -> None:
        business = self._scored(session, [(6.0, 10.0)])
        # The forecast was made at NOW; a window measured from today must not
        # include it, because NOW is months in the past relative to the clock.
        report = accuracy_report(session, business, "7d")

        assert report.scored == 0


class TestChart:
    def test_predicted_and_observed_come_back_as_two_labelled_series(self, session) -> None:
        business = make_business(session)
        product = make_product(session)
        add_price(session, product, price=1000.0, at=NOW - timedelta(days=3))
        impact = make_impact(session, business)
        add_link(session, impact, change_pct=6.0)
        record_checks(session, business, impact)
        due = NOW + timedelta(days=30)
        add_price(session, product, price=1100.0, at=due + timedelta(days=1))
        resolve_due_checks(session, now=due + timedelta(days=2))

        lines = series.realised_vs_projected(session, business.id, "all")

        assert [line.key for line in lines] == ["predicted", "observed"]
        # The observed line must be labelled observed, or a forecast would be
        # drawn as though it had been measured.
        assert [line.kind for line in lines] == ["estimated", "observed"]
        assert lines[0].points[-1].value == pytest.approx(6.0)
        assert lines[1].points[-1].value == pytest.approx(10.0)

    def test_nothing_scored_draws_no_comparison_at_all(self, session) -> None:
        """One lonely line would imply a comparison that was never made."""
        business = make_business(session)

        assert series.realised_vs_projected(session, business.id, "all") == []

    def test_the_estimate_history_is_separate_from_the_comparison(self, session) -> None:
        business = make_business(session)
        impact = make_impact(session, business)
        impact.revenue_pct = -3.0
        session.flush()

        history = series.cumulative_estimate_series(session, business.id, "all")

        assert [line.kind for line in history] == ["estimated"]
        assert history[0].points[-1].value == pytest.approx(-3.0)
        # And it is not mixed into the predicted-vs-actual chart.
        assert series.realised_vs_projected(session, business.id, "all") == []


def test_scope_note_is_the_shared_constant() -> None:
    """The UI renders it verbatim, so it must not drift between call sites."""
    assert accuracy.AccuracyReport(window="30d").scope_note == accuracy.SCOPE_NOTE
