"""Intelligence endpoints, against a real (SQLite) database.

The point of this file is the isolation checks. Insights are market-wide and
shared between tenants, but *which* insights reached a business, and the
reasons attached to that match, are private. The tests below assert that one
owner cannot read, enumerate or dismiss another's feed even when holding the
exact insight id.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import hash_password
from app.db.base import Base
from app.db.models import *  # noqa: F403 - register every table
from app.db.models.business import Business, BusinessInput
from app.db.models.enums import (
    BusinessSize,
    DataOrigin,
    ImpactLevel,
    IndicatorKind,
    InsightCategory,
)
from app.db.models.intelligence import IndicatorValue, Insight, InsightMatch, MarketIndicator
from app.db.models.user import User
from app.db.session import get_db
from app.main import create_app

PASSWORD = "a-long-enough-password-123"


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'intel.db'}")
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


def make_owner(session: Session, email: str, *, category: str = "fuel") -> Business:
    user = User(
        email=email,
        password_hash=hash_password(PASSWORD),
        full_name="Owner",
        is_active=True,
    )
    session.add(user)
    session.flush()
    business = Business(
        owner_user_id=user.id,
        name=f"{category.title()} Co",
        category_key=category,
        city_key="karachi",
        size=BusinessSize.SMALL,
        onboarding_completed=True,
    )
    session.add(business)
    session.flush()
    session.add(BusinessInput(business_id=business.id, input_key="petrol", label="Petrol"))
    session.commit()
    return business


def make_insight(session: Session, **overrides) -> Insight:
    defaults = {
        "category": InsightCategory.COST_CHANGE,
        "title": "Petrol price reduced by Rs3 per litre",
        "summary": "OGRA notified new ex-depot prices.",
        "impact_level": ImpactLevel.HIGH,
        "confidence": 0.96,
        "source_name": "Dawn - Business",
        "source_url": "https://dawn.com/news/1",
        "published_at": datetime(2026, 11, 24, tzinfo=UTC),
        "category_key": "fuel",
        "region_keys": [],
        "input_keys": ["petrol"],
        "evidence": [{"source_name": "Dawn - Business", "url": "https://dawn.com/news/1"}],
        "origin": DataOrigin.LIVE,
        "producer": "rules-1",
    }
    defaults.update(overrides)
    insight = Insight(**defaults)
    session.add(insight)
    session.flush()
    return insight


def match(session: Session, insight: Insight, business: Business, relevance: float = 0.9) -> None:
    session.add(
        InsightMatch(
            insight_id=insight.id,
            business_id=business.id,
            relevance=relevance,
            reasons=[{"kind": "industry", "detail": "matches your industry (fuel)"}],
        )
    )
    session.commit()


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


class TestAccessControl:
    def test_feed_requires_authentication(self, client):
        assert client.get("/api/v1/intelligence/feed").status_code == 401

    def test_feed_requires_onboarding(self, client, factory):
        session = factory()
        session.add(
            User(
                email="noshop@x.pk",
                password_hash=hash_password(PASSWORD),
                full_name="No Shop",
                is_active=True,
            )
        )
        session.commit()
        session.close()

        response = client.get("/api/v1/intelligence/feed", headers=login(client, "noshop@x.pk"))
        assert response.status_code == 404
        assert "onboarding" in response.text.lower()


class TestTenantIsolation:
    def test_one_owner_never_sees_anothers_feed(self, client, factory):
        session = factory()
        mine = make_owner(session, "mine@x.pk")
        theirs = make_owner(session, "theirs@x.pk")
        ours = make_insight(session, title="Mine only")
        make_insight(session, title="Theirs only")
        match(session, ours, mine)
        session.close()

        body = client.get("/api/v1/intelligence/feed", headers=login(client, "mine@x.pk")).json()
        assert body["total"] == 1
        assert body["items"][0]["insight"]["title"] == "Mine only"

        other = client.get("/api/v1/intelligence/feed", headers=login(client, "theirs@x.pk")).json()
        assert other["total"] == 0
        assert theirs is not None

    def test_reading_another_tenants_insight_by_id_is_404_not_403(self, client, factory):
        """403 would confirm the id exists, which is itself a leak."""
        session = factory()
        mine = make_owner(session, "mine@x.pk")
        make_owner(session, "theirs@x.pk")
        insight = make_insight(session)
        match(session, insight, mine)
        session.close()

        response = client.get(
            f"/api/v1/intelligence/insights/{insight.id}", headers=login(client, "theirs@x.pk")
        )
        assert response.status_code == 404

    def test_dismissing_another_tenants_insight_is_refused(self, client, factory):
        session = factory()
        mine = make_owner(session, "mine@x.pk")
        make_owner(session, "theirs@x.pk")
        insight = make_insight(session)
        match(session, insight, mine)
        session.close()

        response = client.post(
            f"/api/v1/intelligence/insights/{insight.id}/dismiss",
            headers=login(client, "theirs@x.pk"),
        )
        assert response.status_code == 404

        # And the owner's own match is untouched.
        check = factory()
        stored = check.query(InsightMatch).one()
        assert stored.dismissed_at is None
        check.close()

    def test_an_unknown_insight_id_is_404(self, client, factory):
        session = factory()
        make_owner(session, "mine@x.pk")
        session.close()
        response = client.get(
            f"/api/v1/intelligence/insights/{uuid.uuid4()}", headers=login(client, "mine@x.pk")
        )
        assert response.status_code == 404


class TestFeed:
    def test_items_carry_the_reasons_they_matched(self, client, factory):
        session = factory()
        business = make_owner(session, "mine@x.pk")
        match(session, make_insight(session), business)
        session.close()

        item = client.get("/api/v1/intelligence/feed", headers=login(client, "mine@x.pk")).json()[
            "items"
        ][0]
        assert item["reasons"]
        assert item["insight"]["evidence"]
        assert item["insight"]["origin"] == "live"
        assert item["insight"]["producer"] == "rules-1"

    def test_category_filter(self, client, factory):
        session = factory()
        business = make_owner(session, "mine@x.pk")
        match(session, make_insight(session, category=InsightCategory.COST_CHANGE), business)
        match(
            session,
            make_insight(session, category=InsightCategory.OPPORTUNITY, title="Tender"),
            business,
        )
        session.close()

        headers = login(client, "mine@x.pk")
        body = client.get(
            "/api/v1/intelligence/feed", params={"category": "opportunity"}, headers=headers
        ).json()
        assert body["total"] == 1
        assert body["items"][0]["insight"]["title"] == "Tender"

    def test_dismissed_items_are_hidden_by_default(self, client, factory):
        session = factory()
        business = make_owner(session, "mine@x.pk")
        insight = make_insight(session)
        match(session, insight, business)
        session.close()

        headers = login(client, "mine@x.pk")
        client.post(f"/api/v1/intelligence/insights/{insight.id}/dismiss", headers=headers)
        assert client.get("/api/v1/intelligence/feed", headers=headers).json()["total"] == 0
        assert (
            client.get(
                "/api/v1/intelligence/feed",
                params={"include_dismissed": True},
                headers=headers,
            ).json()["total"]
            == 1
        )

    def test_higher_relevance_sorts_first(self, client, factory):
        session = factory()
        business = make_owner(session, "mine@x.pk")
        match(session, make_insight(session, title="Less"), business, relevance=0.5)
        match(session, make_insight(session, title="More"), business, relevance=0.95)
        session.close()

        items = client.get("/api/v1/intelligence/feed", headers=login(client, "mine@x.pk")).json()[
            "items"
        ]
        assert [item["insight"]["title"] for item in items] == ["More", "Less"]


class TestOpportunities:
    def test_closed_tenders_are_excluded_but_undated_ones_are_kept(self, client, factory):
        session = factory()
        business = make_owner(session, "mine@x.pk")
        match(
            session,
            make_insight(
                session,
                category=InsightCategory.OPPORTUNITY,
                title="Closed",
                opportunity_deadline=date(2020, 1, 1),
            ),
            business,
        )
        match(
            session,
            make_insight(
                session,
                category=InsightCategory.OPPORTUNITY,
                title="Open",
                opportunity_deadline=date(2099, 1, 1),
            ),
            business,
        )
        match(
            session,
            make_insight(session, category=InsightCategory.OPPORTUNITY, title="Undated"),
            business,
        )
        session.close()

        titles = {
            item["insight"]["title"]
            for item in client.get(
                "/api/v1/intelligence/opportunities", headers=login(client, "mine@x.pk")
            ).json()["items"]
        }
        assert titles == {"Open", "Undated"}

    def test_region_filter_reports_the_filtered_total(self, client, factory):
        """Filtering a page in place would leave `total` describing the wrong set."""
        session = factory()
        business = make_owner(session, "mine@x.pk")
        for index in range(3):
            match(
                session,
                make_insight(
                    session,
                    category=InsightCategory.OPPORTUNITY,
                    title=f"Karachi {index}",
                    region_keys=["karachi"],
                ),
                business,
            )
        match(
            session,
            make_insight(
                session,
                category=InsightCategory.OPPORTUNITY,
                title="Lahore",
                region_keys=["lahore"],
            ),
            business,
        )
        session.close()

        body = client.get(
            "/api/v1/intelligence/opportunities",
            params={"region": "karachi"},
            headers=login(client, "mine@x.pk"),
        ).json()
        assert body["total"] == 3
        assert all("Karachi" in item["insight"]["title"] for item in body["items"])

    def test_an_opportunity_never_invents_a_contract_value(self, client, factory):
        session = factory()
        business = make_owner(session, "mine@x.pk")
        match(
            session,
            make_insight(session, category=InsightCategory.OPPORTUNITY, title="Tender"),
            business,
        )
        session.close()

        item = client.get(
            "/api/v1/intelligence/opportunities", headers=login(client, "mine@x.pk")
        ).json()["items"][0]
        assert item["insight"]["estimated_value_pkr"] is None


class TestDashboardAndIndicators:
    def test_dashboard_reports_what_is_actually_known(self, client, factory):
        session = factory()
        business = make_owner(session, "mine@x.pk")
        match(session, make_insight(session), business)
        session.close()

        body = client.get(
            "/api/v1/intelligence/dashboard", headers=login(client, "mine@x.pk")
        ).json()
        assert body["business_name"] == "Fuel Co"
        assert body["unread_count"] == 1
        assert body["counts_by_category"] == [{"category": "cost_change", "count": 1}]

    def test_an_indicator_with_no_data_is_reported_as_pending_with_no_series(self, client, factory):
        """The UI must say 'integration pending', not draw an empty chart."""
        session = factory()
        make_owner(session, "mine@x.pk")
        session.add(
            MarketIndicator(
                key="cpi_yoy",
                label="Inflation",
                kind=IndicatorKind.INFLATION,
                unit="%",
                category_keys=[],
                source_name="PBS",
                is_live=False,
            )
        )
        session.commit()
        session.close()

        indicators = client.get(
            "/api/v1/intelligence/market/indicators", headers=login(client, "mine@x.pk")
        ).json()
        pending = next(item for item in indicators if item["key"] == "cpi_yoy")
        assert pending["is_live"] is False
        assert pending["series"] == []
        assert pending["latest"] is None

    def test_a_live_indicator_reports_its_change_and_source(self, client, factory):
        session = factory()
        make_owner(session, "mine@x.pk")
        indicator = MarketIndicator(
            key="usd_pkr",
            label="USD / PKR",
            kind=IndicatorKind.FX,
            unit="PKR",
            category_keys=[],
            source_name="exchangerate-api.com (interbank reference)",
            source_url="https://open.er-api.com/v6/latest/USD",
            is_live=True,
        )
        session.add(indicator)
        session.flush()
        session.add_all(
            [
                IndicatorValue(
                    indicator_id=indicator.id,
                    observed_on=date(2026, 11, 23),
                    value=275.0,
                    origin=DataOrigin.LIVE,
                ),
                IndicatorValue(
                    indicator_id=indicator.id,
                    observed_on=date(2026, 11, 24),
                    value=276.5,
                    origin=DataOrigin.LIVE,
                ),
            ]
        )
        session.commit()
        session.close()

        indicators = client.get(
            "/api/v1/intelligence/market/indicators", headers=login(client, "mine@x.pk")
        ).json()
        fx = next(item for item in indicators if item["key"] == "usd_pkr")
        assert fx["latest"]["value"] == 276.5
        assert fx["change_absolute"] == 1.5
        assert round(fx["change_percent"], 4) == round(1.5 / 275.0 * 100, 4)
        # Oldest first, ready to plot.
        assert [point["observed_on"] for point in fx["series"]] == ["2026-11-23", "2026-11-24"]
        assert "state bank" not in fx["source_name"].lower()

    def test_indicators_are_filtered_to_the_business_industry(self, client, factory):
        session = factory()
        make_owner(session, "mine@x.pk", category="fuel")
        session.add_all(
            [
                MarketIndicator(
                    key="cement_bag",
                    label="Cement",
                    kind=IndicatorKind.COMMODITY,
                    unit="PKR/bag",
                    category_keys=["construction"],
                    source_name="PBS",
                    is_live=False,
                ),
                MarketIndicator(
                    key="usd_pkr",
                    label="USD / PKR",
                    kind=IndicatorKind.FX,
                    unit="PKR",
                    category_keys=[],
                    source_name="er-api",
                    is_live=True,
                ),
            ]
        )
        session.commit()
        session.close()

        keys = {
            item["key"]
            for item in client.get(
                "/api/v1/intelligence/market/indicators", headers=login(client, "mine@x.pk")
            ).json()
        }
        # Economy-wide indicators reach everyone; cement belongs to construction.
        assert "usd_pkr" in keys
        assert "cement_bag" not in keys
