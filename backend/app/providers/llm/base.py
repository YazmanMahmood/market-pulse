"""LLM client interface.

This is the shape an implementation must satisfy so an analysis step can be
dropped into the pipeline without restructuring it. Groq is what it is run
against; nothing here is Groq-specific.

Two paths, with different rules, and the difference is deliberate.

**`complete` reads untrusted text and gets no tools.** A scraped article or an
RSS summary is whatever the publisher put in it, so a model reading one is
given no capability to act. `response_schema` is required and the reply is
schema-validated JSON that callers treat as data.

**`complete_with_tools` plans a retrieval and may call tools, but is never
handed untrusted text in the same turn.** It sees the tenant's own profile and
intelligence configuration -- material the owner supplied about themselves --
and decides which of a fixed set of backend functions to ask for. It cannot
reach the database: it emits a function name and arguments, the backend
validates both against a registry and runs its own query. The model never
sees a connection, a table name or a SQL string, and a name that is not in the
registry is refused rather than guessed at.

The structured output at the end of a tool-using run goes back through
`complete`, with the retrieved rows delimited as data. So the step that reads
collected text still has no tools, and the step that has tools still produces
schema-validated JSON.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any, Literal

# "assistant" and "tool" exist for replaying a tool-calling exchange back to
# the endpoint, which is the only way the protocol lets a model see what its
# own function calls returned. `complete` serialises role and content only.
Role = Literal["system", "user", "assistant", "tool"]


@dataclass(frozen=True, slots=True)
class ToolCall:
    """One function the model asked for. `arguments` is unvalidated JSON text."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class ChatMessage:
    role: Role
    content: str
    # Set on an assistant turn that requested tools, so the exchange can be
    # replayed in the order the API requires.
    tool_calls: tuple[ToolCall, ...] = ()
    # Set on a `tool` turn: which call this is the result of.
    tool_call_id: str | None = None
    name: str | None = None


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """A backend function the model may request.

    `parameters` is a JSON Schema object. It is advertised to the model, and
    it is *not* what validates the reply -- the registry's Pydantic model
    does that, because a model can and does emit arguments that satisfy no
    schema at all.
    """

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True, slots=True)
class LLMResponse:
    """A parsed, schema-shaped response plus accounting metadata."""

    data: dict[str, Any]
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    raw_finish_reason: str | None = None


@dataclass(frozen=True, slots=True)
class LLMRequest:
    messages: list[ChatMessage]
    response_schema: dict[str, Any]
    temperature: float = 0.0
    max_tokens: int = 1024
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LLMToolRequest:
    """One turn of a tool-calling exchange.

    No `response_schema`: a turn that may call a function cannot also be
    pinned to an output schema, and mixing the two is what produces a reply
    that is neither. The structured result comes from a final `complete`.
    """

    messages: list[ChatMessage]
    tools: list[ToolSpec]
    temperature: float = 0.0
    max_tokens: int = 1024
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LLMToolResponse:
    """What the model said, and what it asked to run.

    `tool_calls` empty means it is done asking and `content` is its answer.
    """

    content: str | None
    tool_calls: tuple[ToolCall, ...]
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    raw_finish_reason: str | None = None


class LLMError(Exception):
    """Base class for client failures."""


class LLMDisabledError(LLMError):
    """Raised when something calls the LLM while LLM_ENABLED is false.

    The pipeline must never hit this: every step has a rule-based fallback
    and checks `is_enabled` first.
    """


class LLMClient(abc.ABC):
    """OpenAI-compatible chat completion client."""

    @property
    @abc.abstractmethod
    def is_enabled(self) -> bool:
        """False when no model is configured; callers fall back to rules."""

    @abc.abstractmethod
    def complete(self, request: LLMRequest) -> LLMResponse:
        """Run one completion and return schema-validated JSON. No tools."""

    @abc.abstractmethod
    def complete_with_tools(self, request: LLMToolRequest) -> LLMToolResponse:
        """Run one turn that may request backend functions.

        The caller owns the loop: execute what came back, append the results
        as `tool` messages, and call again. Implementations must not execute
        anything themselves.
        """
