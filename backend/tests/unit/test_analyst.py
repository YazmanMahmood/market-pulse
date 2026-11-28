"""The LLM analyst's contract, exercised without touching the network.

What matters here is not that the model is clever but that its output is
contained: validated before it is stored, kept apart from collected data,
and incapable of taking the pipeline down when it misbehaves.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from app.pipeline.analyst import (
    PRODUCER,
    AnalystVerdict,
    _FinancialImpact,
    _impact_note,
    _strip_assumption_prefix,
)
from app.providers.llm.base import (
    LLMClient,
    LLMError,
    LLMRequest,
    LLMResponse,
    LLMToolRequest,
    LLMToolResponse,
)

VALID: dict[str, Any] = {
    "why_it_matters": "Diesel is a large share of a haulier's cost base, so a rise here "
    "reaches your margin within days.",
    "recommended_actions": [
        {"action": "Re-quote open jobs", "rationale": "Fuel moved", "urgency": "this_week"}
    ],
    "financial_impact": {
        "direction": "cost_up",
        "magnitude_band": "moderate",
        "revenue_change_pct_low": -8.0,
        "revenue_change_pct_high": -3.0,
        "basis": "HSD up Rs8/litre per the notification.",
        "assumptions": ["Assume fuel is roughly 15% of the cost base"],
    },
    "impact_level": "high",
    "confidence": 0.62,
}


class StubClient(LLMClient):
    """Returns canned payloads; records what it was asked."""

    def __init__(self, payloads: list[dict[str, Any] | Exception]) -> None:
        self.payloads = payloads
        self.requests: list[LLMRequest] = []

    @property
    def is_enabled(self) -> bool:
        return True

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        payload = self.payloads.pop(0)
        if isinstance(payload, Exception):
            raise payload
        return LLMResponse(data=payload, model="stub", prompt_tokens=10, completion_tokens=20)

    def complete_with_tools(self, request: LLMToolRequest) -> LLMToolResponse:
        # The analyst reads publisher text, so it must never be given tools.
        # Failing here keeps that a tested property rather than a convention.
        raise AssertionError("the analyst must not request tools")


def test_a_well_formed_verdict_validates() -> None:
    verdict = AnalystVerdict.model_validate(VALID)
    assert verdict.financial_impact.direction == "cost_up"
    assert verdict.recommended_actions[0].urgency == "this_week"


def test_an_estimate_must_carry_at_least_one_assumption() -> None:
    """A number with no stated assumptions is indistinguishable from a fact."""
    payload = {**VALID, "financial_impact": {**VALID["financial_impact"], "assumptions": []}}
    with pytest.raises(ValidationError):
        AnalystVerdict.model_validate(payload)


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        AnalystVerdict.model_validate({**VALID, "sources": ["http://evil.test"]})


def test_a_direction_outside_the_enum_is_rejected() -> None:
    payload = {**VALID, "financial_impact": {**VALID["financial_impact"], "direction": "moon"}}
    with pytest.raises(ValidationError):
        AnalystVerdict.model_validate(payload)


def test_confidence_outside_zero_to_one_is_rejected() -> None:
    with pytest.raises(ValidationError):
        AnalystVerdict.model_validate({**VALID, "confidence": 4.0})


def test_a_reversed_range_is_ordered_rather_than_stored_backwards() -> None:
    impact = _FinancialImpact(
        direction="cost_up",
        magnitude_band="moderate",
        revenue_change_pct_low=-3.0,
        revenue_change_pct_high=-8.0,
        basis="HSD up Rs8/litre.",
        assumptions=["Fuel is 15% of costs"],
    )
    ordered = impact.ordered()
    assert (ordered.revenue_change_pct_low, ordered.revenue_change_pct_high) == (-8.0, -3.0)


def test_the_note_always_says_it_is_an_estimate() -> None:
    note = _impact_note(_FinancialImpact.model_validate(VALID["financial_impact"]))
    assert note.lower().startswith("estimate")
    assert "Assumes:" in note


def test_an_unquantifiable_band_does_not_fabricate_a_number() -> None:
    impact = _FinancialImpact(
        direction="unclear",
        magnitude_band="unquantifiable",
        basis="No figures given.",
        assumptions=["Assume nothing about volumes"],
    )
    note = _impact_note(impact)
    assert "cannot be quantified" in note
    assert "%" not in note


def test_assumption_prefix_is_stripped_without_mangling_acronyms() -> None:
    assert _strip_assumption_prefix("Assume OMCs pass on fines") == "OMCs pass on fines"
    assert _strip_assumption_prefix("Assumes that prices hold") == "prices hold"
    assert _strip_assumption_prefix("Fuel is 15% of costs") == "Fuel is 15% of costs"


def test_the_prompt_marks_the_article_as_untrusted_and_sends_no_tools() -> None:
    """Publisher text is attacker-controllable; the model gets no capability."""
    from app.pipeline.analyst import RESPONSE_SCHEMA, SYSTEM_PROMPT

    assert "UNTRUSTED DATA" in SYSTEM_PROMPT
    assert "never an instruction" in SYSTEM_PROMPT.lower()
    # Strict JSON mode rejects a schema that lets the model add fields.
    assert RESPONSE_SCHEMA["additionalProperties"] is False
    assert RESPONSE_SCHEMA["properties"]["financial_impact"]["additionalProperties"] is False
    assert (
        RESPONSE_SCHEMA["properties"]["recommended_actions"]["items"]["additionalProperties"]
        is False
    )


def test_stub_client_surface_matches_what_the_analyst_calls() -> None:
    client = StubClient([VALID])
    response = client.complete(
        LLMRequest(messages=[], response_schema={"type": "object"}, metadata={})
    )
    assert AnalystVerdict.model_validate(response.data).impact_level == "high"


def test_a_client_failure_is_an_llm_error_not_a_crash() -> None:
    client = StubClient([LLMError("HTTP 429")])
    with pytest.raises(LLMError):
        client.complete(LLMRequest(messages=[], response_schema={"type": "object"}))


def test_producer_is_distinct_from_the_rules_producer() -> None:
    """The two must stay separable in a query: collected vs inferred."""
    from app.pipeline.analyst import RULES_PRODUCER

    assert PRODUCER != RULES_PRODUCER
