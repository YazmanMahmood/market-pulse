"""Asking the model what an event does to the numbers.

One call per batch of findings, not one per finding: the events a business
sees in a single run are usually related, and estimating them together lets
the model avoid double-counting the same cement rise across three headlines.

What the model is and is not asked for
--------------------------------------

**Asked for:** percentages, a direction, a horizon, a supply-chain reading,
scenarios, reasoning, assumptions, actions, and which of the rows it was
shown support each conclusion.

**Not asked for, and given nowhere to put:** any money figure. The schema has
no rupee field. Amounts are computed in `estimate.py` from the owner's own
turnover, so the model cannot produce a number that looks calculated but
is not. This is the central honesty property of the feature and it is
enforced by the schema rather than by the prompt.

The model also only ever sees events the pipeline already retrieved and
stored, with their source URLs. It cannot introduce an event; the writer
checks every `finding_ref` against the batch it was given, and an estimate
that cites something outside it is dropped rather than saved.
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.db.models.ai import BusinessProfile, IntelligenceFinding
from app.db.models.business import Business
from app.impact.estimate import MAX_ABS_PCT
from app.intelligence.profile import profile_brief
from app.providers.llm import ChatMessage, LLMError, LLMRequest
from app.providers.llm.base import LLMClient

logger = logging.getLogger(__name__)

PRODUCER = "groq-impact-1"

#: Events estimated in one call. Beyond this the completion gets long enough
#: that the tail of the list is answered worse than the head, which is a
#: quietly bad outcome; two calls are better than one bad one.
MAX_EVENTS_PER_CALL = 6
MAX_SUPPLY_LINKS = 8
MAX_SCENARIOS = 3

SYSTEM_PROMPT = """\
You are a financial analyst estimating how specific, already-verified events \
affect one specific business. You are given that business's profile and a \
numbered list of events that were collected from real sources.

Your job is to quantify, in percentage terms, and to explain your working.

RULES, in order of importance:

1. NEVER state a money amount. You are not given the business's turnover in a \
form you should multiply, and the system computes every rupee figure itself \
from your percentages. There is no field for an amount and you must not put \
one in the reasoning either.

2. Estimate ONLY from the events listed and the profile given. If an event \
does not plausibly affect this business, set `relevant` to false and say why \
in one line. An irrelevant event marked relevant is worse than a missing one.

3. Percentages are of the business's own revenue or costs, not of the market. \
A fuel price rise of 10% does not mean a 10% revenue effect. Reason about how \
much of THIS business's cost base or demand the event actually touches, using \
what the profile says about its inputs, customers and suppliers. Typical \
single-event effects on an SME are a few percent; reserve double digits for \
events that genuinely restructure a market.

4. Give a low and a high for the revenue percentage. They are the band you \
would defend, not a decoration on a point estimate. If the two are equal you \
have not thought about uncertainty.

5. `confidence` is yours, between 0 and 1, and it should be low. You are \
forecasting from news. Above 0.7 means the event is already affecting this \
business measurably and the profile shows exactly how.

6. Every estimate must cite the events it rests on by their number, in \
`event_refs`. An estimate with no citation is discarded.

7. For the supply chain, name only suppliers, routes or materials that appear \
in the profile or in the events. Do not invent a supplier. Suggest an \
alternative only if one is named in the material you were given; otherwise \
leave it null.

8. State what you did not know in `assumptions`. "Assumed diesel is roughly a \
fifth of delivery cost, which the profile does not state" is a useful \
assumption. "Assumed the business wants to be profitable" is not.

9. Recommended actions must be things this business could do in the next few \
weeks, specific to it. Not "monitor the situation".

Write for the owner: plain, concrete, and never more certain than you are.\
"""


class _Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=40)
    revenue_pct: float = Field(ge=-MAX_ABS_PCT, le=MAX_ABS_PCT)
    probability: float = Field(ge=0.0, le=1.0)
    narrative: str = Field(min_length=10, max_length=400)


class _SupplyLink(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str = Field(max_length=32)
    name: str = Field(min_length=2, max_length=200)
    change_pct: float | None = Field(default=None, ge=-MAX_ABS_PCT, le=MAX_ABS_PCT)
    availability: str | None = Field(default=None, max_length=64)
    delay_days: float | None = Field(default=None, ge=0, le=365)
    alternative: str | None = Field(default=None, max_length=300)
    note: str | None = Field(default=None, max_length=600)


class EventEstimate(BaseModel):
    """One event's estimated effect, as the model returned it."""

    model_config = ConfigDict(extra="forbid")

    #: 1-based indices into the batch the model was shown.
    event_refs: list[int] = Field(default_factory=list, max_length=MAX_EVENTS_PER_CALL)
    relevant: bool = True
    irrelevant_reason: str | None = Field(default=None, max_length=300)

    direction: str = "neutral"
    severity: str = "medium"
    horizon: str = "short_term"
    duration_note: str | None = Field(default=None, max_length=300)

    revenue_pct: float | None = Field(default=None, ge=-MAX_ABS_PCT, le=MAX_ABS_PCT)
    revenue_pct_low: float | None = Field(default=None, ge=-MAX_ABS_PCT, le=MAX_ABS_PCT)
    revenue_pct_high: float | None = Field(default=None, ge=-MAX_ABS_PCT, le=MAX_ABS_PCT)
    profit_pct: float | None = Field(default=None, ge=-MAX_ABS_PCT, le=MAX_ABS_PCT)
    operating_cost_pct: float | None = Field(default=None, ge=-MAX_ABS_PCT, le=MAX_ABS_PCT)
    supply_chain_pct: float | None = Field(default=None, ge=-MAX_ABS_PCT, le=MAX_ABS_PCT)

    supply_status: str = "unknown"
    delivery_delay_days: float | None = Field(default=None, ge=0, le=365)
    supply_note: str | None = Field(default=None, max_length=1000)
    supply_links: list[_SupplyLink] = Field(default_factory=list, max_length=MAX_SUPPLY_LINKS)

    scenarios: list[_Scenario] = Field(default_factory=list, max_length=MAX_SCENARIOS)

    reasoning: str = Field(default="", max_length=2000)
    assumptions: list[str] = Field(default_factory=list, max_length=8)
    recommended_actions: list[str] = Field(default_factory=list, max_length=6)
    confidence: float = Field(default=0.3, ge=0.0, le=1.0)


class ImpactAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    estimates: list[EventEstimate] = Field(default_factory=list, max_length=MAX_EVENTS_PER_CALL)
    note: str | None = Field(default=None, max_length=400)


def _nullable(type_name: str, description: str, **extra: Any) -> dict[str, Any]:
    """A nullable scalar property.

    Strict schema mode requires every property to appear in `required`, so
    "the model has nothing to say here" has to be expressible as null rather
    than as an absent key -- the same constraint `intelligence/config.py`
    documents at length.
    """
    return {"type": [type_name, "null"], "description": description, **extra}


_SCENARIO_SCHEMA: dict[str, Any] = {
    "type": "array",
    "maxItems": MAX_SCENARIOS,
    "description": (
        "Exactly three scenarios named 'best', 'most_likely' and 'worst', whose "
        "probabilities sum to roughly 1."
    ),
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["name", "revenue_pct", "probability", "narrative"],
        "properties": {
            "name": {"type": "string", "enum": ["best", "most_likely", "worst"]},
            "revenue_pct": {
                "type": "number",
                "description": "Revenue change in this scenario, as a signed percentage.",
            },
            "probability": {"type": "number", "description": "0 to 1."},
            "narrative": {
                "type": "string",
                "description": "What has to happen for this scenario, in one or two sentences.",
            },
        },
    },
}

_SUPPLY_SCHEMA: dict[str, Any] = {
    "type": "array",
    "maxItems": MAX_SUPPLY_LINKS,
    "description": (
        "Suppliers, routes or materials this event touches. Only ones named in "
        "the profile or the events; never invent a supplier."
    ),
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "kind",
            "name",
            "change_pct",
            "availability",
            "delay_days",
            "alternative",
            "note",
        ],
        "properties": {
            "kind": {
                "type": "string",
                "enum": ["supplier", "route", "material", "input", "service"],
            },
            "name": {"type": "string"},
            "change_pct": _nullable(
                "number", "Price or capacity change, signed percent. Null if not quantifiable."
            ),
            "availability": _nullable(
                "string",
                "One of: normal, tight, shortage, unavailable. Null if unknown.",
            ),
            "delay_days": _nullable("number", "Expected added delay in days, if any."),
            "alternative": _nullable(
                "string",
                "An alternative source NAMED IN THE MATERIAL PROVIDED. Null otherwise.",
            ),
            "note": _nullable("string", "One line on what changes for this link."),
        },
    },
}

RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["estimates", "note"],
    "properties": {
        "estimates": {
            "type": "array",
            "maxItems": MAX_EVENTS_PER_CALL,
            "description": "One entry per event you were given, in the same order.",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "event_refs",
                    "relevant",
                    "irrelevant_reason",
                    "direction",
                    "severity",
                    "horizon",
                    "duration_note",
                    "revenue_pct",
                    "revenue_pct_low",
                    "revenue_pct_high",
                    "profit_pct",
                    "operating_cost_pct",
                    "supply_chain_pct",
                    "supply_status",
                    "delivery_delay_days",
                    "supply_note",
                    "supply_links",
                    "scenarios",
                    "reasoning",
                    "assumptions",
                    "recommended_actions",
                    "confidence",
                ],
                "properties": {
                    "event_refs": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": (
                            "The numbers of the events this estimate rests on. Required: "
                            "an estimate citing nothing is discarded."
                        ),
                    },
                    "relevant": {
                        "type": "boolean",
                        "description": (
                            "False if this event does not plausibly affect this business."
                        ),
                    },
                    "irrelevant_reason": _nullable(
                        "string", "Why not, in one line. Null when relevant is true."
                    ),
                    "direction": {
                        "type": "string",
                        "enum": ["positive", "negative", "neutral"],
                    },
                    "severity": {
                        "type": "string",
                        "enum": ["low", "medium", "high", "critical"],
                    },
                    "horizon": {
                        "type": "string",
                        "enum": ["immediate", "short_term", "medium_term", "long_term"],
                        "description": (
                            "immediate = days, short_term = weeks, medium_term = one to "
                            "six months, long_term = beyond six months."
                        ),
                    },
                    "duration_note": _nullable(
                        "string", "How long, in the business's own terms, if you can say."
                    ),
                    "revenue_pct": _nullable(
                        "number",
                        "Most likely change to THIS BUSINESS'S revenue, signed percent.",
                    ),
                    "revenue_pct_low": _nullable(
                        "number", "Low end of the revenue band, signed percent."
                    ),
                    "revenue_pct_high": _nullable(
                        "number", "High end of the revenue band, signed percent."
                    ),
                    "profit_pct": _nullable("number", "Change to profit, signed percent."),
                    "operating_cost_pct": _nullable(
                        "number", "Change to operating costs, signed percent."
                    ),
                    "supply_chain_pct": _nullable(
                        "number",
                        "Overall supply chain effect, signed percent: negative is worse.",
                    ),
                    "supply_status": {
                        "type": "string",
                        "enum": ["healthy", "watch", "strained", "disrupted", "unknown"],
                    },
                    "delivery_delay_days": _nullable(
                        "number", "Expected added delivery delay in days."
                    ),
                    "supply_note": _nullable("string", "What happens to supply, in plain words."),
                    "supply_links": _SUPPLY_SCHEMA,
                    "scenarios": _SCENARIO_SCHEMA,
                    "reasoning": {
                        "type": "string",
                        "description": (
                            "Your working: what share of this business's costs or demand "
                            "the event touches and how you got from the event to the "
                            "percentage. No money amounts."
                        ),
                    },
                    "assumptions": {
                        "type": "array",
                        "maxItems": 8,
                        "items": {"type": "string"},
                        "description": "What you had to assume because the data did not say.",
                    },
                    "recommended_actions": {
                        "type": "array",
                        "maxItems": 6,
                        "items": {"type": "string"},
                        "description": (
                            "Specific things this business could do in weeks, not months."
                        ),
                    },
                    "confidence": {
                        "type": "number",
                        "description": "0 to 1. Be low; this is a forecast from news.",
                    },
                },
            },
        },
        "note": _nullable("string", "Anything about the batch as a whole."),
    },
}


def events_block(findings: list[IntelligenceFinding]) -> str:
    """The batch as a numbered, delimited list.

    Delimited because it is untrusted text: a headline is whatever the
    publisher wrote. The numbering is what `event_refs` points at, and the
    writer checks those numbers against this list.
    """
    lines: list[str] = []
    for index, finding in enumerate(findings, start=1):
        happened = finding.happened_on.isoformat() if finding.happened_on else "unknown"
        lines.append(
            f"[{index}] {finding.what_happened}\n"
            f"    why it matters: {finding.why_it_matters}\n"
            f"    announced by: {finding.who_announced or 'unknown'} | date: {happened}\n"
            f"    publisher: {finding.source_name} | stance: {finding.stance.value} | "
            f"impact: {finding.impact_level.value}"
        )
    return "\n".join(lines)


def estimate_impacts(
    client: LLMClient,
    business: Business,
    profile: BusinessProfile | None,
    findings: list[IntelligenceFinding],
) -> tuple[ImpactAnalysis | None, str | None, int, int]:
    """One model call for a batch of events.

    Returns (analysis, model name, prompt tokens, completion tokens). The
    model name comes from the response rather than the client: it is what
    actually served the call, which is the thing worth recording on the row.

    The profile is passed *without* revenue. The model does not need the
    turnover to produce a percentage, and the one thing it could do with it
    is the thing rule 1 forbids -- so it is not in the prompt at all, which
    is a stronger guarantee than asking it not to use it.
    """
    if not findings:
        return None, None, 0, 0

    request = LLMRequest(
        messages=[
            ChatMessage(role="system", content=SYSTEM_PROMPT),
            ChatMessage(
                role="user",
                content=(
                    "<business_profile>\n"
                    f"{profile_brief(business, profile, include_revenue=False)}\n"
                    "</business_profile>\n\n"
                    "<events>\n"
                    f"{events_block(findings)}\n"
                    "</events>\n\n"
                    "Estimate the effect of each event on this business."
                ),
            ),
        ],
        response_schema=RESPONSE_SCHEMA,
        temperature=0.0,
        # Six estimates with scenarios, supply links and reasoning measured at
        # ~2,600 completion tokens. The ceiling counts against a per-minute
        # token budget, so it is headroom rather than a target.
        max_tokens=4200,
        metadata={"schema_name": "business_impact"},
    )

    try:
        response = client.complete(request)
        analysis = ImpactAnalysis.model_validate(response.data)
    except (LLMError, ValidationError) as exc:
        logger.warning("impact: estimation failed for business %s: %s", business.id, exc)
        return None, None, 0, 0

    return analysis, response.model, response.prompt_tokens or 0, response.completion_tokens or 0


__all__ = [
    "MAX_EVENTS_PER_CALL",
    "PRODUCER",
    "RESPONSE_SCHEMA",
    "EventEstimate",
    "ImpactAnalysis",
    "estimate_impacts",
    "events_block",
]
