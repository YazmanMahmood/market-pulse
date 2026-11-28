"""LLM provider selection."""

from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.providers.llm.base import (
    ChatMessage,
    LLMClient,
    LLMDisabledError,
    LLMError,
    LLMRequest,
    LLMResponse,
    LLMToolRequest,
    LLMToolResponse,
    ToolCall,
    ToolSpec,
)
from app.providers.llm.disabled import DisabledLLMClient
from app.providers.llm.openai_compat import (
    LLMProtocolError,
    LLMTransportError,
    OpenAICompatLLMClient,
)


@lru_cache
def get_llm_client() -> LLMClient:
    """Return the configured client.

    With LLM_ENABLED=false — the default — this is the disabled client and
    the whole pipeline runs on rules. An OpenAI-compatible implementation
    registers here when a key is supplied.
    """
    settings = get_settings()
    if not settings.llm_enabled:
        return DisabledLLMClient()
    return OpenAICompatLLMClient(settings)


__all__ = [
    "ChatMessage",
    "DisabledLLMClient",
    "LLMClient",
    "LLMDisabledError",
    "LLMError",
    "LLMProtocolError",
    "LLMRequest",
    "LLMResponse",
    "LLMToolRequest",
    "LLMToolResponse",
    "LLMTransportError",
    "OpenAICompatLLMClient",
    "ToolCall",
    "ToolSpec",
    "get_llm_client",
]
