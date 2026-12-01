"""The gate between a model's answer and a stored estimate.

Three rules are enforced here rather than hoped for:

1. An estimate citing an event outside the batch it was shown is discarded.
2. Money is computed from the owner's turnover, never taken from the model.
3. A supply link naming something that appears nowhere in the profile or the
   events is dropped, because the prompt's "never invent a supplier" has to
   be checked rather than trusted.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.models import *  # noqa: F403 - register every table
from app.db.models.ai import BusinessProfile, IntelligenceFinding
from app.db.models.business import Business, BusinessInput, BusinessRegion
from app.db.models.enums import (
    BusinessSize,
    EstimateBasis,
    EventDirection,
    FindingStance,
    ImpactLevel,
)
from app.db.models.impact import EventImpact, SupplyLink
from app.db.models.user import User
from app.impact.service import analyse_findings, unanalysed_findings
from app.intelligence.profile import seal_revenue
from app.providers.llm.base import LLMClient, LLMResponse


@pytest.fixture
def session(tmp_path):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'impact.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as s:
        yield s


def make_business(session, *, revenue: str | None = "PKR 50-100 million") -> Business:
    user = User(email="owner@example.com", password_hash="x", full_name="Owner")
    session.add(user)
    session.flush()

    business = Business(
        owner_user_id=user.id,
        name="Indus Freight",
        category_key="transport",
        city_key="lahore",
        size=BusinessSize.SMALL,
        description="Long-haul freight between Karachi and Lahore.",
        products_services=["long-haul freight"],
        suppliers=["Attock Petroleum"],
        target_customers=["manufacturers"],
    )
    business.regions.append(BusinessRegion(region_key="punjab"))
    business.inputs.append(BusinessInput(input_key="diesel", label="Diesel", is_custom=False))
    session.add(business)
    session.flush()

    profile = BusinessProfile(
        business_id=business.id,
        industry="road freight",
        suppliers=["Attock Petroleum"],
        major_expenses=["diesel", "driver wages"],
        market_dependencies=["fuel prices"],
    )
    if revenue:
        seal_revenue(profile, {"revenue_range": revenue})
    session.add(profile)
    session.flush()
    return business


def make_finding(
    session, business, *, title: str = "Diesel price raised by 8%"
) -> IntelligenceFinding:
    finding = IntelligenceFinding(
        business_id=business.id,
        what_happened=title,
        who_announced="OGRA",
        source_name="OGRA",
        source_url=f"https://ogra.org.pk/{abs(hash(title)) % 10_000}",
        why_it_matters="Diesel is the largest line in a haulier's cost base.",
        stance=FindingStance.THREAT,
        impact_level=ImpactLevel.HIGH,
        dedupe_hash=f"hash-{abs(hash(title)) % 10_000}",
        evidence=[],
    )
    session.add(finding)
    session.flush()
    return finding


def estimate_payload(**overrides) -> dict:
    payload = {
        "event_refs": [1],
        "relevant": True,
        "irrelevant_reason": None,
        "direction": "negative",
        "severity": "high",
        "horizon": "medium_term",
        "duration_note": "Until the next OGRA review",
        "revenue_pct": -4.0,
        "revenue_pct_low": -7.0,
        "revenue_pct_high": -1.5,
        "profit_pct": -9.0,
        "operating_cost_pct": 6.0,
        "supply_chain_pct": -3.0,
        "supply_status": "strained",
        "delivery_delay_days": 2.0,
        "supply_note": "Fuel surcharge likely on inbound loads.",
        "supply_links": [],
        "scenarios": [
            {
                "name": "best",
                "revenue_pct": -1.0,
                "probability": 0.2,
                "narrative": "Surcharge is passed to customers in full.",
            },
            {
                "name": "most_likely",
                "revenue_pct": -4.0,
                "probability": 0.6,
                "narrative": "Part of the rise is absorbed on fixed-rate contracts.",
            },
            {
                "name": "worst",
                "revenue_pct": -7.0,
                "probability": 0.2,
                "narrative": "Rates cannot be renegotiated before the quarter ends.",
            },
        ],
        "reasoning": "Diesel is roughly a third of a haulier's cost base on long routes.",
        "assumptions": [
            "Assumed diesel is about a third of cost, which the profile does not state."
        ],
        "recommended_actions": ["Reprice the Karachi-Lahore lane before the next contract cycle."],
        "confidence": 0.45,
    }
    payload.update(overrides)
    return payload


class StubClient(LLMClient):
    """Returns a canned analysis, and records what it was asked."""

    def __init__(self, estimates: list[dict], model: str = "stub-model") -> None:
        self._estimates = estimates
        self._model = model
        self.prompts: list[str] = []

    @property
    def is_enabled(self) -> bool:
        return True

    def complete(self, request) -> LLMResponse:
        self.prompts.append("\n".join(message.content for message in request.messages))
        return LLMResponse(data={"estimates": self._estimates, "note": None}, model=self._model)

    def complete_with_tools(self, request):  # pragma: no cover - not used
        raise AssertionError("not used")


class TestMoneyIsComputed:
    def test_amounts_come_from_the_owners_turnover(self, session) -> None:
        business = make_business(session, revenue="PKR 50-100 million")
        finding = make_finding(session, business)

        result = analyse_findings(
            session, business, [finding], client=StubClient([estimate_payload()])
        )
        assert result.stored == 1

        impact = session.scalar(select(EventImpact))
        assert impact is not None
        assert impact.estimate_basis is EstimateBasis.OWNER_REVENUE
        # 75m midpoint x -4% x (90/365)
        assert float(impact.revenue_amount_pkr) == pytest.approx(75_000_000 * -0.04 * (90 / 365))
        assert float(impact.baseline_annual_revenue_pkr) == pytest.approx(75_000_000)

    def test_without_a_turnover_the_percentages_survive_and_money_does_not(self, session) -> None:
        """The estimate is still useful; it just has no rupee figure."""
        business = make_business(session, revenue=None)
        finding = make_finding(session, business)

        analyse_findings(session, business, [finding], client=StubClient([estimate_payload()]))

        impact = session.scalar(select(EventImpact))
        assert impact is not None
        assert impact.estimate_basis is EstimateBasis.NO_REVENUE_BASELINE
        assert impact.revenue_amount_pkr is None
        assert impact.revenue_pct == pytest.approx(-4.0)
        assert any("turnover" in gap.lower() for gap in impact.data_gaps)

    def test_the_model_is_never_shown_the_turnover(self, session) -> None:
        """A model that cannot see the figure cannot multiply by it.

        Stronger than instructing it not to: the prompt simply does not
        contain the number.
        """
        business = make_business(session, revenue="PKR 50-100 million")
        finding = make_finding(session, business)
        client = StubClient([estimate_payload()])

        analyse_findings(session, business, [finding], client=client)

        assert client.prompts
        for prompt in client.prompts:
            assert "50-100 million" not in prompt
            assert "revenue_range" not in prompt


class TestCitations:
    def test_an_estimate_citing_nothing_is_rejected(self, session) -> None:
        business = make_business(session)
        finding = make_finding(session, business)

        result = analyse_findings(
            session, business, [finding], client=StubClient([estimate_payload(event_refs=[])])
        )

        assert result.stored == 0
        assert result.rejected == 1
        assert session.scalar(select(EventImpact)) is None

    def test_an_estimate_citing_outside_the_batch_is_rejected(self, session) -> None:
        """The ledger rule: a number attached to an event nobody retrieved
        is unfalsifiable."""
        business = make_business(session)
        finding = make_finding(session, business)

        result = analyse_findings(
            session, business, [finding], client=StubClient([estimate_payload(event_refs=[7])])
        )

        assert result.stored == 0
        assert result.rejected == 1

    def test_an_irrelevant_event_is_skipped_not_stored(self, session) -> None:
        business = make_business(session)
        finding = make_finding(session, business)

        result = analyse_findings(
            session,
            business,
            [finding],
            client=StubClient(
                [estimate_payload(relevant=False, irrelevant_reason="Different industry.")]
            ),
        )

        assert result.stored == 0
        assert result.skipped_irrelevant == 1

    def test_the_stored_row_cites_the_event_it_came_from(self, session) -> None:
        business = make_business(session)
        finding = make_finding(session, business)

        analyse_findings(session, business, [finding], client=StubClient([estimate_payload()]))

        impact = session.scalar(select(EventImpact))
        assert impact is not None
        assert impact.finding_id == finding.id
        assert impact.evidence[0]["source_url"] == finding.source_url
        assert impact.analysed_at is not None


class TestSupplyLinks:
    def test_a_supplier_named_in_the_profile_is_kept(self, session) -> None:
        business = make_business(session)
        finding = make_finding(session, business)

        analyse_findings(
            session,
            business,
            [finding],
            client=StubClient(
                [
                    estimate_payload(
                        supply_links=[
                            {
                                "kind": "supplier",
                                "name": "Attock Petroleum",
                                "change_pct": 8.0,
                                "availability": "normal",
                                "delay_days": None,
                                "alternative": None,
                                "note": "Fuel supplier named in the profile.",
                            }
                        ]
                    )
                ]
            ),
        )

        links = list(session.scalars(select(SupplyLink)))
        assert [link.name for link in links] == ["Attock Petroleum"]
        assert links[0].change_pct == pytest.approx(8.0)

    def test_an_invented_supplier_is_dropped(self, session) -> None:
        """ "Never invent a supplier" is checked, not merely requested."""
        business = make_business(session)
        finding = make_finding(session, business)

        analyse_findings(
            session,
            business,
            [finding],
            client=StubClient(
                [
                    estimate_payload(
                        supply_links=[
                            {
                                "kind": "supplier",
                                "name": "Zanzibar Logistics Holdings",
                                "change_pct": 12.0,
                                "availability": "shortage",
                                "delay_days": 9.0,
                                "alternative": None,
                                "note": "Nowhere in the profile or the events.",
                            }
                        ]
                    )
                ]
            ),
        )

        assert list(session.scalars(select(SupplyLink))) == []

    def test_an_unsupported_alternative_is_dropped_but_the_link_survives(self, session) -> None:
        business = make_business(session)
        finding = make_finding(session, business)

        analyse_findings(
            session,
            business,
            [finding],
            client=StubClient(
                [
                    estimate_payload(
                        supply_links=[
                            {
                                "kind": "material",
                                "name": "Diesel",
                                "change_pct": 8.0,
                                "availability": "normal",
                                "delay_days": None,
                                "alternative": "Some Refinery Nobody Mentioned",
                                "note": "Named as a cost input.",
                            }
                        ]
                    )
                ]
            ),
        )

        links = list(session.scalars(select(SupplyLink)))
        assert len(links) == 1
        assert links[0].name == "Diesel"
        assert links[0].alternative is None


class TestReanalysis:
    def test_re_analysis_replaces_rather_than_duplicates(self, session) -> None:
        """One event must never show two contradictory numbers."""
        business = make_business(session)
        finding = make_finding(session, business)

        analyse_findings(session, business, [finding], client=StubClient([estimate_payload()]))
        analyse_findings(
            session,
            business,
            [finding],
            client=StubClient([estimate_payload(revenue_pct=-1.0, direction="neutral")]),
        )

        impacts = list(session.scalars(select(EventImpact)))
        assert len(impacts) == 1
        assert impacts[0].revenue_pct == pytest.approx(-1.0)
        assert impacts[0].direction is EventDirection.NEUTRAL

    def test_stale_supply_links_do_not_survive_a_re_analysis(self, session) -> None:
        business = make_business(session)
        finding = make_finding(session, business)

        analyse_findings(
            session,
            business,
            [finding],
            client=StubClient(
                [
                    estimate_payload(
                        supply_links=[
                            {
                                "kind": "supplier",
                                "name": "Attock Petroleum",
                                "change_pct": 8.0,
                                "availability": "normal",
                                "delay_days": None,
                                "alternative": None,
                                "note": "first pass",
                            }
                        ]
                    )
                ]
            ),
        )
        analyse_findings(
            session, business, [finding], client=StubClient([estimate_payload(supply_links=[])])
        )

        assert list(session.scalars(select(SupplyLink))) == []


class TestBacklog:
    def test_unanalysed_findings_excludes_what_is_already_done(self, session) -> None:
        business = make_business(session)
        first = make_finding(session, business, title="Diesel price raised by 8%")
        second = make_finding(session, business, title="Motorway section closed")

        assert len(unanalysed_findings(session, business.id)) == 2

        analyse_findings(session, business, [first], client=StubClient([estimate_payload()]))
        session.flush()

        remaining = unanalysed_findings(session, business.id)
        assert [row.id for row in remaining] == [second.id]

    def test_no_model_stores_nothing_and_says_so(self, session) -> None:
        business = make_business(session)
        finding = make_finding(session, business)

        class Disabled(LLMClient):
            @property
            def is_enabled(self) -> bool:
                return False

            def complete(self, request):  # pragma: no cover
                raise AssertionError("must not be called")

            def complete_with_tools(self, request):  # pragma: no cover
                raise AssertionError("must not be called")

        result = analyse_findings(session, business, [finding], client=Disabled())

        assert result.stored == 0
        assert result.note == "no model configured"
        assert session.scalar(select(EventImpact)) is None
