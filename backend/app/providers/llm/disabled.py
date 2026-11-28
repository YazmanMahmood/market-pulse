"""The client used while LLM_ENABLED is false."""

from __future__ import annotations

from app.providers.llm.base import (
    LLMClient,
    LLMDisabledError,
    LLMRequest,
    LLMResponse,
    LLMToolRequest,
    LLMToolResponse,
)

_MESSAGE = (
    "LLM is disabled (LLM_ENABLED=false). "
    "Every pipeline step must check is_enabled and use its rule-based fallback."
)


class DisabledLLMClient(LLMClient):
    """Reports itself as unavailable and refuses to be called.

    Failing loudly beats returning empty results: a silent no-op would let a
    future step believe the model had run and produced nothing.
    """

    @property
    def is_enabled(self) -> bool:
        return False

    def complete(self, request: LLMRequest) -> LLMResponse:
        raise LLMDisabledError(_MESSAGE)

    def complete_with_tools(self, request: LLMToolRequest) -> LLMToolResponse:
        raise LLMDisabledError(_MESSAGE)
