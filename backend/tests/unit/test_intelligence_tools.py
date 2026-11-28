"""The tool registry is the security boundary. These tests are about that.

What is asserted here is not that the queries return the right rows -- the
API tests cover reading -- but that the registry cannot be talked into
anything: an unknown name is refused, bad arguments are refused, limits are
clamped, one tenant's call cannot see another's rows, and a finding citing a
URL the backend never returned is rejected rather than saved.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.db.models import *  # noqa: F403 - registers every table
from app.db.models.ai import AIToolCall, IntelligenceFinding
from app.db.models.business import Business
from app.db.models.competitor import Competitor
from app.db.models.enums import BusinessSize, ImpactLevel, InsightCategory
from app.db.models.intelligence import Insight
from app.db.models.user import User
from app.intelligence import tools
from app.intelligence.tools import ToolContext

NEWS_URL = "https://example.pk/news/cement-price-rises"


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        yield db


def _user(db: Session, email: str) -> User:
    user = User(email=email, password_hash="x", is_active=True)
    db.add(user)
    db.flush()
    return user


def _business(db: Session, email: str, name: str, category: str = "construction") -> Business:
    business = Business(
        owner_user_id=_user(db, email).id,
        name=name,
        category_key=category,
        city_key="lahore",
        size=BusinessSize.SMALL,
        products_services=[],
        target_customers=[],
        suppliers=[],
    )
    db.add(business)
    db.flush()
    return business


def _insight(
    db: Session,
    title: str,
    *,
    url: str = NEWS_URL,
    summary: str = "Cement makers raised the ex-factory rate by Rs 40 a bag.",
) -> Insight:
    insight = Insight(
        category=InsightCategory.COST_CHANGE,
        title=title,
        summary=summary,
        impact_level=ImpactLevel.HIGH,
        source_name="Business Recorder",
        source_url=url,
        published_at=datetime.now(UTC) - timedelta(days=1),
        category_key="construction",
        region_keys=["lahore"],
        input_keys=["cement"],
        evidence=[],
        recommended_actions=[],
    )
    db.add(insight)
    db.flush()
    return insight


def _context(db: Session, business: Business) -> ToolContext:
    return ToolContext(session=db, business=business)


# --- what a search can and cannot reach -------------------------------------


def test_a_term_search_crosses_industries_but_a_key_filter_does_not(session: Session) -> None:
    """The failure the five-industry run actually exposed.

    News is filed under the industry it is *about*, not the industry of the
    reader: a diesel price notification is `fuel` news however much it
    matters to a haulier. A monitoring configuration that listed only
    `transport` made that story unreachable. The fix is in two prompts -- the
    configuration asks for every industry the business is exposed to, and the
    plan searches by terms first -- and this pins the behaviour both rely on.
    """
    haulier = _business(session, "haulier@example.com", "Haulier", category="transport")
    diesel = _insight(session, "Diesel price raised by Rs8 a litre", url="https://example.pk/hsd")
    diesel.category_key = "fuel"
    session.flush()
    context = _context(session, haulier)

    by_terms = tools.execute(context, "search_news", json.dumps({"terms": ["diesel"]}))
    assert by_terms.payload["count"] == 1

    narrowed = tools.execute(
        context,
        "search_news",
        json.dumps({"terms": ["diesel"], "category_keys": ["transport"]}),
    )
    assert narrowed.payload["count"] == 0


def test_a_search_phrase_matches_on_its_words(session: Session) -> None:
    """The second failure the end-to-end run exposed.

    The model searches the way a person would -- "ogra diesel notification" --
    and a literal substring match on that phrase finds nothing, because no
    headline contains those three words in that order. Six tool calls came
    back empty from an archive that held the story.
    """
    business = _business(session, "phrase@example.com", "Phrase")
    _insight(
        session,
        "OGRA raises petrol price by Rs1 per litre, keeps diesel unchanged",
        url="https://example.pk/ogra",
    )
    context = _context(session, business)

    outcome = tools.execute(
        context, "search_news", json.dumps({"terms": ["ogra diesel notification"]})
    )

    assert outcome.payload["count"] == 1


def test_results_are_ranked_by_how_much_of_one_term_they_cover(session: Session) -> None:
    business = _business(session, "rank@example.com", "Ranker")
    # The sugar row is inserted first and would win on recency alone, and its
    # summary is kept clear of the search words so coverage is the only thing
    # separating the two.
    _insight(
        session,
        "Sugar price rises in Sindh",
        url="https://example.pk/b",
        summary="Mills raised the ex-factory rate for sugar.",
    )
    _insight(
        session,
        "Cement price rises in Punjab",
        url="https://example.pk/a",
        summary="Makers raised the ex-factory rate by Rs 40 a bag.",
    )
    context = _context(session, business)

    outcome = tools.execute(
        context, "search_news", json.dumps({"terms": ["cement price"], "limit": 2})
    )

    # Both rows contain "price"; only one contains the whole term, and it
    # comes first rather than whichever was published most recently.
    assert outcome.payload["results"][0]["title"].startswith("Cement")


def test_a_term_of_nothing_but_filler_matches_nothing(session: Session) -> None:
    """Matching everything would be the wrong answer to a query for nothing."""
    business = _business(session, "filler@example.com", "Filler")
    _insight(session, "Cement price rises in Punjab")
    context = _context(session, business)

    outcome = tools.execute(
        context, "search_news", json.dumps({"terms": ["the latest news from pakistan"]})
    )

    assert outcome.payload["count"] == 0


# --- refusals ---------------------------------------------------------------


def test_an_unknown_function_is_refused_and_recorded(session: Session) -> None:
    context = _context(session, _business(session, "a@example.com", "A"))
    outcome = tools.execute(context, "drop_all_tables", "{}")

    assert not outcome.ok
    assert "unknown function" in (outcome.error or "")
    # The available names are returned so the model can correct itself rather
    # than guess again.
    assert "search_news" in outcome.payload["available"]

    recorded = session.scalars(select(AIToolCall)).all()
    assert [(row.name, row.ok) for row in recorded] == [("drop_all_tables", False)]


def test_arguments_that_are_not_an_object_are_refused(session: Session) -> None:
    context = _context(session, _business(session, "b@example.com", "B"))
    outcome = tools.execute(context, "search_news", '["cement"]')

    assert not outcome.ok
    assert outcome.payload["error"] == "invalid arguments"


def test_an_unknown_parameter_is_refused_rather_than_ignored(session: Session) -> None:
    """`extra="forbid"` on every parameter model.

    Silently dropping an argument would let a model believe it had filtered
    when it had not, and the rows it then reasons over would be the wrong set.
    """
    context = _context(session, _business(session, "c@example.com", "C"))
    outcome = tools.execute(context, "search_news", json.dumps({"business_id": str(uuid.uuid4())}))

    assert not outcome.ok


def test_limits_are_clamped_not_honoured(session: Session) -> None:
    context = _context(session, _business(session, "d@example.com", "D"))
    for index in range(5):
        _insight(session, f"Cement price notice {index}", url=f"{NEWS_URL}-{index}")

    outcome = tools.execute(context, "search_news", json.dumps({"limit": 10_000}))

    # A limit above the ceiling fails validation outright rather than being
    # silently reduced: the model is told, and asks again.
    assert not outcome.ok


# --- tenant isolation -------------------------------------------------------


def test_competitor_search_cannot_reach_another_tenant(session: Session) -> None:
    mine = _business(session, "mine@example.com", "Mine")
    theirs = _business(session, "theirs@example.com", "Theirs")
    session.add(
        Competitor(
            business_id=theirs.id,
            name="Rival Construction",
            name_normalized="rival construction",
        )
    )
    session.flush()

    outcome = tools.execute(_context(session, mine), "search_competitors", "{}")

    assert outcome.ok
    assert outcome.payload["count"] == 0


def test_the_profile_tool_returns_only_the_callers_business(session: Session) -> None:
    mine = _business(session, "p1@example.com", "Mine")
    _business(session, "p2@example.com", "Theirs")

    outcome = tools.execute(_context(session, mine), "get_business_profile", "{}")

    assert outcome.ok
    assert outcome.payload["name"] == "Mine"


# --- the retrieval ledger ---------------------------------------------------


def test_a_search_records_what_it_returned(session: Session) -> None:
    business = _business(session, "ledger@example.com", "Ledger")
    _insight(session, "Cement prices rise in Punjab")
    context = _context(session, business)

    outcome = tools.execute(context, "search_news", json.dumps({"terms": ["cement"]}))

    assert outcome.ok
    assert outcome.payload["count"] == 1
    assert any(row.url == NEWS_URL for row in context.retrieved.values())


def test_a_finding_citing_an_unretrieved_url_is_refused(session: Session) -> None:
    """The guarantee the whole design rests on.

    A model asked to cite its sources will, when it has none, produce a
    plausible URL. Checking the citation against what the backend actually
    returned is the only test that catches it.
    """
    business = _business(session, "fab@example.com", "Fabricator")
    context = _context(session, business)

    outcome = tools.execute(
        context,
        "save_intelligence_findings",
        json.dumps(
            {
                "findings": [
                    {
                        "source_url": "https://example.pk/this-was-never-fetched",
                        "why_it_matters": "This would raise their cement costs considerably.",
                    }
                ]
            }
        ),
    )

    assert outcome.ok  # the call ran; the finding did not survive it
    assert outcome.payload["saved"] == 0
    assert outcome.payload["refused"] == 1
    assert session.scalars(select(IntelligenceFinding)).all() == []
    assert context.rejected


def test_facts_are_copied_from_the_ledger_not_from_the_model(session: Session) -> None:
    business = _business(session, "copy@example.com", "Copier")
    _insight(session, "Cement prices rise in Punjab")
    context = _context(session, business)

    tools.execute(context, "search_news", json.dumps({"terms": ["cement"]}))
    outcome = tools.execute(
        context,
        "save_intelligence_findings",
        json.dumps(
            {
                "findings": [
                    {
                        "source_url": NEWS_URL,
                        "why_it_matters": "Cement is this builder's largest material cost.",
                        "impact_level": "high",
                        "stance": "threat",
                    }
                ]
            }
        ),
    )

    assert outcome.payload["saved"] == 1
    finding = session.scalars(select(IntelligenceFinding)).one()
    # The headline and publisher come from the stored row, so they are right
    # even though the model never sent them.
    assert finding.what_happened == "Cement prices rise in Punjab"
    assert finding.source_name == "Business Recorder"
    assert finding.source_url == NEWS_URL
    assert finding.why_it_matters.startswith("Cement is this builder")
    assert finding.evidence[0]["tool"] == "search_news"


def test_the_same_source_is_not_saved_twice(session: Session) -> None:
    business = _business(session, "dupe@example.com", "Duplicator")
    _insight(session, "Cement prices rise in Punjab")
    payload = json.dumps(
        {
            "findings": [
                {
                    "source_url": NEWS_URL,
                    "why_it_matters": "Cement is this builder's largest material cost.",
                }
            ]
        }
    )

    first = _context(session, business)
    tools.execute(first, "search_news", json.dumps({"terms": ["cement"]}))
    tools.execute(first, "save_intelligence_findings", payload)

    second = _context(session, business)
    tools.execute(second, "search_news", json.dumps({"terms": ["cement"]}))
    outcome = tools.execute(second, "save_intelligence_findings", payload)

    assert outcome.payload["saved"] == 0
    assert second.duplicates == 1
    assert len(session.scalars(select(IntelligenceFinding)).all()) == 1


def test_two_tenants_can_each_hold_a_finding_for_one_event(session: Session) -> None:
    """Dedupe is per business, not global.

    The same cement notification is news for every builder in the country.
    Scoping the digest to the tenant is what lets each of them have it while
    still only having it once.
    """
    _insight(session, "Cement prices rise in Punjab")
    payload = json.dumps(
        {
            "findings": [
                {
                    "source_url": NEWS_URL,
                    "why_it_matters": "Cement is this builder's largest material cost.",
                }
            ]
        }
    )

    for email in ("one@example.com", "two@example.com"):
        context = _context(session, _business(session, email, email))
        tools.execute(context, "search_news", json.dumps({"terms": ["cement"]}))
        assert tools.execute(context, "save_intelligence_findings", payload).payload["saved"] == 1

    assert len(session.scalars(select(IntelligenceFinding)).all()) == 2


# --- the advertised surface -------------------------------------------------


def test_every_advertised_tool_is_executable() -> None:
    """The specs and the registry cannot drift apart.

    A tool advertised to the model but missing from the registry is a
    guaranteed failed call; one in the registry but unadvertised is dead code.
    """
    advertised = {spec.name for spec in tools.tool_specs()}
    assert advertised == set(tools.REGISTRY)


def test_the_planning_phase_is_not_offered_the_write_tool() -> None:
    read_only = {spec.name for spec in tools.tool_specs(include_writes=False)}
    assert "save_intelligence_findings" not in read_only
    assert "search_news" in read_only


def test_tool_parameters_never_accept_a_business_id() -> None:
    """The tenant is not addressable. It is set by the backend, every time."""
    for tool in tools.REGISTRY.values():
        properties = set(tool.parameters.get("properties", {}))
        assert "business_id" not in properties, tool.name
        assert "tenant_id" not in properties, tool.name
