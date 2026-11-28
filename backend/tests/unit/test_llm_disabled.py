"""With LLM_ENABLED=false the pipeline must have a client that says so."""

from __future__ import annotations

import pytest

from app.providers.llm import LLMDisabledError, LLMRequest, get_llm_client
from app.providers.llm.base import ChatMessage


def test_default_client_is_disabled() -> None:
    assert get_llm_client().is_enabled is False


def test_calling_a_disabled_client_raises_rather_than_returning_nothing() -> None:
    client = get_llm_client()
    request = LLMRequest(
        messages=[ChatMessage(role="user", content="classify this article")],
        response_schema={"type": "object"},
    )
    with pytest.raises(LLMDisabledError):
        client.complete(request)
