"""The AI layer's endpoints: onboarding, profile, configuration, findings.

Tenant isolation
----------------
Every route resolves the business from the access token, exactly as
`intelligence.py` does. No route accepts a business id, so there is nothing
for a caller to substitute. A finding addressed by id that belongs to another
tenant returns 404 rather than 403, because a 403 would confirm the id exists.

Availability
------------
Everything conversational depends on a configured model. When there is none,
or Groq refuses, these routes return 503 with a message the UI can show --
and the original four-step onboarding form, which needs no model at all, is
still there. A platform whose signup flow dies with its inference provider is
not one anybody should run.

Cost
----
`POST /ai/monitor` is the only route that can start a monitoring pass on
demand. It is rate limited, and it still obeys the interval and watermark
checks unless the caller is the owner asking for a forced refresh.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.deps import CurrentUser, DbDep, RateLimit
from app.core.errors import ConflictError, NotFoundError, ServiceUnavailableError
from app.db.models.ai import (
    AIToolCall,
    BusinessProfile,
    IntelligenceConfig,
    IntelligenceFinding,
    IntelligenceRun,
    OnboardingSession,
)
from app.db.models.business import Business
from app.db.models.enums import AuditAction, OnboardingStatus
from app.db.models.intelligence import ChatMessage as StoredChatMessage
from app.db.models.intelligence import Conversation
from app.intelligence import ask as ask_service
from app.intelligence import onboarding as onboarding_service
from app.intelligence.config import (
    FALLBACK_PRODUCER,
    ConfigUnavailableError,
    active_config,
    generate_config,
)
from app.intelligence.orchestrator import last_run, run_for_business
from app.intelligence.profile import (
    LIST_FIELDS,
    completeness,
    get_profile,
    missing_fields,
    normalise_value,
    read_revenue,
    ready_to_complete,
    seal_revenue,
)
from app.intelligence.profile import PROFILE_FIELDS as _PROFILE_FIELDS
from app.providers.llm import LLMError, get_llm_client
from app.schemas.ai import (
    AIStatusOut,
    AnswerOut,
    AskIn,
    CitationOut,
    CitedFactOut,
    ConfigOut,
    ConversationDetailOut,
    ConversationOut,
    ConversationTurnOut,
    EstimateOut,
    FindingFactsOut,
    FindingInterpretationOut,
    FindingOut,
    FindingPageOut,
    OnboardingCompleteOut,
    OnboardingMessageIn,
    OnboardingStateOut,
    OnboardingTurnOut,
    ProfileOut,
    ProfileUpdateIn,
    RunOut,
    ToolCallOut,
)
from app.services import audit

router = APIRouter(prefix="/ai", tags=["ai"])

MAX_LIMIT = 50
_FIELDS_BY_NAME = {field.name: field for field in _PROFILE_FIELDS}


def current_business(db: DbDep, user: CurrentUser) -> Business:
    """The caller's business, resolved from the token and nothing else."""
    business = db.scalar(select(Business).where(Business.owner_user_id == user.id))
    if business is None:
        raise NotFoundError("Complete onboarding first")
    return business


OwnedBusiness = Annotated[Business, Depends(current_business)]


# ---------------------------------------------------------------------------
# Onboarding
# ---------------------------------------------------------------------------


def _state(onboarding: OnboardingSession) -> OnboardingStateOut:
    collected = {
        key: value for key, value in (onboarding.collected or {}).items() if not key.startswith("_")
    }
    skipped = list(onboarding.skipped_fields or [])
    return OnboardingStateOut(
        session_id=onboarding.id,
        status=onboarding.status.value,
        messages=list(onboarding.messages or []),
        collected=collected,
        skipped=skipped,
        missing=missing_fields(collected, skipped),
        completeness=completeness(collected, skipped),
        can_complete=ready_to_complete(collected),
        turns=onboarding.turns,
    )


@router.post("/onboarding/start", response_model=OnboardingStateOut)
def start_onboarding(db: DbDep, user: CurrentUser) -> OnboardingStateOut:
    """Open or resume the conversation.

    Returning the existing thread rather than starting a new one matters:
    onboarding is interrupted constantly, and losing nine answers because
    someone closed a tab would be the product's fault, not theirs.
    """
    existing = db.scalar(select(Business).where(Business.owner_user_id == user.id))
    if existing is not None:
        raise ConflictError("This account already has a business")
    return _state(onboarding_service.start_session(db, user))


@router.post("/onboarding/message", response_model=OnboardingTurnOut)
def send_onboarding_message(
    payload: OnboardingMessageIn,
    db: DbDep,
    user: CurrentUser,
    _: Annotated[None, Depends(RateLimit("auth"))],
) -> OnboardingTurnOut:
    onboarding = db.scalar(
        select(OnboardingSession)
        .where(
            OnboardingSession.user_id == user.id,
            OnboardingSession.status == OnboardingStatus.ACTIVE,
        )
        .order_by(OnboardingSession.created_at.desc())
    )
    if onboarding is None:
        raise NotFoundError("No onboarding conversation in progress")

    try:
        result = onboarding_service.respond(db, onboarding, payload.message)
    except onboarding_service.OnboardingUnavailableError as exc:
        raise ServiceUnavailableError(str(exc)) from exc

    return OnboardingTurnOut(
        session_id=onboarding.id,
        reply=result.reply,
        suggestions=result.suggestions,
        collected=result.collected,
        skipped=result.skipped,
        missing=result.missing,
        completeness=result.completeness,
        ready=result.ready,
        can_complete=result.can_complete,
        turns=onboarding.turns,
    )


@router.post(
    "/onboarding/complete",
    response_model=OnboardingCompleteOut,
    status_code=status.HTTP_201_CREATED,
)
def complete_onboarding(db: DbDep, user: CurrentUser) -> OnboardingCompleteOut:
    """Create the business, then its intelligence configuration.

    The configuration is attempted in the same request because a business
    that lands on the dashboard with nothing configured has nothing to show.
    A failure here is reported, not raised: the business exists either way,
    and the configuration can be generated again from the profile page.
    """
    onboarding = db.scalar(
        select(OnboardingSession)
        .where(
            OnboardingSession.user_id == user.id,
            OnboardingSession.status == OnboardingStatus.ACTIVE,
        )
        .order_by(OnboardingSession.created_at.desc())
    )
    if onboarding is None:
        raise NotFoundError("No onboarding conversation in progress")

    try:
        business, profile = onboarding_service.complete_session(db, onboarding, user)
    except ValueError as exc:
        raise ConflictError(str(exc)) from exc

    audit.record(
        db,
        action=AuditAction.BUSINESS_CREATED,
        user_id=user.id,
        business_id=business.id,
        request=None,
        meta={"via": "ai_onboarding", "category": business.category_key},
    )

    version: int | None = None
    generated = False
    note: str | None = None
    try:
        config = generate_config(db, business, profile=profile)
        version = config.version
        generated = True
        if config.producer == FALLBACK_PRODUCER:
            # A configuration exists and monitoring will run; it is just the
            # generic industry one rather than one written around this
            # business. Saying so is what makes "Regenerate" meaningful.
            note = (
                "Monitoring is set up from the industry catalog because the AI "
                "configuration was not available. Regenerate it from the profile "
                "page for one written around your business."
            )
    except ConfigUnavailableError as exc:
        note = str(exc)

    mapped = business.category_key != "unmapped" and business.city_key != "unmapped"
    if not mapped:
        note = (
            "Your industry or city did not match the platform's catalog, so matching "
            "is paused until you pick one on the profile page."
        )

    return OnboardingCompleteOut(
        business_id=business.id,
        name=business.name,
        category_key=business.category_key,
        city_key=business.city_key,
        catalog_mapped=mapped,
        config_version=version,
        config_generated=generated,
        note=note,
    )


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------


def _profile_out(profile: BusinessProfile) -> ProfileOut:
    revenue = read_revenue(profile)
    historical = revenue.get("historical_revenue") or []
    return ProfileOut(
        business_id=profile.business_id,
        industry=profile.industry,
        sub_industry=profile.sub_industry,
        description=profile.description,
        operating_cities=list(profile.operating_cities or []),
        operating_regions=list(profile.operating_regions or []),
        products_services=list(profile.products_services or []),
        suppliers=list(profile.suppliers or []),
        competitors=list(profile.competitors or []),
        major_expenses=list(profile.major_expenses or []),
        risks=list(profile.risks or []),
        goals=list(profile.goals or []),
        market_dependencies=list(profile.market_dependencies or []),
        revenue_range=revenue.get("revenue_range"),
        historical_revenue=list(historical) if isinstance(historical, list) else [str(historical)],
        category_key=profile.category_key,
        category_confidence=profile.category_confidence,
        category_rationale=profile.category_rationale,
        skipped_fields=list(profile.skipped_fields or []),
        completeness=profile.completeness,
        producer=profile.producer,
        model=profile.model,
        updated_at=profile.updated_at,
    )


@router.get("/profile", response_model=ProfileOut)
def read_my_profile(db: DbDep, business: OwnedBusiness) -> ProfileOut:
    profile = get_profile(db, business.id)
    if profile is None:
        raise NotFoundError("No conversational profile for this business")
    return _profile_out(profile)


@router.patch("/profile", response_model=ProfileOut)
def update_my_profile(
    payload: ProfileUpdateIn, db: DbDep, user: CurrentUser, business: OwnedBusiness
) -> ProfileOut:
    """Edit any answer, including ones that were skipped.

    A profile row is created if the business was onboarded through the form
    rather than the assistant -- which is how a demo tenant gets a profile
    without redoing its setup.
    """
    profile = get_profile(db, business.id)
    if profile is None:
        profile = BusinessProfile(business_id=business.id, producer="manual-1")
        db.add(profile)
        db.flush()

    changes = payload.model_dump(exclude_unset=True)
    revenue = read_revenue(profile)
    revenue_changed = False

    for name, value in changes.items():
        field = _FIELDS_BY_NAME.get(name)
        cleaned = normalise_value(field, value) if field is not None else value
        if name in {"revenue_range", "historical_revenue"}:
            revenue_changed = True
            if cleaned:
                revenue[name] = cleaned
            else:
                revenue.pop(name, None)
            continue
        if cleaned is None:
            # Clearing a list field means an empty list, not NULL: the column
            # is not nullable and the UI reads it as "nothing listed".
            cleaned = [] if name in LIST_FIELDS else None
        setattr(profile, name, cleaned)

    if revenue_changed:
        seal_revenue(profile, revenue)

    # An edited field is no longer skipped.
    answered = {name for name in changes if changes[name]}
    profile.skipped_fields = [
        name for name in list(profile.skipped_fields or []) if name not in answered
    ]
    collected = {
        name: getattr(profile, name, None)
        for name in _FIELDS_BY_NAME
        if name not in {"name", "revenue_range", "historical_revenue"}
        and getattr(profile, name, None)
    }
    collected["name"] = business.name
    for key in ("revenue_range", "historical_revenue"):
        if revenue.get(key):
            collected[key] = revenue[key]
    profile.completeness = completeness(collected, list(profile.skipped_fields or []))

    db.flush()
    audit.record(
        db,
        action=AuditAction.BUSINESS_UPDATED,
        user_id=user.id,
        business_id=business.id,
        request=None,
        meta={"via": "ai_profile", "fields": sorted(changes)},
    )
    return _profile_out(profile)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@router.get("/config", response_model=ConfigOut)
def read_config(db: DbDep, business: OwnedBusiness) -> ConfigOut:
    config = active_config(db, business.id)
    if config is None:
        raise NotFoundError("No intelligence configuration yet")
    return ConfigOut.model_validate(config)


@router.get("/config/history", response_model=list[ConfigOut])
def read_config_history(db: DbDep, business: OwnedBusiness) -> list[ConfigOut]:
    """Every version, newest first. A configuration change is a visible event."""
    rows = db.scalars(
        select(IntelligenceConfig)
        .where(IntelligenceConfig.business_id == business.id)
        .order_by(IntelligenceConfig.version.desc())
        .limit(20)
    ).all()
    return [ConfigOut.model_validate(row) for row in rows]


@router.post("/config/regenerate", response_model=ConfigOut)
def regenerate_config(
    db: DbDep,
    business: OwnedBusiness,
    _: Annotated[None, Depends(RateLimit("upload"))],
) -> ConfigOut:
    try:
        config = generate_config(db, business)
    except ConfigUnavailableError as exc:
        raise ServiceUnavailableError(str(exc)) from exc
    return ConfigOut.model_validate(config)


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------


def _finding_out(row: IntelligenceFinding) -> FindingOut:
    return FindingOut(
        id=row.id,
        facts=FindingFactsOut(
            what_happened=row.what_happened,
            who_announced=row.who_announced,
            happened_on=row.happened_on,
            source_name=row.source_name,
            source_url=row.source_url,
            evidence=list(row.evidence or []),
        ),
        interpretation=FindingInterpretationOut(
            industry=row.industry,
            affected_cities=list(row.affected_cities or []),
            why_it_matters=row.why_it_matters,
            positive_impact=row.positive_impact,
            negative_impact=row.negative_impact,
            recommended_action=row.recommended_action,
            assumptions=list(row.assumptions or []),
            stance=row.stance,
            impact_level=row.impact_level,
            confidence=row.confidence,
            producer=row.producer,
            model=row.model,
        ),
        created_at=row.created_at,
        read_at=row.read_at,
        dismissed_at=row.dismissed_at,
    )


@router.get("/findings", response_model=FindingPageOut)
def read_findings(
    db: DbDep,
    business: OwnedBusiness,
    stance: Annotated[str | None, Query()] = None,
    include_dismissed: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> FindingPageOut:
    query = select(IntelligenceFinding).where(IntelligenceFinding.business_id == business.id)
    if not include_dismissed:
        query = query.where(IntelligenceFinding.dismissed_at.is_(None))
    if stance:
        query = query.where(IntelligenceFinding.stance == stance)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(IntelligenceFinding.created_at.desc()).limit(limit).offset(offset)
    ).all()
    return FindingPageOut(
        items=[_finding_out(row) for row in rows], total=total, limit=limit, offset=offset
    )


def _owned_finding(db: DbDep, business: Business, finding_id: uuid.UUID) -> IntelligenceFinding:
    row = db.scalar(
        select(IntelligenceFinding).where(
            IntelligenceFinding.id == finding_id,
            IntelligenceFinding.business_id == business.id,
        )
    )
    if row is None:
        # 404, not 403: confirming the id exists would leak another tenant's row.
        raise NotFoundError("Finding not found")
    return row


@router.get("/findings/{finding_id}", response_model=FindingOut)
def read_finding(finding_id: uuid.UUID, db: DbDep, business: OwnedBusiness) -> FindingOut:
    from datetime import UTC, datetime

    row = _owned_finding(db, business, finding_id)
    if row.read_at is None:
        row.read_at = datetime.now(UTC)
    return _finding_out(row)


@router.post("/findings/{finding_id}/dismiss", response_model=FindingOut)
def dismiss_finding(finding_id: uuid.UUID, db: DbDep, business: OwnedBusiness) -> FindingOut:
    from datetime import UTC, datetime

    row = _owned_finding(db, business, finding_id)
    row.dismissed_at = datetime.now(UTC)
    return _finding_out(row)


# ---------------------------------------------------------------------------
# Runs, tool calls, status
# ---------------------------------------------------------------------------


@router.get("/runs", response_model=list[RunOut])
def read_runs(db: DbDep, business: OwnedBusiness) -> list[RunOut]:
    """What the monitoring agent has done, including what it skipped and why."""
    rows = db.scalars(
        select(IntelligenceRun)
        .where(IntelligenceRun.business_id == business.id)
        .order_by(IntelligenceRun.started_at.desc())
        .limit(20)
    ).all()
    return [RunOut.model_validate(row) for row in rows]


@router.get("/tool-calls", response_model=list[ToolCallOut])
def read_tool_calls(
    db: DbDep,
    business: OwnedBusiness,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 25,
) -> list[ToolCallOut]:
    """Every query the model asked the backend to run on this tenant's behalf."""
    rows = db.scalars(
        select(AIToolCall)
        .where(AIToolCall.business_id == business.id)
        .order_by(AIToolCall.created_at.desc())
        .limit(limit)
    ).all()
    return [ToolCallOut.model_validate(row) for row in rows]


@router.post("/monitor", response_model=RunOut)
def trigger_monitoring(
    db: DbDep,
    business: OwnedBusiness,
    _: Annotated[None, Depends(RateLimit("upload"))],
    force: Annotated[bool, Query()] = False,
) -> RunOut:
    """Run a pass now.

    `force` skips the interval and watermark checks. It is the owner's own
    token budget, and "refresh" that silently does nothing is worse than one
    that costs a few thousand tokens.
    """
    run_for_business(db, business, trigger="manual", force=force)
    row = last_run(db, business.id)
    if row is None:  # pragma: no cover - run_for_business always writes one
        raise ServiceUnavailableError("The monitoring run did not start")
    return RunOut.model_validate(row)


@router.get("/status", response_model=AIStatusOut)
def read_status(db: DbDep, business: OwnedBusiness) -> AIStatusOut:
    profile = get_profile(db, business.id)
    config = active_config(db, business.id)
    run = last_run(db, business.id)

    total = (
        db.scalar(
            select(func.count())
            .select_from(IntelligenceFinding)
            .where(
                IntelligenceFinding.business_id == business.id,
                IntelligenceFinding.dismissed_at.is_(None),
            )
        )
        or 0
    )
    unread = (
        db.scalar(
            select(func.count())
            .select_from(IntelligenceFinding)
            .where(
                IntelligenceFinding.business_id == business.id,
                IntelligenceFinding.dismissed_at.is_(None),
                IntelligenceFinding.read_at.is_(None),
            )
        )
        or 0
    )

    return AIStatusOut(
        llm_enabled=get_llm_client().is_enabled,
        has_profile=profile is not None,
        has_config=config is not None,
        config_version=config.version if config is not None else None,
        monitoring_frequency_hours=(
            config.monitoring_frequency_hours if config is not None else None
        ),
        findings_total=total,
        unread_findings=unread,
        last_run_at=run.started_at if run is not None else None,
        last_run_status=run.status if run is not None else None,
        last_run_note=run.note if run is not None else None,
    )


# ---------------------------------------------------------------------------
# Ask the analyst
# ---------------------------------------------------------------------------


def _citation_out(payload: dict[str, Any]) -> CitationOut:
    return CitationOut(
        url=str(payload.get("url", "")),
        title=str(payload.get("title", "")),
        source_name=str(payload.get("source_name", "")),
        published_on=payload.get("published_on"),
        kind=str(payload.get("kind", "")),
    )


@router.post("/ask", response_model=AnswerOut)
def ask_analyst(
    db: DbDep,
    business: OwnedBusiness,
    payload: AskIn,
    _: Annotated[None, Depends(RateLimit("upload"))],
) -> AnswerOut:
    """Ask a question about this business, its market or its competitors.

    The retrieval behind the answer is the monitoring agent's own: same tool
    registry, same tenant filter, same ledger. So an answer cannot reach a
    row the agent could not reach, and cannot cite a source the backend did
    not fetch.

    Rate limited on the shared `upload` bucket because each question costs
    up to four planning turns plus one answer call against the owner's model
    quota, which is the same shape of cost as a forced monitoring pass.
    """
    client = get_llm_client()
    if not client.is_enabled:
        raise ServiceUnavailableError(
            "The analyst needs a language model. None is configured, so there is "
            "nothing to answer with -- the feed, search and alerts all still work."
        )

    conversation = ask_service.get_or_create_conversation(
        db, business, payload.conversation_id, payload.question
    )
    if conversation is None:
        # The id exists but belongs to someone else. 404, not 403: a 403
        # confirms it exists, which is itself a cross-tenant leak.
        raise NotFoundError("No such conversation")

    try:
        result = ask_service.ask(db, business, client, payload.question, conversation=conversation)
    except LLMError as exc:
        raise ServiceUnavailableError(
            f"The analyst could not be reached ({type(exc).__name__}). Your question "
            "was not lost; try again in a moment."
        ) from exc

    reply = ask_service.record_turn(
        db, conversation, payload.question, result, model=get_settings().llm_model
    )
    return AnswerOut(
        conversation_id=conversation.id,
        message_id=reply.id,
        question=payload.question,
        answer=result.answer,
        facts=[CitedFactOut(**fact) for fact in result.facts],
        estimates=[EstimateOut(**estimate) for estimate in result.estimates],
        citations=[
            CitationOut(
                url=citation.url,
                title=citation.title,
                source_name=citation.source_name,
                published_on=citation.published_on,
                kind=citation.kind,
            )
            for citation in result.citations
        ],
        insufficient_evidence=result.insufficient_evidence,
        follow_up=result.follow_up,
        rows_retrieved=result.rows_retrieved,
        tool_calls=result.tool_calls,
        rejected_citations=result.rejected_citations,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        retrieval_note=result.retrieval_note,
    )


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(db: DbDep, business: OwnedBusiness) -> list[ConversationOut]:
    rows = db.execute(
        select(Conversation, func.count(StoredChatMessage.id))
        .outerjoin(StoredChatMessage, StoredChatMessage.conversation_id == Conversation.id)
        .where(Conversation.business_id == business.id)
        .group_by(Conversation.id)
        .order_by(Conversation.updated_at.desc())
        .limit(MAX_LIMIT)
    ).all()
    return [
        ConversationOut(
            id=conversation.id,
            title=conversation.title,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
            message_count=count,
        )
        for conversation, count in rows
    ]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailOut)
def read_conversation(
    db: DbDep, business: OwnedBusiness, conversation_id: uuid.UUID
) -> ConversationDetailOut:
    conversation = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.business_id == business.id
        )
    )
    if conversation is None:
        raise NotFoundError("No such conversation")

    messages = db.scalars(
        select(StoredChatMessage)
        .where(StoredChatMessage.conversation_id == conversation.id)
        .order_by(StoredChatMessage.created_at)
    ).all()
    return ConversationDetailOut(
        id=conversation.id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        message_count=len(messages),
        messages=[
            ConversationTurnOut(
                id=message.id,
                role=message.role,
                content=message.content,
                citations=[
                    _citation_out(item)
                    for item in (message.citations or ())
                    if isinstance(item, dict)
                ],
                insufficient_evidence=message.insufficient_evidence,
                created_at=message.created_at,
            )
            for message in messages
        ],
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(db: DbDep, business: OwnedBusiness, conversation_id: uuid.UUID) -> Response:
    conversation = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.business_id == business.id
        )
    )
    if conversation is None:
        raise NotFoundError("No such conversation")
    db.delete(conversation)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
