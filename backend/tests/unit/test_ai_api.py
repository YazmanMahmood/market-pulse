"""The AI endpoints, against a real (SQLite) database.

Two things are being proved. First, isolation: a finding, a configuration, a
run and a tool-call record are all private to one tenant, and addressing
another's by id returns 404 rather than 403 -- a 403 would confirm the id
exists. Second, degradation: with no model configured the conversational
routes return 503 with something the UI can act on, and the rest of the
product keeps working.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import hash_password
from app.db.base import Base
from app.db.models import *  # noqa: F403 - register every table
from app.db.models.ai import (
    BusinessProfile,
    IntelligenceConfig,
    IntelligenceFinding,
    IntelligenceRun,
)
from app.db.models.business import Business
from app.db.models.enums import (
    BusinessSize,
    FindingStance,
    ImpactLevel,
    IntelligenceRunStatus,
)
from app.db.models.user import User
from app.db.session import get_db
from app.main import create_app

PASSWORD = "a-long-enough-password-123"


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'ai.db'}")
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


def make_owner(session: Session, email: str, *, category: str = "construction") -> Business:
    user = User(
        email=email, password_hash=hash_password(PASSWORD), full_name="Owner", is_active=True
    )
    session.add(user)
    session.flush()
    business = Business(
        owner_user_id=user.id,
        name=f"{category.title()} Co",
        category_key=category,
        city_key="lahore",
        size=BusinessSize.SMALL,
        onboarding_completed=True,
    )
    session.add(business)
    session.flush()
    session.add(
        BusinessProfile(
            business_id=business.id,
            industry=category,
            description="Builds houses.",
            operating_cities=["Lahore"],
            major_expenses=["cement", "steel"],
            completeness=0.6,
        )
    )
    session.add(
        IntelligenceConfig(
            business_id=business.id,
            version=1,
            is_active=True,
            payload={"summary": f"Watching the {category} market.", "commodities": []},
            category_keys=[category],
            region_keys=["lahore"],
            monitoring_frequency_hours=12,
        )
    )
    session.commit()
    return business


def make_finding(session: Session, business: Business, **overrides) -> IntelligenceFinding:
    defaults = {
        "business_id": business.id,
        "what_happened": "Cement prices rise in Punjab",
        "who_announced": "Business Recorder",
        "source_name": "Business Recorder",
        "source_url": "https://example.pk/news/cement",
        "evidence": [{"kind": "insight", "url": "https://example.pk/news/cement"}],
        "why_it_matters": "Cement is this builder's largest material cost.",
        "stance": FindingStance.THREAT,
        "impact_level": ImpactLevel.HIGH,
        "confidence": 0.7,
        "dedupe_hash": uuid.uuid4().hex,
    }
    defaults.update(overrides)
    finding = IntelligenceFinding(**defaults)
    session.add(finding)
    session.commit()
    return finding


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


class TestAccessControl:
    def test_findings_require_authentication(self, client):
        assert client.get("/api/v1/ai/findings").status_code == 401

    def test_findings_require_a_business(self, client, factory):
        session = factory()
        session.add(
            User(email="nobody@example.com", password_hash=hash_password(PASSWORD), is_active=True)
        )
        session.commit()
        response = client.get("/api/v1/ai/findings", headers=login(client, "nobody@example.com"))
        assert response.status_code == 404


class TestTenantIsolation:
    def test_one_owner_cannot_see_anothers_findings(self, client, factory):
        session = factory()
        mine = make_owner(session, "mine@example.com")
        theirs = make_owner(session, "theirs@example.com", category="transport")
        make_finding(session, theirs)
        make_finding(session, mine, what_happened="Steel duty cut")

        body = client.get("/api/v1/ai/findings", headers=login(client, "mine@example.com")).json()

        assert body["total"] == 1
        assert body["items"][0]["facts"]["what_happened"] == "Steel duty cut"

    def test_reading_anothers_finding_by_id_is_404_not_403(self, client, factory):
        session = factory()
        make_owner(session, "mine@example.com")
        theirs = make_owner(session, "theirs@example.com", category="transport")
        hidden = make_finding(session, theirs)

        response = client.get(
            f"/api/v1/ai/findings/{hidden.id}", headers=login(client, "mine@example.com")
        )

        # 403 would confirm the id exists, which is itself a cross-tenant leak.
        assert response.status_code == 404

    def test_dismissing_anothers_finding_is_404_and_changes_nothing(self, client, factory):
        session = factory()
        make_owner(session, "mine@example.com")
        theirs = make_owner(session, "theirs@example.com", category="transport")
        hidden = make_finding(session, theirs)

        response = client.post(
            f"/api/v1/ai/findings/{hidden.id}/dismiss", headers=login(client, "mine@example.com")
        )

        assert response.status_code == 404
        check = factory()
        assert check.get(IntelligenceFinding, hidden.id).dismissed_at is None

    def test_runs_are_scoped_to_the_caller(self, client, factory):
        session = factory()
        make_owner(session, "mine@example.com")
        theirs = make_owner(session, "theirs@example.com", category="transport")
        session.add(
            IntelligenceRun(
                business_id=theirs.id,
                status=IntelligenceRunStatus.COMPLETED,
                trigger="scheduled",
                started_at=datetime.now(UTC),
                findings_created=3,
            )
        )
        session.commit()

        body = client.get("/api/v1/ai/runs", headers=login(client, "mine@example.com")).json()

        assert body == []

    def test_configuration_is_the_callers_own(self, client, factory):
        session = factory()
        make_owner(session, "mine@example.com")
        make_owner(session, "theirs@example.com", category="transport")

        body = client.get("/api/v1/ai/config", headers=login(client, "mine@example.com")).json()

        assert body["payload"]["summary"] == "Watching the construction market."


class TestFindingShape:
    def test_facts_and_interpretation_are_separate_objects(self, client, factory):
        """The product's central claim, asserted at the API boundary.

        A client cannot accidentally render the model's reading as the
        publisher's report, because the two never arrive in the same object.
        """
        session = factory()
        business = make_owner(session, "shape@example.com")
        make_finding(session, business)

        item = client.get("/api/v1/ai/findings", headers=login(client, "shape@example.com")).json()[
            "items"
        ][0]

        assert set(item["facts"]) >= {"what_happened", "source_name", "source_url", "evidence"}
        assert set(item["interpretation"]) >= {"why_it_matters", "stance", "producer"}
        assert "why_it_matters" not in item["facts"]
        assert "source_url" not in item["interpretation"]

    def test_reading_a_finding_marks_it_read(self, client, factory):
        session = factory()
        business = make_owner(session, "read@example.com")
        finding = make_finding(session, business)
        headers = login(client, "read@example.com")

        assert client.get(f"/api/v1/ai/findings/{finding.id}", headers=headers).json()["read_at"]
        assert client.get("/api/v1/ai/status", headers=headers).json()["unread_findings"] == 0


class TestDegradation:
    """With LLM_ENABLED=false -- which is how the test suite runs."""

    def test_status_reports_the_model_as_unavailable(self, client, factory):
        session = factory()
        make_owner(session, "status@example.com")

        body = client.get("/api/v1/ai/status", headers=login(client, "status@example.com")).json()

        assert body["llm_enabled"] is False
        assert body["has_profile"] is True
        assert body["has_config"] is True

    def test_regenerating_without_a_model_falls_back_to_the_catalog(self, client, factory):
        """No model is a degradation, not a dead end.

        This used to answer 503 and store nothing, which left the business
        monitored by whatever it already had -- or, on a fresh account, by
        nothing at all. A catalog-derived configuration is weaker than a
        written one and it is a real one; `producer` says which it is so the
        UI can offer to try again.
        """
        session = factory()
        make_owner(session, "regen@example.com")

        response = client.post(
            "/api/v1/ai/config/regenerate", headers=login(client, "regen@example.com")
        )

        assert response.status_code == 200
        body = response.json()
        assert body["producer"] == "catalog-fallback-1"
        assert body["model"] is None
        assert body["is_active"] is True
        # Derived from the catalog, so it has something to actually monitor.
        assert body["category_keys"], "fallback resolved no catalog categories"
        assert body["payload"]["search_terms"], "fallback produced no search terms"

    def test_a_monitoring_run_with_no_model_is_skipped_with_a_reason(self, client, factory):
        session = factory()
        make_owner(session, "monitor@example.com")

        body = client.post(
            "/api/v1/ai/monitor", headers=login(client, "monitor@example.com")
        ).json()

        assert body["status"] == "skipped"
        assert body["note"] == "no model configured"
        assert body["findings_created"] == 0

    def test_onboarding_messages_return_503_rather_than_losing_the_answer(self, client, factory):
        session = factory()
        session.add(
            User(email="new@example.com", password_hash=hash_password(PASSWORD), is_active=True)
        )
        session.commit()
        headers = login(client, "new@example.com")

        assert client.post("/api/v1/ai/onboarding/start", headers=headers).status_code == 200
        response = client.post(
            "/api/v1/ai/onboarding/message", json={"message": "We build houses"}, headers=headers
        )

        assert response.status_code == 503
        assert "form" in response.json()["error"]["message"].lower()


class TestProfileEditing:
    def test_an_edit_updates_the_profile_and_clears_the_skip(self, client, factory):
        session = factory()
        business = make_owner(session, "edit@example.com")
        profile = session.scalars(
            select(BusinessProfile).where(BusinessProfile.business_id == business.id)
        ).one()
        profile.skipped_fields = ["suppliers"]
        session.commit()
        headers = login(client, "edit@example.com")

        body = client.patch(
            "/api/v1/ai/profile",
            json={"suppliers": ["Maple Cement", "Ittehad Steel"]},
            headers=headers,
        ).json()

        assert body["suppliers"] == ["Maple Cement", "Ittehad Steel"]
        assert "suppliers" not in body["skipped_fields"]

    def test_revenue_is_stored_encrypted_and_read_back_for_the_owner(self, client, factory):
        session = factory()
        business = make_owner(session, "money@example.com")
        headers = login(client, "money@example.com")

        body = client.patch(
            "/api/v1/ai/profile", json={"revenue_range": "PKR 50-100 million"}, headers=headers
        ).json()
        assert body["revenue_range"] == "PKR 50-100 million"

        check = factory()
        stored = check.scalars(
            select(BusinessProfile).where(BusinessProfile.business_id == business.id)
        ).one()
        # The figure is not in the row in any readable form.
        assert stored.revenue_sealed is not None
        assert b"50-100" not in stored.revenue_sealed
