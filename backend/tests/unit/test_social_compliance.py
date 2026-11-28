"""The compliance boundary. These tests are the reason it is a boundary.

What is asserted here is not that collection works -- the connector tests
cover that -- but that it cannot happen where it must not: a platform whose
terms forbid automated collection has no code path, a key-gated one stays off
without the key, a refusal disables a watch rather than being retried, and no
table anywhere can hold an engagement metric we never collected.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session, sessionmaker

from app.catalog.social import (
    AUTOMATED_METHODS,
    CREDENTIALED_METHODS,
    PlatformNotCollectableError,
    assert_collectable,
    load_platforms,
    supported_platforms,
)
from app.db.base import Base
from app.db.models import *  # noqa: F403 - registers every table
from app.db.models.business import Business
from app.db.models.enums import BusinessSize, SocialWatchKind, SocialWatchOrigin
from app.db.models.social import SocialCollectionRun, SocialPost, SocialWatch
from app.db.models.user import User
from app.social.base import CollectedItem, Refused, SocialConnector, truncate_on_word
from app.social.collect import collect_watch
from app.social.connectors import CONNECTORS

# Platforms whose terms prohibit scraping, and which are therefore reachable
# only through their own credentialed API. The invariant is not that they are
# switched off -- an operator with a key is entitled to use one -- but that
# they can NEVER be collected without credentials, and never by any method
# that does not involve the platform granting permission.
#
# If one of these ever becomes collectable on a keyless method, that must be a
# deliberate decision with a fresh reading of the terms, not something a
# refactor does quietly. That is what these tests are here to prevent.
CREDENTIAL_ONLY = {
    "facebook",
    "instagram",
    "linkedin",
    "tiktok",
    "twitter_x",
    "reddit",
    "youtube",
}


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        yield db


def _business(db: Session, email: str = "social@example.com") -> Business:
    user = User(email=email, password_hash="x", is_active=True)
    db.add(user)
    db.flush()
    business = Business(
        owner_user_id=user.id,
        name="Watcher",
        category_key="transport",
        city_key="karachi",
        size=BusinessSize.SMALL,
        products_services=[],
        target_customers=[],
        suppliers=[],
    )
    db.add(business)
    db.flush()
    return business


def _watch(db: Session, business: Business, platform: str, kind: SocialWatchKind, value: str):
    watch = SocialWatch(
        business_id=business.id,
        platform=platform,
        kind=kind,
        value=value,
        label=value,
        origin=SocialWatchOrigin.CONFIG,
    )
    db.add(watch)
    db.flush()
    return watch


# --- the registry itself ----------------------------------------------------


class TestRegistry:
    def test_platforms_that_forbid_scraping_are_credential_only(self) -> None:
        """Each is listed, and each needs the platform's own permission.

        "Listed" matters as much as the status: a platform missing from the
        registry is one the UI cannot explain, and silence is the failure
        mode this whole design is built to avoid.
        """
        by_key = {platform.key: platform for platform in load_platforms()}
        for key in CREDENTIAL_ONLY:
            assert key in by_key, f"{key} must be listed, so the UI can explain it"
            platform = by_key[key]
            assert platform.status == "key_required", key
            assert platform.method in CREDENTIALED_METHODS, key
            # It must name the setting that enables it, or nothing ever can.
            assert platform.credential, key
            assert platform.credential_env, key
            # And say where to get one and what it costs or requires.
            assert platform.signup_url, key
            assert platform.credential_note, key

    def test_no_credential_only_platform_is_collectable_without_its_key(self) -> None:
        """The guarantee: no key, no collection. Not for any of them."""
        for key in CREDENTIAL_ONLY:
            with pytest.raises(PlatformNotCollectableError) as caught:
                assert_collectable(key, credentials={})
            assert len(caught.value.reason) > 30

    def test_a_credential_enables_exactly_one_platform(self) -> None:
        """A key for one platform must not switch on another.

        The credentials map is keyed by platform, so a YouTube key cannot
        make X collectable. Facebook and Instagram deliberately share one
        Meta token, which is how Meta issues them.
        """
        assert assert_collectable("youtube", credentials={"youtube": True}).key == "youtube"
        with pytest.raises(PlatformNotCollectableError):
            assert_collectable("twitter_x", credentials={"youtube": True})

    def test_an_unavailable_platform_declares_no_automated_method(self) -> None:
        """The validator that makes `unavailable` mean something."""
        for platform in load_platforms():
            if platform.status == "unavailable":
                assert platform.method not in AUTOMATED_METHODS, platform.key

    def test_every_platform_states_its_basis_and_limitations(self) -> None:
        """A platform cannot be switched on without someone writing down why.

        The prose is what a reader sees when a source shows as unavailable,
        and what an auditor reads when asking on what basis we collected.
        """
        for platform in load_platforms():
            assert len(platform.basis) >= 40, platform.key
            assert len(platform.limitations) >= 20, platform.key
            assert platform.checked_on is not None, platform.key

    def test_search_discovery_is_off_without_a_key(self) -> None:
        with pytest.raises(PlatformNotCollectableError, match="credentials"):
            assert_collectable("search", credentials={})
        # And on with one. The key is the only thing that changes.
        assert assert_collectable("search", credentials={"search": True}).key == "search"

    def test_a_manual_platform_is_never_collected_automatically(self) -> None:
        with pytest.raises(PlatformNotCollectableError, match="manual"):
            assert_collectable("manual")

    def test_supported_platforms_are_exactly_what_has_a_connector(self) -> None:
        """A supported platform with no connector would fail on every poll."""
        for platform in supported_platforms():
            assert platform.key in CONNECTORS, platform.key


# --- what the collector does with a refusal ---------------------------------


class _AlwaysRefuses(SocialConnector):
    platform_key = "mastodon"

    def supports(self, watch: SocialWatch) -> bool:
        return True

    def collect(self, watch: SocialWatch):
        raise Refused("this instance requires authentication for that timeline.")


class TestRefusalHandling:
    def test_a_refused_watch_is_disabled_not_retried(self, session: Session, monkeypatch) -> None:
        """A platform that said no is not asked again on the next tick."""
        business = _business(session)
        watch = _watch(session, business, "mastodon", SocialWatchKind.HASHTAG, "cement")
        monkeypatch.setitem(CONNECTORS, "mastodon", _AlwaysRefuses)

        stats = collect_watch(session, client=None, watch=watch)  # type: ignore[arg-type]

        assert stats.refused == 1
        assert watch.enabled is False
        assert "authentication" in (watch.disabled_reason or "")

    def test_a_refusal_is_recorded_rather_than_silent(self, session: Session, monkeypatch) -> None:
        """A source that stops producing must be a query, not a guess."""
        business = _business(session)
        watch = _watch(session, business, "mastodon", SocialWatchKind.HASHTAG, "cement")
        monkeypatch.setitem(CONNECTORS, "mastodon", _AlwaysRefuses)

        collect_watch(session, client=None, watch=watch)  # type: ignore[arg-type]

        run = session.scalars(select(SocialCollectionRun)).one()
        assert run.status == "refused"
        assert run.note

    def test_a_watch_with_no_credential_disables_itself(self, session: Session) -> None:
        business = _business(session)
        watch = _watch(session, business, "linkedin", SocialWatchKind.FEED, "https://x.test/f")

        stats = collect_watch(session, client=None, watch=watch)  # type: ignore[arg-type]

        assert stats.refused == 1
        assert watch.enabled is False
        # And it says what would make it work, rather than just "no".
        assert "SOCIAL_LINKEDIN_ACCESS_TOKEN" in (watch.disabled_reason or "")

    def test_a_manual_link_is_never_fetched(self, session: Session) -> None:
        """The manual fallback stays manual, which is its whole point."""
        business = _business(session)
        watch = _watch(session, business, "linkedin", SocialWatchKind.LINK, "https://x.test/post")

        stats = collect_watch(session, client=None, watch=watch)  # type: ignore[arg-type]

        assert stats.skipped == 1
        assert stats.collected == 0
        assert watch.enabled is True
        assert session.scalars(select(SocialCollectionRun)).all() == []


# --- what we are allowed to keep -------------------------------------------


class TestStorageLimits:
    def test_no_table_can_hold_an_engagement_metric(self) -> None:
        """Likes, shares and follower counts are not collected anywhere.

        A nullable column for one would invite a future reader to fill it,
        and the only way to fill it would be to guess. So there is no column,
        and this test is what keeps it that way.
        """
        engine = create_engine("sqlite+pysqlite:///:memory:")
        Base.metadata.create_all(engine)
        inspector = inspect(engine)
        banned = {"likes", "shares", "views", "followers", "reactions", "retweets", "upvotes"}

        for table in ("social_posts", "social_findings", "social_watches"):
            columns = {column["name"].lower() for column in inspector.get_columns(table)}
            assert not (columns & banned), f"{table} grew an engagement column"
            assert not any("like_count" in name or "view_count" in name for name in columns)

    def test_an_excerpt_is_truncated_on_a_word_boundary(self) -> None:
        text = "word " * 200
        cut = truncate_on_word(text, 100)
        assert cut is not None
        assert len(cut) <= 101
        assert cut.endswith("…")

    def test_normalising_bounds_the_excerpt_to_the_registry_limit(self) -> None:
        from app.catalog.social import get_platform

        platform = get_platform("mastodon")
        item = CollectedItem(url="https://x.test/1", excerpt="x " * 5000).normalise(platform)
        assert item.excerpt is not None
        assert len(item.excerpt) <= platform.excerpt_chars + 1

    def test_a_missing_date_stays_missing(self) -> None:
        """Never backfilled with now(): that would date old posts as fresh."""
        from app.catalog.social import get_platform

        item = CollectedItem(url="https://x.test/1", posted_at=None).normalise(
            get_platform("mastodon")
        )
        assert item.posted_at is None


# --- tenant isolation at the collection layer -------------------------------


class TestTenantIsolation:
    def test_one_business_cannot_see_another_businesss_unanalysed_posts(
        self, session: Session
    ) -> None:
        """A post found by someone else's watch is not automatically yours."""
        from app.social.collect import unanalysed_posts

        mine = _business(session, "mine@example.com")
        theirs = _business(session, "theirs@example.com")
        their_watch = _watch(session, theirs, "mastodon", SocialWatchKind.HASHTAG, "cement")

        session.add(
            SocialPost(
                platform="mastodon",
                method="public_api",
                url="https://mastodon.test/@a/1",
                url_hash=uuid.uuid4().hex,
                collected_at=datetime.now(UTC),
                discovered_by_watch_id=their_watch.id,
            )
        )
        session.flush()

        assert unanalysed_posts(session, mine.id) == []
        assert len(unanalysed_posts(session, theirs.id)) == 1


# --- the prefilter, and the geography gate behind it ------------------------


class TestPrefilter:
    """The cost guard in front of the model, and what it must not let past."""

    def _vocabulary(self, session: Session):
        from app.db.models.ai import IntelligenceConfig
        from app.social.analyse import business_vocabulary

        business = _business(session, "filter@example.com")
        business.city_key = "karachi"
        config = IntelligenceConfig(
            business_id=business.id,
            version=1,
            is_active=True,
            payload={
                "commodities": [{"name": "high speed diesel", "reason": "largest expense"}],
                "competitors": [
                    {"name": "small fleet owners", "reason": "they compete on price"},
                    {"name": "Indus Logistics Company", "reason": "named rival"},
                ],
            },
            category_keys=["transport"],
            region_keys=["sindh"],
        )
        session.add(config)
        session.flush()
        return business, business_vocabulary(business, config)

    def _post(self, text: str) -> SocialPost:
        return SocialPost(
            platform="mastodon",
            method="public_api",
            url="https://mastodon.test/@a/1",
            url_hash=uuid.uuid4().hex,
            excerpt=text,
            collected_at=datetime.now(UTC),
        )

    def test_a_post_naming_the_business_city_passes(self, session: Session) -> None:
        from app.social.analyse import passes_prefilter

        _, vocabulary = self._vocabulary(session)
        assert passes_prefilter(self._post("Diesel supply disrupted at Karachi port"), vocabulary)

    def test_a_hobby_post_sharing_one_generic_word_is_filtered(self, session: Session) -> None:
        """#bricks on the Fediverse is Lego and architecture photography.

        One topic word must not be enough, or a run pays the model to reject
        a hundred of these one at a time.
        """
        from app.social.analyse import passes_prefilter

        _, vocabulary = self._vocabulary(session)
        assert not passes_prefilter(
            self._post("Found a nice lot of assorted Lego in a thrift store today"), vocabulary
        )

    def test_a_generic_competitor_descriptor_is_not_treated_as_a_name(
        self, session: Session
    ) -> None:
        """ "small fleet owners" must not make every post about a fleet pass."""
        from app.social.analyse import passes_prefilter

        _, vocabulary = self._vocabulary(session)
        assert "fleet" not in vocabulary.named
        assert "indus" in vocabulary.named
        assert not passes_prefilter(
            self._post("Our small fleet of delivery bikes in Berlin"), vocabulary
        )

    def test_a_foreign_story_is_dropped_before_the_model_sees_it(self, session: Session) -> None:
        """The failure the first live run actually produced.

        An Indian fuel levy reads almost exactly like a Pakistani one, and
        the first run told a Karachi haulier that "the Centre" had raised
        its diesel levy. The same geography gate the news tagger uses now
        runs here.
        """
        from app.social.analyse import passes_prefilter

        _, vocabulary = self._vocabulary(session)
        assert not passes_prefilter(
            self._post("Canada raises the diesel levy for road freight operators"), vocabulary
        )
        # ...while a Pakistani story on the same subject is kept.
        assert passes_prefilter(
            self._post("Pakistan raises the diesel levy for road freight operators"), vocabulary
        )

    def test_an_empty_post_is_not_sent_to_the_model(self, session: Session) -> None:
        from app.social.analyse import passes_prefilter

        _, vocabulary = self._vocabulary(session)
        assert not passes_prefilter(self._post("   "), vocabulary)


class TestPostBlock:
    """What the model is shown about each post."""

    def test_the_linked_domain_is_extracted_for_the_model(self) -> None:
        """The country of a policy post is usually decided by its link.

        A live run produced a finding telling a Karachi haulier that "the
        Centre" had raised its diesel levy -- an Indian story whose only tell
        was `english.mathrubhumi.com`, buried mid-text among the spaces
        Mastodon inserts into long URLs. Pulling the domain out and labelling
        it was what let the model get the country right.
        """
        from app.social.analyse import _linked_domains

        assert (
            _linked_domains("revised rates https:// english.mathrubhumi.com/news/m...")
            == "english.mathrubhumi.com"
        )
        assert (
            _linked_domains("Petrol dips https:// dailytimes.com.pk/1583646/petrol-and")
            == "dailytimes.com.pk"
        )
        assert _linked_domains("no links here at all") == ""

    def test_a_post_with_no_date_is_labelled_rather_than_dated(self) -> None:
        from app.social.analyse import _post_block

        post = SocialPost(
            platform="mastodon",
            method="public_api",
            url="https://mastodon.test/@a/1",
            url_hash=uuid.uuid4().hex,
            excerpt="Something happened",
            posted_at=None,
            collected_at=datetime.now(UTC),
        )
        assert "date not published" in _post_block([post])


# --- grouping, and alerting once per report ---------------------------------


class TestEventGrouping:
    """Several posts about one development are one report, and one alert."""

    def _finding(self, business, *, subject, category="competitor_announcement", importance=0.8):
        from app.db.models.enums import FindingStance, ImpactLevel
        from app.db.models.social import SocialFinding

        return SocialFinding(
            business_id=business.id,
            post_id=uuid.uuid4(),
            title=f"post about {subject}",
            platform="mastodon",
            source_url=f"https://mastodon.test/{uuid.uuid4().hex}",
            collected_at=datetime.now(UTC),
            posted_at=datetime.now(UTC),
            summary=f"{subject} announced something",
            subject=subject,
            category=category,
            stance=FindingStance.THREAT,
            impact_level=ImpactLevel.HIGH,
            importance=importance,
        )

    def _prepare(self, session: Session):
        """A business, with the post rows the findings point at."""
        from app.db.models.social import SocialPost

        business = _business(session, "events@example.com")
        return business, SocialPost

    def test_findings_about_one_subject_become_one_report(self, session: Session) -> None:
        from app.social.events import group_findings, recent_events

        business, _ = self._prepare(session)
        for _ in range(3):
            session.add(self._finding(business, subject="Lucky Cement"))
        session.flush()

        stats = group_findings(session, business)

        assert stats.findings_grouped == 3
        events = recent_events(session, business.id)
        assert len(events) == 1
        assert events[0].finding_count == 3

    def test_different_subjects_stay_separate(self, session: Session) -> None:
        from app.social.events import group_findings, recent_events

        business, _ = self._prepare(session)
        session.add(self._finding(business, subject="Lucky Cement"))
        session.add(self._finding(business, subject="Maple Leaf"))
        session.flush()

        group_findings(session, business)

        assert len(recent_events(session, business.id)) == 2

    def test_the_subject_name_is_normalised_into_one_group(self, session: Session) -> None:
        """ "Lucky Cement" and "lucky  cement" are one rival, not two."""
        from app.social.events import group_findings, recent_events

        business, _ = self._prepare(session)
        session.add(self._finding(business, subject="Lucky Cement"))
        session.add(self._finding(business, subject="lucky  cement"))
        session.flush()

        group_findings(session, business)

        assert len(recent_events(session, business.id)) == 1

    def test_one_alert_per_report_however_many_posts(self, session: Session) -> None:
        """The rule the whole table exists for.

        Five posts about one competitor opening one plant is one development.
        Alerting on each would train the reader to ignore alerts, and then
        they miss the sixth that mattered.
        """
        from app.db.models.intelligence import Alert
        from app.social.events import group_findings

        business, _ = self._prepare(session)
        for _ in range(5):
            session.add(self._finding(business, subject="Lucky Cement"))
        session.flush()

        group_findings(session, business)

        assert len(session.scalars(select(Alert)).all()) == 1

    def test_a_growing_report_does_not_alert_again(self, session: Session) -> None:
        from app.db.models.intelligence import Alert
        from app.social.events import group_findings

        business, _ = self._prepare(session)
        session.add(self._finding(business, subject="Lucky Cement"))
        session.flush()
        group_findings(session, business)

        # More posts join the same development later.
        session.add(self._finding(business, subject="Lucky Cement"))
        session.flush()
        group_findings(session, business)

        assert len(session.scalars(select(Alert)).all()) == 1

    def test_a_marginal_finding_does_not_alert(self, session: Session) -> None:
        from app.db.models.intelligence import Alert
        from app.social.events import group_findings

        business, _ = self._prepare(session)
        session.add(self._finding(business, subject="Someone", importance=0.1))
        session.flush()

        group_findings(session, business)

        assert session.scalars(select(Alert)).all() == []

    def test_disagreeing_readings_of_one_development_are_mixed(self, session: Session) -> None:
        """A rival's new plant is demand for a supplier and competition for a
        builder. Flattening that loses the half the reader needed."""
        from app.db.models.enums import FindingStance
        from app.social.events import group_findings, recent_events

        business, _ = self._prepare(session)
        threat = self._finding(business, subject="Lucky Cement")
        chance = self._finding(business, subject="Lucky Cement")
        chance.stance = FindingStance.OPPORTUNITY
        session.add_all([threat, chance])
        session.flush()

        group_findings(session, business)

        assert recent_events(session, business.id)[0].stance is FindingStance.MIXED


class TestCompetitorDiscovery:
    def test_a_generic_descriptor_does_not_become_a_competitor(self) -> None:
        """ "small fleet owners" is true context and an untrackable name."""
        from app.social.competitors import _is_a_name

        assert _is_a_name("Lucky Cement")
        assert _is_a_name("NLC")
        assert not _is_a_name("small fleet owners")
        assert not _is_a_name("local contractors")
        assert not _is_a_name("other small haulage firms in the area")

    def test_discovered_competitors_are_suggestions_not_facts(self, session: Session) -> None:
        """Sharing an industry does not make two firms rivals.

        A name a model read out of a profile is a suggestion for the owner to
        accept, which is exactly what `confirmed = False` means to the rest
        of the product.
        """
        from app.db.models.ai import IntelligenceConfig
        from app.db.models.competitor import Competitor
        from app.social.competitors import discover_from_config

        business = _business(session, "discover@example.com")
        config = IntelligenceConfig(
            business_id=business.id,
            version=1,
            is_active=True,
            payload={
                "competitors": [
                    {"name": "NLC", "reason": "named rival"},
                    {"name": "small fleet owners", "reason": "a category, not a firm"},
                ]
            },
        )
        session.add(config)
        session.flush()

        stats = discover_from_config(session, business, config)

        assert stats.created == 1
        assert stats.skipped == 1
        rival = session.scalars(select(Competitor)).one()
        assert rival.name == "NLC"
        assert rival.confirmed is False
