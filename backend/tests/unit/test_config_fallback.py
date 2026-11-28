"""Every business gets a monitoring configuration, model or no model.

The failure this exists to prevent: Groq is unreachable, or the key is
missing, or the reply does not validate twice running, and the business is
left with no configuration at all. No configuration means no catalog keys to
query, no regions to scope by and no search terms to match on -- the
monitoring that onboarding described never runs, and nothing on screen says
why.

The fallback is a worse configuration than a written one. It is generic to
the industry rather than specific to the business. It is also a real one,
derived from the catalog and the owner's own answers, and `producer` records
which of the two is in use so the difference is never invisible.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.models import *  # noqa: F403 - register every table
from app.db.models.ai import IntelligenceConfig
from app.db.models.business import Business, BusinessInput, BusinessRegion
from app.db.models.enums import BusinessSize
from app.db.models.user import User
from app.intelligence.config import (
    FALLBACK_PRODUCER,
    PRODUCER,
    ConfigUnavailableError,
    IntelligencePlan,
    generate_config,
)
from app.intelligence.fallback import FALLBACK_FREQUENCY_HOURS, build_fallback_payload
from app.providers.llm import LLMError
from app.providers.llm.base import LLMClient, LLMResponse

PASSWORD_HASH = "x"


@pytest.fixture
def session(tmp_path):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'fallback.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as s:
        yield s


def make_business(session, *, category: str = "construction") -> Business:
    user = User(email="owner@example.com", password_hash=PASSWORD_HASH, full_name="Owner")
    session.add(user)
    session.flush()

    business = Business(
        owner_user_id=user.id,
        name="Indus Builders",
        category_key=category,
        city_key="lahore",
        size=BusinessSize.SMALL,
        description="Builds and pours its own slabs.",
        products_services=["slab pouring", "structural concrete"],
        suppliers=["Lucky Cement"],
        target_customers=["developers"],
    )
    business.regions.append(BusinessRegion(region_key="punjab"))
    business.inputs.append(BusinessInput(input_key="cement", label="Cement", is_custom=False))
    session.add(business)
    session.flush()
    return business


class _DisabledClient(LLMClient):
    @property
    def is_enabled(self) -> bool:
        return False

    def complete(self, request):  # pragma: no cover - never reached
        raise AssertionError("a disabled client was called")

    def complete_with_tools(self, request, tools):  # pragma: no cover
        raise AssertionError("a disabled client was called")


class _BrokenClient(LLMClient):
    """Enabled, and fails every call. The outage case."""

    def __init__(self) -> None:
        self.calls = 0

    @property
    def is_enabled(self) -> bool:
        return True

    def complete(self, request):
        self.calls += 1
        raise LLMError("upstream is on fire")

    def complete_with_tools(self, request, tools):  # pragma: no cover
        raise AssertionError("not used")


class _GarbageClient(_BrokenClient):
    """Enabled, and answers something that does not validate."""

    def complete(self, request):
        self.calls += 1
        return LLMResponse(data={"summary": "too short"}, model="stub")


class TestPayload:
    def test_it_validates_against_the_real_plan_schema(self, session) -> None:
        """The fallback goes through the same gate the model's reply does."""
        business = make_business(session)
        plan = IntelligencePlan.model_validate(build_fallback_payload(business, None))

        assert len(plan.summary) >= 20
        assert plan.catalog_category_keys == ["construction"]
        assert set(plan.catalog_region_keys) == {"lahore", "punjab"}
        assert plan.monitoring_frequency_hours == FALLBACK_FREQUENCY_HOURS

    def test_it_has_something_to_actually_monitor(self, session) -> None:
        """A configuration with empty lists is the bug wearing a disguise."""
        plan = IntelligencePlan.model_validate(build_fallback_payload(make_business(session), None))

        assert plan.commodities, "no commodities to watch"
        assert plan.search_terms, "no search terms, so nothing can ever match"
        assert plan.government_departments, "no bodies being watched"

    def test_the_owners_own_answers_come_first(self, session) -> None:
        """What makes it specific to anyone at all.

        The input the owner ticked and the products they named are the only
        business-specific material available without a model, so they lead
        the lists that get truncated.
        """
        plan = IntelligencePlan.model_validate(build_fallback_payload(make_business(session), None))

        assert plan.commodities[0].name == "Cement"
        assert "Indus Builders" in plan.search_terms
        assert "slab pouring" in plan.search_terms

    def test_every_watched_item_carries_a_reason(self, session) -> None:
        """A list of names nobody can check is not a configuration."""
        plan = IntelligencePlan.model_validate(build_fallback_payload(make_business(session), None))

        for section in (plan.commodities, plan.government_departments, plan.threats):
            for item in section:
                assert len(item.reason) >= 5

    def test_the_summary_says_it_is_a_stand_in(self, session) -> None:
        """Otherwise the owner cannot tell it from a considered one."""
        plan = IntelligencePlan.model_validate(build_fallback_payload(make_business(session), None))
        assert "not available" in plan.summary

    def test_an_unmapped_business_still_gets_a_configuration(self, session) -> None:
        """Onboarding could not place it in the catalog; it is still a tenant.

        There is no category to draw on, so the result is thin -- but it
        exists, it validates, and it carries the owner's own words.
        """
        business = make_business(session, category="unmapped")
        plan = IntelligencePlan.model_validate(build_fallback_payload(business, None))

        assert plan.catalog_category_keys == []
        assert "Indus Builders" in plan.search_terms


class TestGenerateConfig:
    def test_no_model_configured_stores_the_fallback(self, session) -> None:
        business = make_business(session)
        config = generate_config(session, business, client=_DisabledClient())

        assert config.producer == FALLBACK_PRODUCER
        assert config.model is None
        assert config.is_active is True
        assert config.category_keys == ["construction"]

    def test_a_failing_model_stores_the_fallback(self, session) -> None:
        """An outage degrades the configuration; it does not remove it."""
        business = make_business(session)
        client = _BrokenClient()

        config = generate_config(session, business, client=client)

        # Still retried first -- the fallback is the second answer, not the
        # first one reached for.
        assert client.calls == 2
        assert config.producer == FALLBACK_PRODUCER

    def test_a_reply_that_never_validates_stores_the_fallback(self, session) -> None:
        business = make_business(session)
        client = _GarbageClient()

        config = generate_config(session, business, client=client)

        assert client.calls == 2
        assert config.producer == FALLBACK_PRODUCER

    def test_allow_fallback_false_still_raises(self, session) -> None:
        """For a caller that genuinely wants the model or nothing."""
        business = make_business(session)
        with pytest.raises(ConfigUnavailableError):
            generate_config(session, business, client=_DisabledClient(), allow_fallback=False)

    def test_the_fallback_is_superseded_by_a_real_one(self, session) -> None:
        """The whole point of recording `producer`.

        A business configured during an outage must end up with the written
        configuration once the model is back, with exactly one active version
        and the history intact.
        """
        business = make_business(session)
        first = generate_config(session, business, client=_DisabledClient())
        assert first.producer == FALLBACK_PRODUCER

        payload = build_fallback_payload(business, None)
        payload["summary"] = "A written configuration for this specific business, at last."

        class _WorkingClient(_BrokenClient):
            def complete(self, request):
                return LLMResponse(data=payload, model="stub-model")

        second = generate_config(session, business, client=_WorkingClient())
        session.flush()

        assert second.producer == PRODUCER
        assert second.model == "stub-model"
        assert second.version == first.version + 1

        active = session.scalars(
            select(IntelligenceConfig).where(
                IntelligenceConfig.business_id == business.id,
                IntelligenceConfig.is_active.is_(True),
            )
        ).all()
        assert len(active) == 1
        assert active[0].id == second.id
