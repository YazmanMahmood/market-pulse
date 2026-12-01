"""The impact endpoints: what they return, and what they refuse to return.

Two things are checked throughout. First, tenant isolation: no route accepts
a business id, and one owner's report must be a 404 for another owner rather
than a 403 that confirms it exists. Second, that an empty or unpriced state
reaches the client as an explicit "we do not know", never as a zero that
reads like a measurement.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import hash_password
from app.db.base import Base
from app.db.models import *  # noqa: F403 - register every table
from app.db.models.ai import BusinessProfile, IntelligenceFinding
from app.db.models.business import Business, BusinessInput, BusinessRegion
from app.db.models.enums import (
    BusinessSize,
    EstimateBasis,
    EventDirection,
    FindingStance,
    ImpactHorizon,
    ImpactLevel,
    SupplyChainStatus,
)
from app.db.models.impact import EventImpact, SupplyLink
from app.db.models.user import User
from app.db.session import get_db
from app.main import create_app

PASSWORD = "a-long-enough-password-123"


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'impact_api.db'}")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def client(factory) -> Iterator[TestClient]:
    app = create_app()

    def override() -> Iterator[Session]:
        session = factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[get_db] = override
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def make_owner(
    session, email: str, *, name: str = "Indus Freight", revenue: bool = True
) -> Business:
    user = User(email=email, password_hash=hash_password(PASSWORD), full_name="Owner")
    session.add(user)
    session.flush()

    business = Business(
        owner_user_id=user.id,
        name=name,
        category_key="transport",
        city_key="lahore",
        size=BusinessSize.SMALL,
        description="Long-haul freight.",
        products_services=["freight"],
        suppliers=["Attock Petroleum"],
        target_customers=["manufacturers"],
    )
    business.regions.append(BusinessRegion(region_key="punjab"))
    business.inputs.append(BusinessInput(input_key="diesel", label="Diesel", is_custom=False))
    session.add(business)
    session.flush()
    session.add(BusinessProfile(business_id=business.id, industry="road freight"))
    session.flush()
    session.commit()
    return business


def add_impact(
    session,
    business,
    *,
    title: str = "Diesel price raised by 8%",
    revenue_pct: float = -4.0,
    amount: float | None = -740_000.0,
    direction: EventDirection = EventDirection.NEGATIVE,
) -> EventImpact:
    finding = IntelligenceFinding(
        business_id=business.id,
        what_happened=title,
        who_announced="OGRA",
        source_name="OGRA",
        source_url=f"https://ogra.org.pk/{abs(hash(title)) % 100_000}",
        why_it_matters="Diesel is the largest line in a haulier's cost base.",
        happened_on=None,
        stance=FindingStance.THREAT,
        impact_level=ImpactLevel.HIGH,
        dedupe_hash=f"h{abs(hash(title)) % 100_000}",
        evidence=[],
    )
    session.add(finding)
    session.flush()

    impact = EventImpact(
        business_id=business.id,
        finding_id=finding.id,
        direction=direction,
        severity=ImpactLevel.HIGH,
        horizon=ImpactHorizon.MEDIUM_TERM,
        revenue_pct=revenue_pct,
        revenue_pct_low=revenue_pct - 3,
        revenue_pct_high=revenue_pct + 2,
        operating_cost_pct=6.0,
        revenue_amount_pkr=amount,
        revenue_amount_low_pkr=None if amount is None else amount * 1.5,
        revenue_amount_high_pkr=None if amount is None else amount * 0.5,
        estimate_basis=(
            EstimateBasis.OWNER_REVENUE if amount is not None else EstimateBasis.NO_REVENUE_BASELINE
        ),
        baseline_annual_revenue_pkr=75_000_000 if amount is not None else None,
        baseline_note="from '50-100 million'" if amount is not None else None,
        supply_status=SupplyChainStatus.STRAINED,
        delivery_delay_days=2.0,
        scenarios=[
            {"name": "best", "revenue_pct": -1.0, "probability": 0.2, "narrative": "Passed on."},
            {
                "name": "most_likely",
                "revenue_pct": revenue_pct,
                "probability": 0.6,
                "narrative": "Partly absorbed.",
            },
            {
                "name": "worst",
                "revenue_pct": -7.0,
                "probability": 0.2,
                "narrative": "Cannot reprice.",
            },
        ],
        reasoning="Diesel is roughly a third of cost on long routes.",
        assumptions=["Assumed diesel is about a third of cost."],
        recommended_actions=["Reprice the Karachi-Lahore lane."],
        evidence=[{"kind": "finding", "source_url": finding.source_url}],
        data_gaps=[] if amount is not None else ["No annual turnover on file."],
        confidence=0.45,
        model="stub-model",
    )
    session.add(impact)
    session.flush()
    impact.supply_links.append(
        SupplyLink(kind="material", name="Diesel", change_pct=8.0, availability="normal")
    )
    session.commit()
    return impact


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


class TestDashboard:
    def test_totals_are_sums_of_stored_rows(self, client, factory) -> None:
        session = factory()
        business = make_owner(session, "a@example.com")
        add_impact(session, business, title="Diesel up", amount=-500_000.0, revenue_pct=-4.0)
        add_impact(
            session,
            business,
            title="Motorway opened",
            amount=300_000.0,
            revenue_pct=3.0,
            direction=EventDirection.POSITIVE,
        )

        body = client.get("/api/v1/impact/dashboard", headers=login(client, "a@example.com")).json()
        summary = body["summary"]

        assert summary["has_data"] is True
        assert summary["events"] == 2
        assert summary["negative_events"] == 1
        assert summary["positive_events"] == 1
        assert summary["losses"]["amount"] == pytest.approx(-500_000.0)
        assert summary["gains"]["amount"] == pytest.approx(300_000.0)
        assert summary["net"]["amount"] == pytest.approx(-200_000.0)
        # Averaged, not summed: two events at -4% and +3% do not make -1%
        # of a business, they make an average of -0.5%.
        assert summary["average_revenue_pct"] == pytest.approx(-0.5)

    def test_an_empty_dashboard_explains_itself(self, client, factory) -> None:
        """No analysed events must read as "nothing yet", not as zero loss."""
        session = factory()
        make_owner(session, "empty@example.com")

        body = client.get(
            "/api/v1/impact/dashboard", headers=login(client, "empty@example.com")
        ).json()

        assert body["summary"]["has_data"] is False
        assert body["summary"]["events"] == 0
        assert body["note"]
        assert body["events"] == []

    def test_without_a_turnover_money_is_null_and_the_reason_is_given(
        self, client, factory
    ) -> None:
        """Null is not zero, and the client is told which it is."""
        session = factory()
        business = make_owner(session, "nomoney@example.com")
        add_impact(session, business, amount=None)

        body = client.get(
            "/api/v1/impact/dashboard", headers=login(client, "nomoney@example.com")
        ).json()
        summary = body["summary"]

        assert summary["has_data"] is True
        assert summary["money_available"] is False
        assert summary["money_unavailable_reason"]
        assert summary["net"]["amount"] is None
        # The percentage estimate survives; only the rupee figure is absent.
        assert summary["average_revenue_pct"] == pytest.approx(-4.0)

    def test_a_partial_total_says_how_many_events_it_covers(self, client, factory) -> None:
        """Summing across priced and unpriced events would count the
        unpriced ones as zero."""
        session = factory()
        business = make_owner(session, "partial@example.com")
        add_impact(session, business, title="Priced", amount=-500_000.0)
        add_impact(session, business, title="Unpriced", amount=None)

        body = client.get(
            "/api/v1/impact/dashboard", headers=login(client, "partial@example.com")
        ).json()
        net = body["summary"]["net"]

        assert net["priced_events"] == 1
        assert net["unpriced_events"] == 1
        assert net["complete"] is False

    def test_coverage_reports_unanalysed_events(self, client, factory) -> None:
        session = factory()
        business = make_owner(session, "cover@example.com")
        add_impact(session, business)
        session.add(
            IntelligenceFinding(
                business_id=business.id,
                what_happened="Something else happened",
                source_name="Dawn",
                source_url="https://dawn.com/x",
                why_it_matters="Possibly relevant to freight.",
                stance=FindingStance.NEUTRAL,
                impact_level=ImpactLevel.LOW,
                dedupe_hash="pending-1",
                evidence=[],
            )
        )
        session.commit()

        body = client.get(
            "/api/v1/impact/dashboard", headers=login(client, "cover@example.com")
        ).json()

        assert body["summary"]["coverage"] == {"findings": 2, "analysed": 1, "pending": 1}


class TestFactsAndEstimatesStaySeparate:
    def test_an_event_report_splits_collected_from_projected(self, client, factory) -> None:
        """The product's central distinction, visible on the wire."""
        session = factory()
        business = make_owner(session, "split@example.com")
        add_impact(session, business)

        body = client.get(
            "/api/v1/impact/events", headers=login(client, "split@example.com")
        ).json()
        report = body[0]

        # Collected: copied from the stored finding.
        assert report["facts"]["source_url"].startswith("https://ogra.org.pk/")
        assert report["facts"]["source_name"] == "OGRA"
        assert "revenue_pct" not in report["facts"]

        # Projected: everything the model concluded, with its uncertainty.
        estimate = report["estimate"]
        assert estimate["revenue_pct"] == pytest.approx(-4.0)
        assert estimate["confidence"] == pytest.approx(0.45)
        assert estimate["revenue_pct_low"] < estimate["revenue_pct_high"]
        assert estimate["reasoning"]
        assert estimate["assumptions"]
        assert estimate["analysed_at"]
        assert len(estimate["scenarios"]) == 3

    def test_the_money_basis_is_always_stated(self, client, factory) -> None:
        """A client must not render a figure without knowing where it came from."""
        session = factory()
        business = make_owner(session, "basis@example.com")
        add_impact(session, business, amount=-500_000.0)

        body = client.get(
            "/api/v1/impact/events", headers=login(client, "basis@example.com")
        ).json()

        assert body[0]["estimate"]["estimate_basis"] == "owner_revenue"
        assert body[0]["estimate"]["baseline_note"]


class TestCharts:
    def test_observed_and_estimated_series_are_separate_buckets(self, client, factory) -> None:
        """So a client cannot concatenate a forecast onto a measurement."""
        session = factory()
        business = make_owner(session, "charts@example.com")
        add_impact(session, business)

        body = client.get(
            "/api/v1/impact/charts", headers=login(client, "charts@example.com")
        ).json()

        assert set(body) == {
            "commodities",
            "events",
            "projection",
            "cumulative_estimate",
            "realised_vs_projected",
        }
        for item in body["projection"]:
            assert item["kind"] == "estimated"
        for item in body["cumulative_estimate"]:
            assert item["kind"] == "estimated"
        for item in body["events"]:
            assert item["kind"] == "observed"
        # The forecast-vs-actual bucket is the one place both kinds appear,
        # and each line still has to say which it is.
        for item in body["realised_vs_projected"]:
            assert item["kind"] in {"observed", "estimated"}

    def test_the_projection_carries_a_scenario_band(self, client, factory) -> None:
        session = factory()
        business = make_owner(session, "band@example.com")
        add_impact(session, business)

        body = client.get("/api/v1/impact/charts", headers=login(client, "band@example.com")).json()

        assert {item["key"] for item in body["projection"]} == {"worst", "most_likely", "best"}
        for item in body["projection"]:
            assert item["points"]
            assert item["source"]

    @pytest.mark.parametrize("window", ["7d", "30d", "3m", "6m", "1y", "all"])
    def test_every_advertised_window_is_accepted(self, client, factory, window: str) -> None:
        session = factory()
        business = make_owner(session, f"w{window}@example.com")
        add_impact(session, business)

        response = client.get(
            f"/api/v1/impact/dashboard?window={window}",
            headers=login(client, f"w{window}@example.com"),
        )
        assert response.status_code == 200
        assert response.json()["summary"]["window"] == window

    def test_an_unknown_window_is_rejected(self, client, factory) -> None:
        session = factory()
        make_owner(session, "badwindow@example.com")
        response = client.get(
            "/api/v1/impact/dashboard?window=42y",
            headers=login(client, "badwindow@example.com"),
        )
        assert response.status_code == 422


class TestIsolation:
    def test_one_owner_cannot_read_anothers_report(self, client, factory) -> None:
        """404, not 403: a 403 would confirm the id exists."""
        session = factory()
        mine = make_owner(session, "mine@example.com", name="Indus Freight")
        theirs = make_owner(session, "theirs@example.com", name="Other Haulage")
        add_impact(session, mine, title="Mine")
        other = add_impact(session, theirs, title="Theirs")

        response = client.get(
            f"/api/v1/impact/events/{other.id}", headers=login(client, "mine@example.com")
        )
        assert response.status_code == 404

    def test_each_owner_sees_only_their_own_events(self, client, factory) -> None:
        session = factory()
        mine = make_owner(session, "a1@example.com", name="Indus Freight")
        theirs = make_owner(session, "b1@example.com", name="Other Haulage")
        add_impact(session, mine, title="Diesel up for me")
        add_impact(session, theirs, title="Something for them")

        body = client.get("/api/v1/impact/events", headers=login(client, "a1@example.com")).json()

        assert len(body) == 1
        assert body[0]["facts"]["what_happened"] == "Diesel up for me"

    def test_totals_do_not_leak_across_tenants(self, client, factory) -> None:
        session = factory()
        mine = make_owner(session, "a2@example.com", name="Indus Freight")
        theirs = make_owner(session, "b2@example.com", name="Other Haulage")
        add_impact(session, mine, title="Mine", amount=-100_000.0)
        add_impact(session, theirs, title="Theirs", amount=-900_000.0)

        body = client.get(
            "/api/v1/impact/dashboard", headers=login(client, "a2@example.com")
        ).json()

        assert body["summary"]["events"] == 1
        assert body["summary"]["net"]["amount"] == pytest.approx(-100_000.0)

    def test_anonymous_access_is_refused(self, client) -> None:
        assert client.get("/api/v1/impact/dashboard").status_code == 401


class TestAnalyse:
    def test_without_a_model_it_says_so_rather_than_failing(self, client, factory) -> None:
        """The suite runs with LLM_ENABLED=false, which is the degraded path."""
        session = factory()
        make_owner(session, "analyse@example.com")

        response = client.post(
            "/api/v1/impact/analyse", json={}, headers=login(client, "analyse@example.com")
        )

        assert response.status_code == 200
        body = response.json()
        assert body["stored"] == 0
        assert "model" in (body["note"] or "")


class TestAccuracy:
    """The track record, and the honesty constraints around reporting it."""

    def test_no_forecasts_yet_is_not_a_zero_percent_hit_rate(self, client, factory) -> None:
        """A 0% would read as 'always wrong' rather than 'nothing scored yet'."""
        session = factory()
        make_owner(session, "acc-empty@example.com")

        body = client.get(
            "/api/v1/impact/accuracy", headers=login(client, "acc-empty@example.com")
        ).json()

        assert body["has_data"] is False
        assert body["direction_hit_rate"] is None
        assert body["mean_absolute_error"] is None
        assert body["scored"] == 0

    def test_the_scope_note_states_what_is_not_measured(self, client, factory) -> None:
        session = factory()
        make_owner(session, "acc-scope@example.com")

        body = client.get(
            "/api/v1/impact/accuracy", headers=login(client, "acc-scope@example.com")
        ).json()

        assert body["scope_note"]
        assert "checks" in body

    def test_the_dashboard_carries_the_track_record(self, client, factory) -> None:
        """So accuracy cannot be fetched at a different moment to the figures."""
        session = factory()
        business = make_owner(session, "acc-dash@example.com")
        add_impact(session, business)

        body = client.get(
            "/api/v1/impact/dashboard", headers=login(client, "acc-dash@example.com")
        ).json()

        assert "accuracy" in body
        assert body["accuracy"]["window"] == "30d"
        assert body["accuracy"]["scope_note"]

    @pytest.mark.parametrize("window", ["7d", "30d", "3m", "6m", "1y", "all"])
    def test_every_window_is_accepted(self, client, factory, window) -> None:
        session = factory()
        make_owner(session, f"acc-{window}@example.com")

        response = client.get(
            f"/api/v1/impact/accuracy?window={window}",
            headers=login(client, f"acc-{window}@example.com"),
        )

        assert response.status_code == 200
        assert response.json()["window"] == window

    def test_accuracy_needs_a_business(self, client, factory) -> None:
        """A user who has not onboarded gets a 404, not an empty track record."""
        session = factory()
        user = User(
            email="acc-none@example.com",
            password_hash=hash_password(PASSWORD),
            full_name="No Business",
        )
        session.add(user)
        session.commit()

        response = client.get(
            "/api/v1/impact/accuracy", headers=login(client, "acc-none@example.com")
        )

        assert response.status_code == 404
