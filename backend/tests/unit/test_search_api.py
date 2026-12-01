"""Historical search: scopes, facets, ranking and tenant isolation.

The isolation tests come first because search is the one endpoint that
deliberately reads outside the caller's match table. `scope=market` is meant
to return stories this business was never matched to -- so the thing that
has to be proven is that it still cannot return another tenant's *private*
insights, and that neither scope accepts a business id.

The rest pin behaviours that are easy to get subtly wrong and that look like
nothing on a screenshot: a date filter that drops the last day, a facet
count that promises rows the other filters exclude, and an empty
personalised result that does not say whether the market archive is empty
too.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import hash_password
from app.db.base import Base
from app.db.models import *  # noqa: F403 - register every table
from app.db.models.business import Business, BusinessInput
from app.db.models.enums import BusinessSize, DataOrigin, ImpactLevel, InsightCategory, SourceKind
from app.db.models.intelligence import Insight, InsightMatch
from app.db.models.source import Source
from app.db.models.user import User
from app.db.session import get_db
from app.main import create_app

PASSWORD = "a-long-enough-password-123"
SEARCH = "/api/v1/intelligence/search"


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'search.db'}")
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
        email=email, password_hash=hash_password(PASSWORD), full_name="Owner", is_active=True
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


def make_source(session: Session, key: str, name: str, tier: str, **overrides) -> Source:
    defaults = {
        "key": key,
        "name": name,
        "domain": f"{key}.pk",
        "feed_url": f"https://{key}.pk/feed",
        "kind": SourceKind.RSS,
        "tier": tier,
        "enabled": True,
        "consecutive_failures": 0,
        "last_status": 200,
        "last_fetched_at": datetime.now(UTC),
    }
    defaults.update(overrides)
    source = Source(**defaults)
    session.add(source)
    session.flush()
    return source


def make_insight(session: Session, **overrides) -> Insight:
    defaults = {
        "category": InsightCategory.COST_CHANGE,
        "title": "Petrol price reduced by Rs3 per litre",
        "summary": "OGRA notified new ex-depot prices.",
        "impact_level": ImpactLevel.HIGH,
        "confidence": 0.9,
        "source_name": "Dawn - Business",
        "source_url": "https://dawn.com/news/1",
        "published_at": datetime(2026, 11, 24, tzinfo=UTC),
        "category_key": "fuel",
        "event_taxonomy_key": "administered_price_change",
        "region_keys": ["karachi"],
        "input_keys": ["petrol"],
        "evidence": [],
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


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


# ---------------------------------------------------------------------------
# Isolation
# ---------------------------------------------------------------------------


class TestTenantIsolation:
    def test_search_requires_authentication(self, client):
        assert client.get(SEARCH).status_code == 401

    def test_mine_returns_only_what_was_matched_to_the_caller(self, client, factory):
        session = factory()
        mine = make_owner(session, "mine@x.pk")
        make_owner(session, "theirs@x.pk")
        ours = make_insight(session, title="Diesel price raised for mine")
        theirs = make_insight(session, title="Diesel price raised for theirs")
        match(session, ours, mine)
        session.commit()
        theirs_id = str(theirs.id)
        session.close()

        body = client.get(SEARCH, headers=login(client, "mine@x.pk")).json()
        assert [item["insight"]["title"] for item in body["items"]] == [
            "Diesel price raised for mine"
        ]
        assert theirs_id not in response_ids(body)

    def test_market_scope_never_exposes_another_tenants_private_insight(self, client, factory):
        """`scope=market` is meant to reach past the match table. It must
        still not reach rows that belong to one business -- those carry a
        `business_id` and are that tenant's own analysis, not the market's.
        """
        session = factory()
        make_owner(session, "mine@x.pk")
        theirs = make_owner(session, "theirs@x.pk")
        private = make_insight(session, title="Private analysis for theirs", business_id=theirs.id)
        shared = make_insight(session, title="Market wide notification")
        session.commit()
        private_id = str(private.id)
        shared_id = str(shared.id)
        session.close()

        body = client.get(
            SEARCH, params={"scope": "market"}, headers=login(client, "mine@x.pk")
        ).json()
        ids = response_ids(body)
        assert shared_id in ids
        assert private_id not in ids

    def test_no_business_id_parameter_is_accepted(self, client, factory):
        """Extra query parameters are ignored, not honoured. The guard is
        that the business comes from the token; this pins that nothing was
        added later that would read one off the wire."""
        session = factory()
        make_owner(session, "mine@x.pk")
        theirs = make_owner(session, "theirs@x.pk")
        their_insight = make_insight(session, title="Theirs")
        match(session, their_insight, theirs)
        session.commit()
        session.close()

        body = client.get(
            SEARCH,
            params={"business_id": str(theirs.id)},
            headers=login(client, "mine@x.pk"),
        ).json()
        assert body["total"] == 0


def response_ids(body: dict) -> set[str]:
    return {item["insight"]["id"] for item in body["items"]}


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------


class TestFilters:
    @pytest.fixture
    def seeded(self, client, factory):
        session = factory()
        owner = make_owner(session, "owner@x.pk")
        make_source(session, "dawn", "Dawn - Business", "national")
        make_source(session, "fbr", "FBR Notifications", "official")
        make_source(session, "agg", "Aggregator", "aggregator")

        rows = [
            make_insight(
                session,
                title="OGRA raises petrol price by Rs8",
                event_taxonomy_key="administered_price_change",
                published_at=datetime(2026, 11, 20, tzinfo=UTC),
                source_name="Dawn - Business",
            ),
            make_insight(
                session,
                title="Gas supply to industry suspended in Punjab",
                summary="SSGC curtails supply to captive power plants.",
                category=InsightCategory.RISK,
                event_taxonomy_key="utility_interruption",
                category_key="manufacturing",
                region_keys=["punjab", "lahore"],
                input_keys=["gas"],
                published_at=datetime(2026, 11, 22, tzinfo=UTC),
                source_name="FBR Notifications",
            ),
            make_insight(
                session,
                title="Cement dispatches fall 12pc",
                summary="APCMA reports a drop in October offtake.",
                category=InsightCategory.MARKET_TREND,
                event_taxonomy_key="demand_shift",
                category_key="construction",
                region_keys=[],
                input_keys=["cement"],
                published_at=datetime(2026, 11, 25, tzinfo=UTC),
                source_name="Aggregator",
            ),
        ]
        for row in rows:
            match(session, row, owner)
        session.commit()
        session.close()
        return login(client, "owner@x.pk")

    def test_an_unfiltered_search_returns_everything_matched(self, client, seeded):
        body = client.get(SEARCH, headers=seeded).json()
        assert body["total"] == 3
        assert body["scope"] == "mine"

    def test_the_event_taxonomy_filters_across_industries(self, client, seeded):
        """The axis exists for exactly this: one filter, three industries."""
        body = client.get(
            SEARCH, params={"event_type": "utility_interruption"}, headers=seeded
        ).json()
        assert body["total"] == 1
        assert "Gas supply" in body["items"][0]["insight"]["title"]

    def test_several_values_of_one_filter_are_an_or(self, client, seeded):
        body = client.get(
            SEARCH,
            params=[("event_type", "utility_interruption"), ("event_type", "demand_shift")],
            headers=seeded,
        ).json()
        assert body["total"] == 2

    def test_different_filters_are_an_and(self, client, seeded):
        body = client.get(
            SEARCH,
            params={"event_type": "utility_interruption", "category_key": "construction"},
            headers=seeded,
        ).json()
        assert body["total"] == 0

    def test_a_region_filter_matches_any_of_an_insights_regions(self, client, seeded):
        body = client.get(SEARCH, params={"region": "lahore"}, headers=seeded).json()
        assert body["total"] == 1

    def test_source_tier_filters_on_who_published_it(self, client, seeded):
        official = client.get(SEARCH, params={"source_tier": "official"}, headers=seeded).json()
        assert official["total"] == 1
        assert official["items"][0]["source_tier"] == "official"

    def test_every_result_carries_its_sources_standing_and_the_reason(self, client, seeded):
        body = client.get(SEARCH, headers=seeded).json()
        for item in body["items"]:
            assert item["source_credibility"] > 0
            assert item["source_credibility_reason"]

    def test_credibility_sort_puts_the_regulator_above_the_aggregator(self, client, seeded):
        body = client.get(SEARCH, params={"sort": "credibility"}, headers=seeded).json()
        tiers = [item["source_tier"] for item in body["items"]]
        assert tiers == ["official", "national", "aggregator"]

    def test_a_date_range_includes_the_whole_of_its_last_day(self, client, seeded):
        """A reader typing the same date in both boxes means that day. A
        naive `<= date` against a timestamp excludes everything published
        after midnight, which is all of it."""
        body = client.get(
            SEARCH,
            params={"published_from": "2026-11-22", "published_to": "2026-11-22"},
            headers=seeded,
        ).json()
        assert body["total"] == 1
        assert "Gas supply" in body["items"][0]["insight"]["title"]

    def test_an_unknown_filter_value_returns_nothing_rather_than_422(self, client, seeded):
        """A saved link must survive a taxonomy edit. An empty result is
        also what a real key with no rows behind it gives."""
        response = client.get(SEARCH, params={"event_type": "retired_in_v2"}, headers=seeded)
        assert response.status_code == 200
        assert response.json()["total"] == 0

    def test_sorting_oldest_and_newest_are_opposites(self, client, seeded):
        newest = client.get(SEARCH, params={"sort": "newest"}, headers=seeded).json()
        oldest = client.get(SEARCH, params={"sort": "oldest"}, headers=seeded).json()
        assert [i["insight"]["id"] for i in newest["items"]] == list(
            reversed([i["insight"]["id"] for i in oldest["items"]])
        )


# ---------------------------------------------------------------------------
# Text ranking
# ---------------------------------------------------------------------------


class TestTextSearch:
    @pytest.fixture
    def seeded(self, client, factory):
        session = factory()
        owner = make_owner(session, "owner@x.pk")
        make_source(session, "dawn", "Dawn - Business", "national")
        rows = [
            make_insight(session, title="Diesel price raised by Rs8 a litre"),
            make_insight(session, title="Diesel supply to Karachi depots resumes"),
            make_insight(session, title="Sugar price control order issued in Punjab"),
        ]
        for row in rows:
            match(session, row, owner)
        session.commit()
        session.close()
        return login(client, "owner@x.pk")

    def test_a_phrase_matches_by_word_rather_than_literally(self, client, seeded):
        """No headline contains the phrase 'diesel price raised litre' in
        that order; word tokenisation is what makes the query answerable."""
        body = client.get(SEARCH, params={"q": "diesel price"}, headers=seeded).json()
        assert body["total"] >= 1
        assert "Diesel price raised" in body["items"][0]["insight"]["title"]

    def test_the_relevance_cliff_is_reported_rather_than_hidden(self, client, seeded):
        """A short page is a fact about the archive. Returning it silently
        makes it look like a bug; the flag is what distinguishes them."""
        body = client.get(SEARCH, params={"q": "diesel price"}, headers=seeded).json()
        assert body["truncated_by_relevance"] is True
        assert body["total"] < 3

    def test_a_query_nothing_answers_returns_nothing(self, client, seeded):
        body = client.get(SEARCH, params={"q": "shipbuilding"}, headers=seeded).json()
        assert body["total"] == 0
        assert body["items"] == []


# ---------------------------------------------------------------------------
# Facets, and the empty-result disclosure
# ---------------------------------------------------------------------------


class TestFacets:
    @pytest.fixture
    def seeded(self, client, factory):
        session = factory()
        owner = make_owner(session, "owner@x.pk")
        make_source(session, "dawn", "Dawn - Business", "national")
        rows = [
            make_insight(
                session, title="Petrol up", event_taxonomy_key="administered_price_change"
            ),
            make_insight(
                session, title="Diesel up", event_taxonomy_key="administered_price_change"
            ),
            make_insight(
                session,
                title="Strike called",
                event_taxonomy_key="industrial_action",
                category=InsightCategory.RISK,
                category_key="transport",
            ),
        ]
        for row in rows:
            match(session, row, owner)
        session.commit()
        session.close()
        return login(client, "owner@x.pk")

    def test_facets_count_the_unfiltered_set(self, client, seeded):
        facets = client.get(SEARCH, headers=seeded).json()["facets"]
        counts = {item["key"]: item["count"] for item in facets["event_types"]}
        assert counts == {"administered_price_change": 2, "industrial_action": 1}

    def test_a_facet_is_counted_with_its_own_filter_removed(self, client, seeded):
        """The leave-one-out rule. With the filter still applied every
        unselected value counts zero, and the reader is told the other
        options do not exist when they do."""
        facets = client.get(
            SEARCH, params={"event_type": "industrial_action"}, headers=seeded
        ).json()["facets"]
        counts = {item["key"]: item["count"] for item in facets["event_types"]}
        assert counts["administered_price_change"] == 2
        assert counts["industrial_action"] == 1

    def test_another_filter_still_narrows_a_facets_counts(self, client, seeded):
        """Leave-one-out, not leave-all-out: a count must not promise rows
        that the *other* active filters exclude."""
        facets = client.get(SEARCH, params={"category_key": "transport"}, headers=seeded).json()[
            "facets"
        ]
        counts = {item["key"]: item["count"] for item in facets["event_types"]}
        assert counts == {"industrial_action": 1}

    def test_facets_carry_the_taxonomy_label(self, client, seeded):
        facets = client.get(SEARCH, headers=seeded).json()["facets"]
        labels = {item["key"]: item["label"] for item in facets["event_types"]}
        assert labels["industrial_action"] == "Strike, protest or shutdown call"

    def test_an_unclassified_row_is_not_offered_as_a_facet(self, client, factory):
        """'Unclassified' as a clickable filter invites a reader to treat
        the classifier's silence as a category, which it is not."""
        session = factory()
        owner = make_owner(session, "quiet@x.pk")
        row = make_insight(session, title="Background piece", event_taxonomy_key=None)
        match(session, row, owner)
        session.commit()
        session.close()

        facets = client.get(SEARCH, headers=login(client, "quiet@x.pk")).json()["facets"]
        assert facets["event_types"] == []


class TestEmptyResultDisclosure:
    def test_an_empty_personal_search_reports_the_market_archive(self, client, factory):
        """'Nothing happened' and 'nothing reached you' are different facts
        that look identical. This is the number that separates them."""
        session = factory()
        make_owner(session, "owner@x.pk")
        make_insight(session, title="Cement price rises", category_key="construction")
        make_insight(session, title="Cement plant shuts", category_key="construction")
        session.commit()
        session.close()

        body = client.get(SEARCH, headers=login(client, "owner@x.pk")).json()
        assert body["total"] == 0
        assert body["market_total"] == 2

    def test_a_non_empty_search_does_not_pay_for_the_second_pass(self, client, factory):
        session = factory()
        owner = make_owner(session, "owner@x.pk")
        row = make_insight(session, title="Petrol price")
        match(session, row, owner)
        session.commit()
        session.close()

        body = client.get(SEARCH, headers=login(client, "owner@x.pk")).json()
        assert body["total"] == 1
        assert body["market_total"] is None
