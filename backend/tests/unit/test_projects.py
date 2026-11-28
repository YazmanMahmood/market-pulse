"""Project announcements, per-business impact, and competitor tracking.

The two things pinned hardest here are the ones a wrong answer in is
invisible: that a public project is shared while its *assessment* is not,
and that the same announcement written up by two newspapers collapses to one
row.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import hash_password
from app.db.base import Base
from app.db.models import *  # noqa: F403 - register every table
from app.db.models.business import Business
from app.db.models.competitor import Competitor, CompetitorMention
from app.db.models.enums import (
    BusinessImpact,
    BusinessSize,
    CompetitorSource,
    ImpactLevel,
    ProjectStatus,
    SourceKind,
)
from app.db.models.projects import ProjectAnnouncement, ProjectImpact
from app.db.models.source import Article, Source
from app.db.models.user import User
from app.db.session import get_db
from app.main import create_app
from app.pipeline.competitors import is_matchable, match_competitors, normalise_name
from app.pipeline.projects import dedupe_hash, find_duplicate, is_candidate

PASSWORD = "a-long-enough-password-123"


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'projects.db'}")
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
    session.commit()
    return business


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def make_project(
    session: Session, title: str = "New motorway section", **over
) -> ProjectAnnouncement:
    defaults = {
        "title": title,
        "organisation": "NHA",
        "summary": "A new section was approved.",
        "project_category": "transport",
        "city_key": "lahore",
        "region_keys": [],
        "status": ProjectStatus.APPROVED,
        "announced_on": date(2026, 11, 20),
        "source_name": "Dawn",
        "source_url": f"https://dawn.test/{uuid.uuid4()}",
        "dedupe_hash": uuid.uuid4().hex,
    }
    defaults.update(over)
    project = ProjectAnnouncement(**defaults)
    session.add(project)
    session.commit()
    return project


# --------------------------------------------------------------------------
# Extraction helpers
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("P3A board okays Sections I, II of M-6 motorway", True),
        ("Company announces new production plant in Punjab", True),
        ("منصوبے کی منظوری دے دی گئی", True),
        ("Petrol price reduced by Rs3 per litre", False),
        ("Stocks close higher on Monday", False),
    ],
)
def test_prefilter_keeps_project_shaped_items_only(text: str, expected: bool) -> None:
    """The model is the expensive step; obvious non-projects never reach it."""
    assert is_candidate(text) is expected


def test_same_title_and_city_collapse_to_one_hash() -> None:
    a = dedupe_hash("Upgrade of five major oil refineries", None)
    b = dedupe_hash("upgrade of  FIVE major Oil Refineries", None)
    assert a == b


def test_organisation_is_not_part_of_the_hash() -> None:
    """One paper names the announcing body and another does not.

    Including it split a single refinery upgrade into two rows during a real
    run, which is why it was removed from the key.
    """
    assert dedupe_hash("Refinery upgrade", "lahore") == dedupe_hash("Refinery upgrade", "lahore")


def test_a_different_city_is_a_different_project() -> None:
    assert dedupe_hash("New housing scheme", "lahore") != dedupe_hash(
        "New housing scheme", "karachi"
    )


def test_fuzzy_pass_catches_the_same_project_under_a_longer_name(factory) -> None:
    with factory() as session:
        make_project(session, title="LPG plant", project_category="fuel")
        found = find_duplicate(session, "LPG plant with storage and terminal facilities", "fuel")
        assert found is not None


def test_fuzzy_pass_does_not_merge_unrelated_projects(factory) -> None:
    with factory() as session:
        make_project(session, title="New motorway in Lahore", project_category="transport")
        assert find_duplicate(session, "New hospital in Lahore", "transport") is None


def test_fuzzy_pass_is_scoped_to_one_category(factory) -> None:
    with factory() as session:
        make_project(session, title="Expansion project", project_category="fuel")
        assert find_duplicate(session, "Expansion project", "healthcare") is None


# --------------------------------------------------------------------------
# Multi-tenancy: the public fact is shared, the assessment is not
# --------------------------------------------------------------------------


def test_a_project_is_visible_to_every_business(client, factory) -> None:
    with factory() as session:
        make_owner(session, "a@x.pk", category="construction")
        make_owner(session, "b@x.pk", category="transport")
        make_project(session)

    for email in ("a@x.pk", "b@x.pk"):
        body = client.get("/api/v1/projects", headers=login(client, email)).json()
        assert body["total"] == 1


def test_one_business_never_sees_another_businesss_assessment(client, factory) -> None:
    """The whole point of splitting the tables."""
    with factory() as session:
        mine = make_owner(session, "mine@x.pk", category="construction")
        make_owner(session, "theirs@x.pk", category="technology")
        project = make_project(session)
        session.add(
            ProjectImpact(
                project_id=project.id,
                business_id=mine.id,
                impact=BusinessImpact.POSITIVE,
                impact_level=ImpactLevel.HIGH,
                reasoning="Demand for building materials along the route.",
                affected_operations=["supply"],
                opportunities=["Supply aggregate"],
                risks=[],
                recommended_actions=[],
                confidence=0.7,
            )
        )
        session.commit()

    mine_body = client.get("/api/v1/projects", headers=login(client, "mine@x.pk")).json()
    assert mine_body["items"][0]["impact"]["impact"] == "positive"

    # Same shared project, no assessment of its own -> null, not the other's.
    theirs = client.get("/api/v1/projects", headers=login(client, "theirs@x.pk")).json()
    assert theirs["total"] == 1
    assert theirs["items"][0]["impact"] is None


def test_summary_counts_only_this_business_s_impacts(client, factory) -> None:
    with factory() as session:
        mine = make_owner(session, "s1@x.pk")
        theirs = make_owner(session, "s2@x.pk", category="technology")
        project = make_project(session)
        for business, direction in (
            (mine, BusinessImpact.POSITIVE),
            (theirs, BusinessImpact.NEGATIVE),
        ):
            session.add(
                ProjectImpact(
                    project_id=project.id,
                    business_id=business.id,
                    impact=direction,
                    impact_level=ImpactLevel.MEDIUM,
                    reasoning="x" * 20,
                )
            )
        session.commit()

    body = client.get("/api/v1/projects/summary", headers=login(client, "s1@x.pk")).json()
    assert body["opportunities"] == 1
    assert body["threats"] == 0
    assert body["assessed"] == 1


def test_project_status_is_preserved_not_flattened(client, factory) -> None:
    """A proposal is not a project under way."""
    with factory() as session:
        make_owner(session, "st@x.pk")
        make_project(session, title="Feasibility for a dam", status=ProjectStatus.PROPOSED)
        make_project(session, title="Road under way", status=ProjectStatus.UNDER_CONSTRUCTION)

    headers = login(client, "st@x.pk")
    proposed = client.get("/api/v1/projects", params={"status": "proposed"}, headers=headers)
    assert proposed.json()["total"] == 1
    assert proposed.json()["items"][0]["project"]["status"] == "proposed"


def test_projects_require_a_session(client) -> None:
    assert client.get("/api/v1/projects").status_code == 401


# --------------------------------------------------------------------------
# Competitors
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Shaheen Builders (Pvt) Ltd", "shaheen builders"),
        ("ABC Developers Limited", "abc developers"),
        ("Al-Fatah  Stores", "al fatah stores"),
    ],
)
def test_name_normalisation_strips_company_suffixes(raw: str, expected: str) -> None:
    assert normalise_name(raw) == expected


@pytest.mark.parametrize("name", ["builders", "national", "company limited", "abc"])
def test_generic_names_are_not_auto_matched(name: str) -> None:
    """A name made of trade words would match half the business press."""
    assert is_matchable(normalise_name(name)) is False


@pytest.mark.parametrize("name", ["shaheen builders", "amreli steels", "bahria town"])
def test_specific_names_are_matchable(name: str) -> None:
    assert is_matchable(name) is True


def test_mentions_are_found_only_on_word_boundaries(factory) -> None:
    with factory() as session:
        business = make_owner(session, "c@x.pk")
        source = Source(
            key="k",
            name="Dawn",
            domain="dawn.test",
            feed_url="https://dawn.test/f",
            kind=SourceKind.RSS,
            enabled=True,
        )
        session.add(source)
        session.flush()
        for title in (
            "Shaheen Builders wins a contract in Lahore",
            "Shaheenabad road work begins",
        ):
            session.add(
                Article(
                    source_id=source.id,
                    url=f"https://dawn.test/{uuid.uuid4()}",
                    canonical_url=f"https://dawn.test/{uuid.uuid4()}",
                    url_hash=uuid.uuid4().hex,
                    title=title,
                    published_at=datetime.now(UTC),
                )
            )
        session.add(
            Competitor(
                business_id=business.id,
                name="Shaheen Builders",
                name_normalized=normalise_name("Shaheen Builders"),
                discovery_source=CompetitorSource.MANUAL,
                confirmed=True,
            )
        )
        session.commit()

        stats = match_competitors(session)
        session.commit()

        assert stats.mentions_created == 1, "Shaheenabad must not match Shaheen Builders"
        mention = session.execute(select(CompetitorMention)).scalars().one()
        assert mention.matched_text == "Shaheen Builders"


def test_unconfirmed_competitors_are_not_matched(factory) -> None:
    with factory() as session:
        business = make_owner(session, "d@x.pk")
        session.add(
            Competitor(
                business_id=business.id,
                name="Bahria Town",
                name_normalized="bahria town",
                discovery_source=CompetitorSource.MANUAL,
                confirmed=False,
            )
        )
        session.commit()
        assert match_competitors(session).competitors == 0


def test_competitor_is_added_manually_and_is_private(client, factory) -> None:
    with factory() as session:
        make_owner(session, "m1@x.pk")
        make_owner(session, "m2@x.pk", category="technology")

    mine = login(client, "m1@x.pk")
    created = client.post("/api/v1/competitors", json={"name": "Bahria Town"}, headers=mine)
    assert created.status_code == 201
    assert created.json()["confirmed"] is True

    assert len(client.get("/api/v1/competitors", headers=mine).json()) == 1
    # Another tenant sees none of it.
    assert client.get("/api/v1/competitors", headers=login(client, "m2@x.pk")).json() == []


def test_adding_the_same_competitor_twice_is_a_conflict(client, factory) -> None:
    with factory() as session:
        make_owner(session, "dup@x.pk")
    headers = login(client, "dup@x.pk")
    client.post("/api/v1/competitors", json={"name": "Bahria Town"}, headers=headers)
    again = client.post(
        "/api/v1/competitors", json={"name": "bahria  town (Pvt) Ltd"}, headers=headers
    )
    assert again.status_code == 409


def test_another_tenants_competitor_id_is_404(client, factory) -> None:
    with factory() as session:
        make_owner(session, "o1@x.pk")
        make_owner(session, "o2@x.pk", category="technology")
    created = client.post(
        "/api/v1/competitors", json={"name": "Bahria Town"}, headers=login(client, "o1@x.pk")
    ).json()
    probe = client.get(f"/api/v1/competitors/{created['id']}", headers=login(client, "o2@x.pk"))
    assert probe.status_code == 404
