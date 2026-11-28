"""An OpenAI-compatible chat-completions client.

This is the second outbound HTTP path in the application, and the only one
that does not go through `app.ingest.http`. That is deliberate and worth
stating plainly: `ingest.http` exists to be a well-behaved *crawler* -- it
reads robots.txt before every request and rate-limits per host. An inference
endpoint we hold an API key for is not a crawl target, and asking Groq for
its robots.txt before every completion would be nonsense. The obligations
here are different ones: a timeout, bounded retries, a response size cap,
and never logging the key or the article text.

The rules from `base.py` are enforced rather than assumed:

  * **`complete` sends no tools, ever.** No `tools` or `tool_choice` field
    appears in its payload. It is the path that reads attacker-controllable
    text -- an RSS summary is whatever the publisher chose to put in it --
    so it is given no capability to act.
  * **`complete` always demands a schema.** `response_format` is
    `json_schema` with `strict: true`, and the body is parsed as JSON before
    it is returned. Callers validate the resulting dict into a Pydantic
    model; nothing downstream treats it as instructions.
  * **`complete_with_tools` advertises functions but executes nothing.** It
    returns the requested calls to the caller with their arguments still as
    the raw string the model emitted. Validation and execution belong to the
    tool registry, which is the only thing that can reach the database.
"""

from __future__ import annotations

import json
import logging
import random
import time
from collections.abc import Callable
from typing import Any, TypeVar

import httpx

from app.core.config import Settings
from app.providers.llm.base import (
    ChatMessage,
    LLMClient,
    LLMError,
    LLMRequest,
    LLMResponse,
    LLMToolRequest,
    LLMToolResponse,
    ToolCall,
)

logger = logging.getLogger(__name__)

MAX_RESPONSE_BYTES = 2 * 1024 * 1024
RETRYABLE_STATUS = frozenset({408, 409, 429, 500, 502, 503, 504})
# An inference endpoint under load can ask for a long wait. Past this we fail
# the item and let the next pipeline run pick it up rather than hold a worker.
MAX_RETRY_AFTER_SECONDS = 60.0

_T = TypeVar("_T")


class LLMTransportError(LLMError):
    """The endpoint could not be reached, or kept failing."""


class LLMProtocolError(LLMError):
    """A 200 response that was not the shape the API promises."""


class _Retryable(Exception):
    """Internal: a failure worth another attempt."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def _retry_after_seconds(response: httpx.Response) -> float | None:
    raw = response.headers.get("retry-after")
    if not raw:
        return None
    try:
        return min(float(raw.strip()), MAX_RETRY_AFTER_SECONDS)
    except ValueError:
        return None


def _serialise(message: ChatMessage) -> dict[str, Any]:
    """One message in the wire shape a tool-calling exchange needs.

    An assistant turn that requested functions must be replayed with those
    requests attached, and each result must name the call it answers, or the
    endpoint rejects the conversation as malformed.
    """
    payload: dict[str, Any] = {"role": message.role, "content": message.content or ""}
    if message.tool_calls:
        payload["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in message.tool_calls
        ]
    if message.tool_call_id:
        payload["tool_call_id"] = message.tool_call_id
    if message.name:
        payload["name"] = message.name
    return payload


class OpenAICompatLLMClient(LLMClient):
    """Chat completions over any `/chat/completions` endpoint.

    Groq is what this runs against, but nothing here is Groq-specific; the
    base URL, key and model all come from settings.
    """

    def __init__(self, settings: Settings) -> None:
        if not (settings.llm_base_url and settings.llm_api_key and settings.llm_model):
            raise ValueError("OpenAICompatLLMClient requires base_url, api_key and model")
        self._model = settings.llm_model
        self._max_retries = settings.llm_max_retries
        self._client = httpx.Client(
            base_url=settings.llm_base_url.rstrip("/"),
            timeout=httpx.Timeout(settings.llm_timeout_seconds),
            headers={
                "Authorization": f"Bearer {settings.llm_api_key}",
                "Content-Type": "application/json",
                "User-Agent": settings.scraper_user_agent,
            },
            follow_redirects=False,
        )

    @property
    def is_enabled(self) -> bool:
        return True

    @property
    def model(self) -> str:
        return self._model

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> OpenAICompatLLMClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _payload(self, request: LLMRequest) -> dict[str, Any]:
        if not request.response_schema:
            raise ValueError("response_schema is required; free-form output is not accepted")
        return {
            "model": self._model,
            "temperature": request.temperature,
            "max_completion_tokens": request.max_tokens,
            # Role and content only. A tool-calling exchange is never replayed
            # through this path, so no `tool_calls` field can leak into it.
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": request.metadata.get("schema_name", "result"),
                    "strict": True,
                    "schema": request.response_schema,
                },
            },
        }

    def _tool_payload(self, request: LLMToolRequest) -> dict[str, Any]:
        if not request.tools:
            raise ValueError("complete_with_tools requires at least one tool")
        return {
            "model": self._model,
            "temperature": request.temperature,
            "max_completion_tokens": request.max_tokens,
            "messages": [_serialise(message) for message in request.messages],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in request.tools
            ],
            # "auto", never "required": a run where the honest answer is
            # "nothing to look at" must be able to say so without inventing
            # a query to justify itself.
            "tool_choice": "auto",
            "parallel_tool_calls": False,
        }

    def _retrying(self, attempt: Callable[[], _T]) -> _T:
        """Run `attempt`, retrying what is worth retrying.

        Shared by both entry points so a 429 behaves identically whether the
        call was an analysis or a retrieval plan: the inference endpoint does
        not care which, and neither should the backoff.
        """
        last_error: Exception | None = None

        for index in range(self._max_retries + 1):
            if index:
                # Full jitter. Insights are analysed in sequence, and
                # synchronised retries would just rebuild the same spike.
                delay = min(2.0**index, 20.0) * random.random()  # noqa: S311 - backoff jitter, not crypto
                if isinstance(last_error, _Retryable) and last_error.retry_after:
                    delay = max(delay, last_error.retry_after)
                time.sleep(delay)
            try:
                return attempt()
            except _Retryable as exc:
                last_error = exc
                logger.warning(
                    "llm call failed (attempt %d/%d): %s",
                    index + 1,
                    self._max_retries + 1,
                    exc,
                )

        raise LLMTransportError(
            f"LLM call failed after {self._max_retries + 1} attempts: {last_error}"
        )

    def complete(self, request: LLMRequest) -> LLMResponse:
        payload = self._payload(request)
        return self._retrying(lambda: self._attempt(payload, request))

    def complete_with_tools(self, request: LLMToolRequest) -> LLMToolResponse:
        """One turn of a tool-calling exchange. Executes nothing itself."""
        payload = self._tool_payload(request)
        return self._retrying(lambda: self._attempt_tools(payload, request))

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        """POST and return the parsed body, or raise something meaningful."""
        try:
            response = self._client.post("/chat/completions", json=payload)
        except httpx.TimeoutException as exc:
            raise _Retryable(f"timeout: {exc!s}") from exc
        except httpx.HTTPError as exc:
            raise _Retryable(f"transport: {type(exc).__name__}") from exc

        if response.status_code in RETRYABLE_STATUS:
            raise _Retryable(
                f"HTTP {response.status_code}",
                retry_after=_retry_after_seconds(response),
            )
        if response.status_code >= 400:
            # The body can echo the request back; keep it short, and never
            # log headers -- the key is in them.
            raise LLMError(f"HTTP {response.status_code}: {response.text[:300]}")
        if len(response.content) > MAX_RESPONSE_BYTES:
            raise LLMProtocolError("response exceeded size cap")

        try:
            body = response.json()
        except json.JSONDecodeError as exc:
            raise LLMProtocolError("response body was not JSON") from exc
        if not isinstance(body, dict):
            raise LLMProtocolError(f"response body was {type(body).__name__}, expected an object")
        return body

    def _attempt_tools(self, payload: dict[str, Any], request: LLMToolRequest) -> LLMToolResponse:
        body = self._post(payload)
        try:
            choice = body["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMProtocolError(f"unexpected response shape: {type(exc).__name__}") from exc

        finish = choice.get("finish_reason")
        if finish == "length":
            raise LLMProtocolError(
                f"output truncated at max_tokens={request.max_tokens}; raise it for this step"
            )

        calls: list[ToolCall] = []
        for raw in message.get("tool_calls") or []:
            function = (raw or {}).get("function") or {}
            name = function.get("name")
            call_id = raw.get("id")
            if not name or not call_id:
                # A malformed call cannot be answered: a result message has to
                # name the id it replies to. Dropping it is safe -- the
                # orchestrator sees fewer calls, never a wrong one.
                logger.warning("llm returned a tool call with no name or id; ignoring it")
                continue
            # `arguments` stays the raw string. Parsing and validating it is
            # the registry's job, and a model that emitted something unusable
            # must be told so rather than have it quietly repaired here.
            calls.append(
                ToolCall(id=call_id, name=name, arguments=function.get("arguments") or "{}")
            )

        usage = body.get("usage") or {}
        return LLMToolResponse(
            content=message.get("content"),
            tool_calls=tuple(calls),
            model=body.get("model", self._model),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            raw_finish_reason=finish,
        )

    def _attempt(self, payload: dict[str, Any], request: LLMRequest) -> LLMResponse:
        body = self._post(payload)
        try:
            choice = body["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMProtocolError(f"unexpected response shape: {type(exc).__name__}") from exc

        finish = choice.get("finish_reason")
        if finish == "length":
            # Truncated JSON does not parse, and half an estimate is worse
            # than none. Name the limit so it can be raised for that step.
            raise LLMProtocolError(
                f"output truncated at max_tokens={request.max_tokens}; raise it for this step"
            )
        if not content:
            raise LLMProtocolError(f"empty content (finish_reason={finish!r})")

        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            raise LLMProtocolError(f"content was not JSON: {exc.msg}") from exc
        if not isinstance(data, dict):
            raise LLMProtocolError(f"content was {type(data).__name__}, expected an object")

        usage = body.get("usage") or {}
        return LLMResponse(
            data=data,
            model=body.get("model", self._model),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            raw_finish_reason=finish,
        )


__all__ = ["LLMProtocolError", "LLMTransportError", "OpenAICompatLLMClient"]
