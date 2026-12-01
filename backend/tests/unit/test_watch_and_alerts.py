"""Watch topics, the industry-gate exception, and rule-driven alerts.

The two properties worth protecting here are both about restraint.

The **gate exception** is the first time anything in this product shows a
reader a story outside their industry. It is allowed only for a named
organisation in a headline, and the tests below pin both halves -- a
keyword must not cross, and a company named only in the summary must not
either -- because loosening either one silently turns the feed back into
the thing the gate was written against.

**One insight produces at most one alert**, and a rule's daily cap is
counted from the alerts themselves. Without the first, two overlapping
rules interrupt twice about one event; without the second, a counter reset
reopens the floodgate.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import hash_password
from app.db.base import Base
from app.db.models import *  # noqa: F403 - register every table
from app.db.models.business import Business, BusinessInput
from app.db.models.enums import (
    AlertChannel,
    BusinessSize,
    DataOrigin,
    ImpactLevel,
    InsightCategory,
    WatchKind,
    WatchOrigin,
)
from app.db.models.intelligence import Alert, Insight, InsightMatch
from app.db.models.user import User
from app.db.models.watch import AlertRule, WatchTopic
from app.db.session import get_db
from app.intelligence import alerting
from app.intelligence import watchlist as service
from app.main import create_app
from app.matching.relevance import BusinessProfile, match_business, score

PASSWORD = "a-long-enough-password-123"


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'watch.db'}")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def session(factory) -> Iterator[Session]:
    db = factory()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def client(factory) -> Iterator[TestClient]:
    app = create_app()

    def override() -> Iterator[Session]:
        db = factory()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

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
        name="Owner Co",
        category_key=category,
        city_key="karachi",
        size=BusinessSize.SMALL,
        onboarding_completed=True,
    )
    session.add(business)
    session.flush()
    session.add(BusinessInput(business_id=business.id, input_key="diesel", label="Diesel"))
    session.commit()
    return business


def make_insight(session: Session, **overrides) -> Insight:
    defaults = {
        "category": InsightCategory.COST_CHANGE,
        "title": "Diesel price raised by Rs8",
        "summary": "OGRA notified new ex-depot prices.",
        "impact_level": ImpactLevel.HIGH,
        "confidence": 0.9,
        "source_name": "Dawn - Business",
        "source_url": f"https://dawn.com/news/{uuid.uuid4()}",
        "published_at": datetime.now(UTC),
        "category_key": "fuel",
        "event_taxonomy_key": "administered_price_change",
        "region_keys": [],
        "input_keys": ["diesel"],
        "evidence": [],
        "origin": DataOrigin.LIVE,
        "producer": "rules-1",
    }
    defaults.update(overrides)
    insight = Insight(**defaults)
    session.add(insight)
    session.flush()
    return insight


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


# ---------------------------------------------------------------------------
# Normalisation and scanning
# ---------------------------------------------------------------------------


class TestScanning:
    def test_a_term_matches_as_a_whole_phrase_only(self, session) -> None:
        """The same standalone rule the catalog scanner uses: a watched
        'sand' must not fire on 'thousand'."""
        business = make_owner(session, "a@x.pk")
        service.add_topic(session, business.id, kind=WatchKind.KEYWORD, label="sand")
        session.commit()

        watchlist = service.Watchlist.load(session, business.id)
        assert watchlist.scan("Sand prices rise in Karachi", None)
        assert not watchlist.scan("A thousand tonnes shipped", None)

    def test_a_hyphenated_headline_matches_a_spaced_term(self, session) -> None:
        business = make_owner(session, "b@x.pk")
        service.add_topic(session, business.id, kind=WatchKind.SUPPLIER, label="Agha Steel")
        session.commit()

        watchlist = service.Watchlist.load(session, business.id)
        assert watchlist.scan("Agha-Steel announces expansion", None)

    def test_nothing_is_expanded_or_inferred(self, session) -> None:
        """An abbreviation is a different term. The limitation is deliberate
        and is better than a synonym table nobody can audit."""
        business = make_owner(session, "c@x.pk")
        service.add_topic(session, business.id, kind=WatchKind.SUPPLIER, label="Pakistan State Oil")
        session.commit()

        watchlist = service.Watchlist.load(session, business.id)
        assert not watchlist.scan("PSO raises depot stocks", None)
        assert watchlist.scan("Pakistan State Oil raises depot stocks", None)

    def test_a_term_that_is_too_short_is_refused_with_a_reason(self, session) -> None:
        business = make_owner(session, "d@x.pk")
        with pytest.raises(service.WatchlistError, match="too short"):
            # Two characters. Three is the floor, the same one the catalog
            # scanner uses, so "oil" is accepted and "pk" is not.
            service.add_topic(session, business.id, kind=WatchKind.KEYWORD, label="pk")

    def test_adding_the_same_term_twice_is_idempotent(self, session) -> None:
        """What an owner does after typing a name and seeing nothing happen
        is type it again."""
        business = make_owner(session, "e@x.pk")
        first = service.add_topic(session, business.id, kind=WatchKind.SUPPLIER, label="Attock")
        second = service.add_topic(session, business.id, kind=WatchKind.SUPPLIER, label="attock ")
        session.commit()
        assert first.id == second.id

    def test_an_owner_entry_survives_a_configuration_rebuild(self, session) -> None:
        business = make_owner(session, "f@x.pk")
        service.add_topic(session, business.id, kind=WatchKind.COMPETITOR, label="Hascol")
        service.add_topic(
            session,
            business.id,
            kind=WatchKind.COMPETITOR,
            label="Shell Pakistan",
            origin=WatchOrigin.GENERATED,
        )
        session.commit()

        service.sync_generated(session, business.id, {WatchKind.COMPETITOR: ["Total Parco"]})
        session.commit()

        terms = {
            (topic.term, topic.origin)
            for topic in session.scalars(
                select(WatchTopic).where(WatchTopic.business_id == business.id)
            ).all()
        }
        assert ("hascol", WatchOrigin.OWNER) in terms
        assert ("total parco", WatchOrigin.GENERATED) in terms
        assert not any(term == "shell pakistan" for term, _ in terms)

    def test_a_person_adding_a_generated_term_promotes_it(self, session) -> None:
        """The promotion is what stops the next rebuild from deleting an
        entry a person deliberately kept."""
        business = make_owner(session, "g@x.pk")
        service.sync_generated(session, business.id, {WatchKind.COMPETITOR: ["Hascol"]})
        session.commit()

        service.add_topic(session, business.id, kind=WatchKind.COMPETITOR, label="Hascol")
        session.commit()

        service.sync_generated(session, business.id, {WatchKind.COMPETITOR: []})
        session.commit()

        remaining = session.scalars(
            select(WatchTopic).where(WatchTopic.business_id == business.id)
        ).all()
        assert [topic.term for topic in remaining] == ["hascol"]
        assert remaining[0].origin is WatchOrigin.OWNER


# ---------------------------------------------------------------------------
# The industry gate, and its one exception
# ---------------------------------------------------------------------------


class TestIndustryGate:
    def test_a_watched_company_in_the_headline_crosses_the_gate(self, session) -> None:
        business = make_owner(session, "cross@x.pk", category="fuel")
        service.add_topic(session, business.id, kind=WatchKind.SUPPLIER, label="Agha Steel")
        session.commit()

        insight = make_insight(
            session,
            title="Agha Steel commissions new rolling mill",
            category_key="manufacturing",
            input_keys=[],
        )
        result = score(BusinessProfile.load(session, business), insight)
        assert result.matched
        detail = " ".join(reason["detail"] for reason in result.reasons)
        assert "outside your industry" in detail
        assert "Agha Steel" in detail

    def test_a_watched_keyword_does_not_cross_the_gate(self, session) -> None:
        """Subject matter is not an instruction. 'diesel' in a hospital
        story is the coincidence the gate exists for."""
        business = make_owner(session, "kw@x.pk", category="fuel")
        service.add_topic(session, business.id, kind=WatchKind.KEYWORD, label="diesel")
        session.commit()

        insight = make_insight(
            session,
            title="Hospital generators run on diesel during outage",
            category_key="healthcare",
            input_keys=[],
        )
        assert not score(BusinessProfile.load(session, business), insight).matched

    def test_a_company_named_only_in_the_summary_does_not_cross(self, session) -> None:
        """Requiring the headline is what keeps the exception narrow: a
        company mentioned in passing is how a feed fills with noise."""
        business = make_owner(session, "sum@x.pk", category="fuel")
        service.add_topic(session, business.id, kind=WatchKind.SUPPLIER, label="Agha Steel")
        session.commit()

        insight = make_insight(
            session,
            title="Rolling mills report a slow quarter",
            summary="Agha Steel was among those reporting lower dispatches.",
            category_key="manufacturing",
            input_keys=[],
        )
        assert not score(BusinessProfile.load(session, business), insight).matched

    def test_a_watched_term_raises_relevance_inside_the_industry(self, session) -> None:
        business = make_owner(session, "boost@x.pk", category="fuel")
        plain = make_insight(session, title="Diesel price raised by Rs8")
        before = score(BusinessProfile.load(session, business), plain).relevance

        service.add_topic(session, business.id, kind=WatchKind.COMPETITOR, label="Hascol")
        session.commit()
        named = make_insight(session, title="Hascol raises diesel price by Rs8")
        after = score(BusinessProfile.load(session, business), named).relevance
        assert after > before

    def test_a_match_records_that_the_watch_fired(self, session) -> None:
        """A watch that never fires is the thing an owner most needs to see,
        and the counter is the only way to tell it from a quiet market."""
        business = make_owner(session, "count@x.pk")
        topic = service.add_topic(session, business.id, kind=WatchKind.COMPETITOR, label="Hascol")
        insight = make_insight(session, title="Hascol raises diesel price by Rs8")
        session.commit()

        match_business(session, business, [insight])
        session.commit()
        session.refresh(topic)
        assert topic.match_count == 1
        assert topic.last_matched_at is not None


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------


def add_rule(session: Session, business: Business, **overrides) -> AlertRule:
    defaults = {
        "business_id": business.id,
        "name": f"rule-{uuid.uuid4().hex[:6]}",
        "enabled": True,
        "channel": AlertChannel.IN_APP,
        "min_impact": ImpactLevel.HIGH,
        "event_taxonomy_keys": [],
        "categories": [],
        "region_keys": [],
        "input_keys": [],
        "requires_watch_topic": False,
        "max_per_day": 10,
    }
    defaults.update(overrides)
    rule = AlertRule(**defaults)
    session.add(rule)
    session.flush()
    return rule


def add_match(session: Session, business: Business, insight: Insight) -> None:
    session.add(
        InsightMatch(insight_id=insight.id, business_id=business.id, relevance=0.9, reasons=[])
    )
    session.flush()


class TestRuleEvaluation:
    def test_an_empty_filter_does_not_filter(self, session) -> None:
        """The only reading under which a rule created with nothing filled
        in does something useful."""
        business = make_owner(session, "empty@x.pk")
        rule = add_rule(session, business)
        insight = make_insight(session)
        assert alerting.evaluate_rule(rule, insight, watch_labels=[]).fired

    def test_impact_below_the_floor_does_not_fire(self, session) -> None:
        business = make_owner(session, "floor@x.pk")
        rule = add_rule(session, business, min_impact=ImpactLevel.CRITICAL)
        insight = make_insight(session, impact_level=ImpactLevel.HIGH)
        assert not alerting.evaluate_rule(rule, insight, watch_labels=[]).fired

    def test_the_event_axis_is_what_makes_the_rule_expressible(self, session) -> None:
        """'Any supply disruption' could not be written before the taxonomy
        existed, because every industry named the concept differently."""
        business = make_owner(session, "axis@x.pk")
        rule = add_rule(session, business, event_taxonomy_keys=["supply_shortage"])
        shortage = make_insight(session, event_taxonomy_key="supply_shortage")
        price = make_insight(session, event_taxonomy_key="administered_price_change")
        assert alerting.evaluate_rule(rule, shortage, watch_labels=[]).fired
        assert not alerting.evaluate_rule(rule, price, watch_labels=[]).fired

    def test_requiring_a_watch_topic_narrows_to_named_parties(self, session) -> None:
        business = make_owner(session, "narrow@x.pk")
        rule = add_rule(session, business, requires_watch_topic=True)
        insight = make_insight(session)
        assert not alerting.evaluate_rule(rule, insight, watch_labels=[]).fired
        assert alerting.evaluate_rule(rule, insight, watch_labels=["Hascol"]).fired

    def test_a_fired_rule_explains_every_clause_that_matched(self, session) -> None:
        business = make_owner(session, "why@x.pk")
        rule = add_rule(
            session,
            business,
            event_taxonomy_keys=["administered_price_change"],
            input_keys=["diesel"],
        )
        verdict = alerting.evaluate_rule(rule, make_insight(session), watch_labels=[])
        kinds = {reason["kind"] for reason in verdict.reasons}
        assert {"impact", "event", "input"} <= kinds


class TestAlertPasses:
    def test_a_pass_raises_one_alert_per_matched_insight(self, session) -> None:
        business = make_owner(session, "pass@x.pk")
        add_rule(session, business)
        insight = make_insight(session)
        add_match(session, business, insight)
        session.commit()

        stats = alerting.run_for_business(session, business)
        session.commit()
        assert stats.raised == 1
        assert session.scalar(select(Alert.title).where(Alert.business_id == business.id))

    def test_running_twice_does_not_alert_twice(self, session) -> None:
        """Idempotence is keyed on the alert's own existence, not a
        watermark: a re-run must cost a query and produce nothing."""
        business = make_owner(session, "twice@x.pk")
        add_rule(session, business)
        add_match(session, business, make_insight(session))
        session.commit()

        alerting.run_for_business(session, business)
        session.commit()
        second = alerting.run_for_business(session, business)
        session.commit()
        assert second.raised == 0

    def test_two_matching_rules_still_interrupt_only_once(self, session) -> None:
        business = make_owner(session, "once@x.pk")
        add_rule(session, business, name="broad")
        add_rule(session, business, name="narrow", input_keys=["diesel"])
        add_match(session, business, make_insight(session))
        session.commit()

        stats = alerting.run_for_business(session, business)
        session.commit()
        assert stats.raised == 1

    def test_the_daily_cap_suppresses_rather_than_floods(self, session) -> None:
        business = make_owner(session, "cap@x.pk")
        add_rule(session, business, max_per_day=2)
        for index in range(5):
            add_match(session, business, make_insight(session, title=f"Diesel story {index}"))
        session.commit()

        stats = alerting.run_for_business(session, business)
        session.commit()
        assert stats.raised == 2
        assert stats.capped == 3

    def test_an_old_match_is_not_alerted_on(self, session) -> None:
        """`LOOKBACK` is what stops a first run, or a re-match after a
        profile edit, from alerting on a year of archive at once."""
        business = make_owner(session, "old@x.pk")
        add_rule(session, business)
        insight = make_insight(session)
        session.add(
            InsightMatch(
                insight_id=insight.id,
                business_id=business.id,
                relevance=0.9,
                reasons=[],
                created_at=datetime.now(UTC) - timedelta(days=30),
            )
        )
        session.commit()

        assert alerting.run_for_business(session, business).raised == 0

    def test_a_business_with_no_rules_raises_nothing(self, session) -> None:
        business = make_owner(session, "norules@x.pk")
        add_match(session, business, make_insight(session))
        session.commit()
        assert alerting.run_for_business(session, business).raised == 0

    def test_an_undeliverable_channel_still_produces_the_row(self, session) -> None:
        """Losing the alert as well as the delivery would be the worse
        failure. The row says which channel was asked for and why it did
        not go out."""
        business = make_owner(session, "email@x.pk")
        add_rule(session, business, channel=AlertChannel.EMAIL)
        add_match(session, business, make_insight(session))
        session.commit()

        alerting.run_for_business(session, business)
        session.commit()
        alert = session.scalar(select(Alert).where(Alert.business_id == business.id))
        assert alert is not None
        assert alert.delivered_at is None
        assert "no provider configured" in (alert.failure_reason or "")


# ---------------------------------------------------------------------------
# The API
# ---------------------------------------------------------------------------


class TestApi:
    def test_watchlist_requires_authentication(self, client) -> None:
        assert client.get("/api/v1/watchlist").status_code == 401

    def test_a_topic_round_trips(self, client, factory) -> None:
        session = factory()
        make_owner(session, "api@x.pk")
        session.close()
        headers = login(client, "api@x.pk")

        created = client.post(
            "/api/v1/watchlist",
            json={"kind": "supplier", "label": "Attock Refinery", "notify": True},
            headers=headers,
        )
        assert created.status_code == 201, created.text
        assert created.json()["term"] == "attock refinery"

        listed = client.get("/api/v1/watchlist", headers=headers).json()
        assert listed["active_count"] == 1
        assert listed["max_topics"] == service.MAX_ACTIVE_TOPICS

    def test_a_short_term_is_refused_with_an_explanation(self, client, factory) -> None:
        session = factory()
        make_owner(session, "short@x.pk")
        session.close()

        response = client.post(
            "/api/v1/watchlist",
            json={"kind": "keyword", "label": "pk"},
            headers=login(client, "short@x.pk"),
        )
        assert response.status_code == 409
        assert "too short" in response.text

    def test_one_owner_cannot_touch_anothers_topic(self, client, factory) -> None:
        session = factory()
        mine = make_owner(session, "mine@x.pk")
        theirs = make_owner(session, "theirs@x.pk")
        topic = service.add_topic(
            session, theirs.id, kind=WatchKind.SUPPLIER, label="Their Supplier"
        )
        session.commit()
        topic_id = str(topic.id)
        assert mine.id != theirs.id
        session.close()

        headers = login(client, "mine@x.pk")
        # 404 rather than 403: a 403 confirms the id exists.
        assert client.delete(f"/api/v1/watchlist/{topic_id}", headers=headers).status_code == 404
        assert (
            client.patch(
                f"/api/v1/watchlist/{topic_id}", json={"active": False}, headers=headers
            ).status_code
            == 404
        )

    def test_a_rule_round_trips_and_reports_deliverability(self, client, factory) -> None:
        session = factory()
        make_owner(session, "rules@x.pk")
        session.close()
        headers = login(client, "rules@x.pk")

        created = client.post(
            "/api/v1/alert-rules",
            json={
                "name": "Any supply disruption",
                "event_taxonomy_keys": ["supply_shortage", "supply_shortage"],
                "channel": "email",
            },
            headers=headers,
        )
        assert created.status_code == 201, created.text
        body = created.json()
        # Deduplicated: the same key twice behaves identically and reads as
        # a bug to whoever opens the rule next.
        assert body["event_taxonomy_keys"] == ["supply_shortage"]
        assert body["channel_can_deliver"] is False

    def test_two_rules_cannot_share_a_name(self, client, factory) -> None:
        session = factory()
        make_owner(session, "dup@x.pk")
        session.close()
        headers = login(client, "dup@x.pk")

        payload = {"name": "Fuel moves"}
        assert client.post("/api/v1/alert-rules", json=payload, headers=headers).status_code == 201
        clash = client.post("/api/v1/alert-rules", json=payload, headers=headers)
        assert clash.status_code == 409

    def test_evaluate_now_lets_a_new_rule_be_tried_immediately(self, client, factory) -> None:
        session = factory()
        business = make_owner(session, "try@x.pk")
        add_match(session, business, make_insight(session))
        session.commit()
        session.close()
        headers = login(client, "try@x.pk")

        client.post("/api/v1/alert-rules", json={"name": "Everything"}, headers=headers)
        body = client.post("/api/v1/alerts/evaluate", headers=headers).json()
        assert body["total"] == 1
        assert body["unread"] == 1
        assert body["items"][0]["rule_name"] == "Everything"
        assert body["items"][0]["reasons"]

    def test_marking_read_clears_the_unread_count(self, client, factory) -> None:
        session = factory()
        business = make_owner(session, "read@x.pk")
        add_rule(session, business, name="Everything")
        add_match(session, business, make_insight(session))
        session.commit()
        session.close()
        headers = login(client, "read@x.pk")

        client.post("/api/v1/alerts/evaluate", headers=headers)
        after = client.post("/api/v1/alerts/read-all", headers=headers).json()
        assert after["unread"] == 0

    def test_one_owner_never_sees_anothers_alerts(self, client, factory) -> None:
        session = factory()
        theirs = make_owner(session, "theirs@x.pk")
        make_owner(session, "mine@x.pk")
        add_rule(session, theirs, name="Everything")
        add_match(session, theirs, make_insight(session))
        session.commit()
        session.close()

        client.post("/api/v1/alerts/evaluate", headers=login(client, "theirs@x.pk"))
        mine = client.get("/api/v1/alerts", headers=login(client, "mine@x.pk")).json()
        assert mine["total"] == 0
