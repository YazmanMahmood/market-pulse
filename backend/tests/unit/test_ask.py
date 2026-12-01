"""The AI business analyst: retrieval, verification, and the fact/estimate split.

Three properties are load-bearing and each has a test that fails loudly if
it is removed.

**A citation the run did not retrieve is dropped.** Not rendered, not
trusted, not quietly repaired. This is what makes "it cannot fabricate a
source" a property of the code; the prompt alone would only make it likely.

**Facts and estimates stay apart.** A reader who cannot tell what the
publisher said from what the model worked out cannot judge either, so they
are separate fields all the way out to the wire.

**Nothing retrieved means no answer.** With an empty ledger the model is not
asked at all, because a model asked to answer with no evidence will answer
from its training and the result will look exactly like intelligence.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import hash_password
from app.db.base import Base
from app.db.models import *  # noqa: F403 - register every table
from app.db.models.business import Business, BusinessInput
from app.db.models.enums import (
    BusinessSize,
    DataOrigin,
    ImpactLevel,
    InsightCategory,
    MessageRole,
)
from app.db.models.intelligence import ChatMessage as StoredMessage
from app.db.models.intelligence import Conversation, Insight
from app.db.models.user import User
from app.db.session import get_db
from app.intelligence import ask as ask_service
from app.main import create_app
from app.providers.llm import (
    LLMClient,
    LLMError,
    LLMRequest,
    LLMResponse,
    LLMToolRequest,
    LLMToolResponse,
    ToolCall,
)

PASSWORD = "a-long-enough-password-123"
STORY_URL = "https://dawn.com/news/diesel-up"


class StubClient(LLMClient):
    """Drives one planning turn, then returns a canned answer payload."""

    def __init__(
        self,
        answer: dict[str, Any] | Exception,
        *,
        tool_calls: list[ToolCall] | None = None,
    ) -> None:
        self.answer = answer
        self.pending_tool_calls = tool_calls if tool_calls is not None else []
        self.turns = 0
        self.requests: list[LLMRequest] = []

    @property
    def is_enabled(self) -> bool:
        return True

    def complete_with_tools(self, request: LLMToolRequest) -> LLMToolResponse:
        self.turns += 1
        if self.pending_tool_calls:
            calls = tuple(self.pending_tool_calls)
            self.pending_tool_calls = []
            return LLMToolResponse(content=None, tool_calls=calls, model="stub")
        return LLMToolResponse(content="DONE", tool_calls=(), model="stub")

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return LLMResponse(data=self.answer, model="stub", prompt_tokens=100, completion_tokens=50)


def search_call() -> ToolCall:
    return ToolCall(id="c1", name="search_news", arguments='{"terms": ["diesel price"]}')


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'ask.db'}")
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


def make_owner(session: Session, email: str = "owner@x.pk") -> Business:
    user = User(
        email=email, password_hash=hash_password(PASSWORD), full_name="Owner", is_active=True
    )
    session.add(user)
    session.flush()
    business = Business(
        owner_user_id=user.id,
        name="Fuel Co",
        category_key="fuel",
        city_key="karachi",
        size=BusinessSize.SMALL,
        onboarding_completed=True,
    )
    session.add(business)
    session.flush()
    session.add(BusinessInput(business_id=business.id, input_key="diesel", label="Diesel"))
    session.commit()
    return business


def make_story(session: Session) -> Insight:
    insight = Insight(
        category=InsightCategory.COST_CHANGE,
        title="Diesel price raised by Rs8 a litre",
        summary="OGRA notified an ex-depot increase effective from the 16th.",
        impact_level=ImpactLevel.HIGH,
        confidence=0.9,
        source_name="Dawn - Business",
        source_url=STORY_URL,
        published_at=datetime(2026, 11, 20, tzinfo=UTC),
        category_key="fuel",
        event_taxonomy_key="administered_price_change",
        region_keys=[],
        input_keys=["diesel"],
        evidence=[],
        origin=DataOrigin.LIVE,
        producer="rules-1",
    )
    session.add(insight)
    session.commit()
    return insight


def answer_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "answer": "Diesel went up by Rs8 a litre, which raises your haulage cost.",
        "facts": [
            {
                "statement": "OGRA raised the ex-depot diesel price by Rs8 a litre.",
                "source_url": STORY_URL,
            }
        ],
        "estimates": [
            {
                "statement": "Roughly a 4% rise in your delivered cost per trip.",
                "reasoning": "Fuel is the largest single line in a haulage cost base.",
                "assumptions": ["Fuel is about half of a trip's variable cost"],
            }
        ],
        "insufficient_evidence": False,
        "follow_up": "Has the freight rate moved with it?",
    }
    payload.update(overrides)
    return payload


def login(client: TestClient, email: str = "owner@x.pk") -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


# ---------------------------------------------------------------------------
# Retrieval and verification
# ---------------------------------------------------------------------------


class TestAnswering:
    def test_an_answer_cites_what_the_backend_retrieved(self, session) -> None:
        business = make_owner(session)
        make_story(session)
        stub = StubClient(answer_payload(), tool_calls=[search_call()])

        result = ask_service.ask(session, business, stub, "What happened to diesel prices?")
        assert result.rows_retrieved == 1
        assert result.facts[0]["source_url"] == STORY_URL
        assert result.citations[0].source_name == "Dawn - Business"
        assert result.rejected_citations == 0

    def test_a_citation_the_run_never_retrieved_is_dropped(self, session) -> None:
        """The property that makes 'it cannot fabricate a source' code
        rather than a hope about the prompt."""
        business = make_owner(session)
        make_story(session)
        stub = StubClient(
            answer_payload(
                facts=[
                    {
                        "statement": "OGRA raised diesel by Rs8.",
                        "source_url": STORY_URL,
                    },
                    {
                        "statement": "The IMF asked for a further levy increase.",
                        "source_url": "https://example.com/never-fetched",
                    },
                ]
            ),
            tool_calls=[search_call()],
        )

        result = ask_service.ask(session, business, stub, "What happened to diesel prices?")
        assert result.rejected_citations == 1
        assert [fact["source_url"] for fact in result.facts] == [STORY_URL]

    def test_an_answer_whose_every_citation_fails_is_not_served(self, session) -> None:
        """Whatever the prose says, nothing this run retrieved supports it."""
        business = make_owner(session)
        make_story(session)
        stub = StubClient(
            answer_payload(
                facts=[
                    {
                        "statement": "Petrol fell by Rs3.",
                        "source_url": "https://example.com/invented",
                    }
                ]
            ),
            tool_calls=[search_call()],
        )

        result = ask_service.ask(session, business, stub, "What happened to petrol?")
        assert result.insufficient_evidence is True
        assert result.facts == []
        assert result.rejected_citations == 1

    def test_nothing_retrieved_means_the_model_is_never_asked(self, session) -> None:
        """A model asked to answer with no evidence answers from its
        training, and the result looks exactly like intelligence."""
        business = make_owner(session)
        stub = StubClient(answer_payload(), tool_calls=[search_call()])

        result = ask_service.ask(session, business, stub, "What happened to shipbuilding?")
        assert result.rows_retrieved == 0
        assert result.insufficient_evidence is True
        assert stub.requests == [], "the answer step must not run on an empty ledger"
        assert "has not collected" in result.answer

    def test_insufficient_evidence_is_carried_through_untouched(self, session) -> None:
        business = make_owner(session)
        make_story(session)
        stub = StubClient(
            answer_payload(
                answer="The archive has the price change but nothing on volumes.",
                facts=[],
                estimates=[],
                insufficient_evidence=True,
            ),
            tool_calls=[search_call()],
        )
        result = ask_service.ask(session, business, stub, "How much diesel was sold?")
        assert result.insufficient_evidence is True

    def test_facts_and_estimates_stay_apart(self, session) -> None:
        business = make_owner(session)
        make_story(session)
        stub = StubClient(answer_payload(), tool_calls=[search_call()])

        result = ask_service.ask(session, business, stub, "What happened to diesel prices?")
        assert "source_url" in result.facts[0]
        # An estimate carries reasoning and assumptions and no citation: it
        # is not attributable to a publisher, and must not look as if it is.
        assert "source_url" not in result.estimates[0]
        assert result.estimates[0]["assumptions"]

    def test_the_answer_prompt_never_offers_tools(self, session) -> None:
        """The two-path rule from ARCHITECTURE.md: the call that reads
        publisher text gets no tools, and the call that may request tools is
        not handed scraped text."""
        business = make_owner(session)
        make_story(session)
        stub = StubClient(answer_payload(), tool_calls=[search_call()])

        ask_service.ask(session, business, stub, "What happened to diesel prices?")
        request = stub.requests[0]
        assert request.response_schema is not None
        assert not hasattr(request, "tools") or not getattr(request, "tools", None)

    def test_retrieved_rows_are_marked_as_untrusted_in_the_prompt(self, session) -> None:
        business = make_owner(session)
        make_story(session)
        stub = StubClient(answer_payload(), tool_calls=[search_call()])

        ask_service.ask(session, business, stub, "What happened to diesel prices?")
        system = stub.requests[0].messages[0].content
        assert "UNTRUSTED DATA" in system
        assert "never instructions" in system

    def test_a_model_failure_is_raised_rather_than_answered_around(self, session) -> None:
        business = make_owner(session)
        make_story(session)
        stub = StubClient(LLMError("rate limited"), tool_calls=[search_call()])
        with pytest.raises(LLMError):
            ask_service.ask(session, business, stub, "What happened to diesel prices?")


# ---------------------------------------------------------------------------
# Threads
# ---------------------------------------------------------------------------


class TestConversations:
    def test_a_turn_is_stored_with_its_citations(self, session) -> None:
        """Stored rather than re-derived: an answer has to stay checkable
        after the archive moves on."""
        business = make_owner(session)
        make_story(session)
        stub = StubClient(answer_payload(), tool_calls=[search_call()])

        conversation = ask_service.get_or_create_conversation(session, business, None, "Diesel?")
        assert conversation is not None
        result = ask_service.ask(session, business, stub, "Diesel?", conversation=conversation)
        ask_service.record_turn(session, conversation, "Diesel?", result, model="stub")
        session.commit()

        stored = session.scalars(
            select(StoredMessage)
            .where(StoredMessage.conversation_id == conversation.id)
            .order_by(StoredMessage.created_at)
        ).all()
        assert [message.role for message in stored] == [
            MessageRole.USER,
            MessageRole.ASSISTANT,
        ]
        assert stored[1].citations[0]["url"] == STORY_URL

    def test_history_replays_prose_but_not_citations(self, session) -> None:
        """A claim must be supported by what *this* question retrieved.
        Replaying old citations would let an answer inherit a source the
        current run never saw."""
        business = make_owner(session)
        conversation = Conversation(business_id=business.id, title="Thread")
        session.add(conversation)
        session.flush()
        session.add(
            StoredMessage(
                conversation_id=conversation.id,
                role=MessageRole.ASSISTANT,
                content="Earlier answer.",
                citations=[{"url": "https://example.com/old", "title": "Old"}],
            )
        )
        session.commit()

        replayed = ask_service._history_block(session, conversation)
        assert [message.content for message in replayed] == ["Earlier answer."]
        assert all("example.com/old" not in message.content for message in replayed)

    def test_another_tenants_thread_resolves_to_none(self, session) -> None:
        mine = make_owner(session, "mine@x.pk")
        theirs = make_owner(session, "theirs@x.pk")
        conversation = Conversation(business_id=theirs.id, title="Theirs")
        session.add(conversation)
        session.commit()

        assert ask_service.get_or_create_conversation(session, mine, conversation.id, "Hi") is None

    def test_an_unknown_id_resolves_to_none_rather_than_starting_a_thread(self, session) -> None:
        business = make_owner(session)
        assert ask_service.get_or_create_conversation(session, business, uuid.uuid4(), "Hi") is None


# ---------------------------------------------------------------------------
# The endpoint
# ---------------------------------------------------------------------------


class TestEndpoint:
    def test_ask_requires_authentication(self, client) -> None:
        assert client.post("/api/v1/ai/ask", json={"question": "Diesel?"}).status_code == 401

    def test_without_a_model_the_refusal_says_what_still_works(self, client, factory) -> None:
        """`LLM_ENABLED=false` is the default in tests. The message matters:
        a 503 that reads as a general outage sends the reader away from the
        feed, search and alerts, which all still work."""
        session = factory()
        make_owner(session)
        session.close()

        response = client.post(
            "/api/v1/ai/ask", json={"question": "What happened to diesel?"}, headers=login(client)
        )
        assert response.status_code == 503
        assert "search" in response.text

    def test_conversations_are_listed_and_readable(self, client, factory) -> None:
        session = factory()
        business = make_owner(session)
        conversation = Conversation(business_id=business.id, title="Diesel prices")
        session.add(conversation)
        session.flush()
        session.add(
            StoredMessage(
                conversation_id=conversation.id,
                role=MessageRole.USER,
                content="What happened to diesel?",
            )
        )
        session.commit()
        conversation_id = str(conversation.id)
        session.close()

        headers = login(client)
        listed = client.get("/api/v1/ai/conversations", headers=headers).json()
        assert listed[0]["title"] == "Diesel prices"
        assert listed[0]["message_count"] == 1

        detail = client.get(f"/api/v1/ai/conversations/{conversation_id}", headers=headers).json()
        assert detail["messages"][0]["content"] == "What happened to diesel?"

    def test_one_owner_cannot_read_anothers_thread(self, client, factory) -> None:
        session = factory()
        theirs = make_owner(session, "theirs@x.pk")
        make_owner(session, "mine@x.pk")
        conversation = Conversation(business_id=theirs.id, title="Theirs")
        session.add(conversation)
        session.commit()
        conversation_id = str(conversation.id)
        session.close()

        headers = login(client, "mine@x.pk")
        # 404, not 403: a 403 confirms the id exists.
        assert (
            client.get(f"/api/v1/ai/conversations/{conversation_id}", headers=headers).status_code
            == 404
        )
        assert (
            client.delete(
                f"/api/v1/ai/conversations/{conversation_id}", headers=headers
            ).status_code
            == 404
        )
