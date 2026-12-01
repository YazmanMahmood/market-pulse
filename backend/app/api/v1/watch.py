"""Watch topics, alert rules, and the alert inbox.

Three routers in one module because they are one feature: the owner says
what matters (`/watchlist`), says when to be interrupted about it
(`/alert-rules`), and reads the result (`/alerts`).

Tenant isolation follows the rule the rest of the API uses. The business is
resolved from the access token by `current_business`; no endpoint accepts a
business id, and every write re-reads its target with the business in the
`WHERE` clause rather than fetching by primary key and checking afterwards.
A row belonging to another tenant returns 404, not 403 -- a 403 confirms the
id exists, which is itself a cross-tenant leak.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.v1.intelligence import CurrentOwnedBusiness
from app.core.deps import DbDep
from app.core.errors import ConflictError, NotFoundError
from app.db.models.enums import AlertStatus
from app.db.models.intelligence import Alert
from app.db.models.watch import AlertDelivery, AlertRule, WatchTopic
from app.intelligence import alerting
from app.intelligence import watchlist as watchlist_service
from app.schemas.watch import (
    AlertOut,
    AlertPageOut,
    AlertRuleIn,
    AlertRuleOut,
    WatchlistOut,
    WatchTopicIn,
    WatchTopicOut,
    WatchTopicPatch,
)

watchlist_router = APIRouter(prefix="/watchlist", tags=["watchlist"])
rules_router = APIRouter(prefix="/alert-rules", tags=["alerts"])
alerts_router = APIRouter(prefix="/alerts", tags=["alerts"])

MAX_LIMIT = 100


# ---------------------------------------------------------------------------
# Watch topics
# ---------------------------------------------------------------------------


@watchlist_router.get("", response_model=WatchlistOut)
def read_watchlist(db: DbDep, business: CurrentOwnedBusiness) -> WatchlistOut:
    """Everything this business watches, generated entries included.

    Generated topics are returned alongside the owner's own rather than
    hidden, because a reader who cannot see what the configuration added
    cannot tell whether a gap is theirs to fill. `origin` distinguishes
    them, and only the owner's survive a configuration rebuild.
    """
    topics = db.scalars(
        select(WatchTopic)
        .where(WatchTopic.business_id == business.id)
        .order_by(WatchTopic.kind, WatchTopic.term)
    ).all()
    return WatchlistOut(
        topics=[WatchTopicOut.model_validate(topic) for topic in topics],
        max_topics=watchlist_service.MAX_ACTIVE_TOPICS,
        active_count=sum(1 for topic in topics if topic.active),
    )


@watchlist_router.post("", response_model=WatchTopicOut, status_code=status.HTTP_201_CREATED)
def add_watch_topic(
    db: DbDep, business: CurrentOwnedBusiness, payload: WatchTopicIn
) -> WatchTopicOut:
    """Add a topic, or reactivate the one already there for that term.

    Idempotent rather than 409: what an owner does after typing a supplier
    name and seeing nothing appear is type it again.
    """
    try:
        topic = watchlist_service.add_topic(
            db,
            business.id,
            kind=payload.kind,
            label=payload.label,
            notify=payload.notify,
        )
    except watchlist_service.WatchlistError as exc:
        raise ConflictError(str(exc)) from exc
    return WatchTopicOut.model_validate(topic)


@watchlist_router.patch("/{topic_id}", response_model=WatchTopicOut)
def update_watch_topic(
    db: DbDep, business: CurrentOwnedBusiness, topic_id: uuid.UUID, payload: WatchTopicPatch
) -> WatchTopicOut:
    topic = db.scalar(
        select(WatchTopic).where(WatchTopic.id == topic_id, WatchTopic.business_id == business.id)
    )
    if topic is None:
        raise NotFoundError("No such watch topic")
    if payload.notify is not None:
        topic.notify = payload.notify
    if payload.active is not None:
        topic.active = payload.active
    db.flush()
    return WatchTopicOut.model_validate(topic)


@watchlist_router.delete("/{topic_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_watch_topic(db: DbDep, business: CurrentOwnedBusiness, topic_id: uuid.UUID) -> Response:
    topic = db.scalar(
        select(WatchTopic).where(WatchTopic.id == topic_id, WatchTopic.business_id == business.id)
    )
    if topic is None:
        raise NotFoundError("No such watch topic")
    db.delete(topic)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Alert rules
# ---------------------------------------------------------------------------


def _rule_out(rule: AlertRule) -> AlertRuleOut:
    return AlertRuleOut(
        id=rule.id,
        name=rule.name,
        enabled=rule.enabled,
        channel=rule.channel,
        min_impact=rule.min_impact,
        event_taxonomy_keys=[str(key) for key in rule.event_taxonomy_keys],
        categories=[str(key) for key in rule.categories],
        region_keys=[str(key) for key in rule.region_keys],
        input_keys=[str(key) for key in rule.input_keys],
        requires_watch_topic=rule.requires_watch_topic,
        max_per_day=rule.max_per_day,
        last_fired_at=rule.last_fired_at,
        fired_count=rule.fired_count,
        created_at=rule.created_at,
        channel_can_deliver=rule.channel in alerting.DELIVERABLE,
    )


@rules_router.get("", response_model=list[AlertRuleOut])
def list_rules(db: DbDep, business: CurrentOwnedBusiness) -> list[AlertRuleOut]:
    rules = db.scalars(
        select(AlertRule).where(AlertRule.business_id == business.id).order_by(AlertRule.created_at)
    ).all()
    return [_rule_out(rule) for rule in rules]


@rules_router.post("", response_model=AlertRuleOut, status_code=status.HTTP_201_CREATED)
def create_rule(db: DbDep, business: CurrentOwnedBusiness, payload: AlertRuleIn) -> AlertRuleOut:
    rule = AlertRule(
        business_id=business.id,
        name=payload.name,
        enabled=payload.enabled,
        channel=payload.channel,
        min_impact=payload.min_impact,
        event_taxonomy_keys=list(payload.event_taxonomy_keys),
        categories=list(payload.categories),
        region_keys=list(payload.region_keys),
        input_keys=list(payload.input_keys),
        requires_watch_topic=payload.requires_watch_topic,
        max_per_day=payload.max_per_day,
    )
    db.add(rule)
    try:
        db.flush()
    except IntegrityError as exc:
        # The unique key is (business, name). Named rules are how an owner
        # finds the one that fired, so two with the same name is a real
        # conflict rather than something to silently disambiguate.
        db.rollback()
        raise ConflictError(f"A rule called '{payload.name}' already exists") from exc
    return _rule_out(rule)


@rules_router.put("/{rule_id}", response_model=AlertRuleOut)
def replace_rule(
    db: DbDep, business: CurrentOwnedBusiness, rule_id: uuid.UUID, payload: AlertRuleIn
) -> AlertRuleOut:
    rule = db.scalar(
        select(AlertRule).where(AlertRule.id == rule_id, AlertRule.business_id == business.id)
    )
    if rule is None:
        raise NotFoundError("No such alert rule")

    rule.name = payload.name
    rule.enabled = payload.enabled
    rule.channel = payload.channel
    rule.min_impact = payload.min_impact
    rule.event_taxonomy_keys = list(payload.event_taxonomy_keys)
    rule.categories = list(payload.categories)
    rule.region_keys = list(payload.region_keys)
    rule.input_keys = list(payload.input_keys)
    rule.requires_watch_topic = payload.requires_watch_topic
    rule.max_per_day = payload.max_per_day
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(f"A rule called '{payload.name}' already exists") from exc
    return _rule_out(rule)


@rules_router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(db: DbDep, business: CurrentOwnedBusiness, rule_id: uuid.UUID) -> Response:
    """Delete a rule. The alerts it already raised are kept.

    `alert_deliveries.rule_id` is ON DELETE SET NULL and `rule_name` is a
    copy, so the inbox still says which rule fired. Deleting the history
    along with the rule would quietly rewrite what the owner was told.
    """
    rule = db.scalar(
        select(AlertRule).where(AlertRule.id == rule_id, AlertRule.business_id == business.id)
    )
    if rule is None:
        raise NotFoundError("No such alert rule")
    db.delete(rule)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# The inbox
# ---------------------------------------------------------------------------


def _alert_out(alert: Alert, delivery: AlertDelivery | None) -> AlertOut:
    return AlertOut(
        id=alert.id,
        insight_id=alert.insight_id,
        channel=alert.channel,
        status=alert.status,
        title=alert.title,
        body=alert.body,
        created_at=alert.created_at,
        delivered_at=alert.delivered_at,
        read_at=alert.read_at,
        failure_reason=alert.failure_reason,
        rule_name=delivery.rule_name if delivery else None,
        reasons=delivery.reasons if delivery else [],
    )


@alerts_router.get("", response_model=AlertPageOut)
def list_alerts(
    db: DbDep,
    business: CurrentOwnedBusiness,
    unread_only: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AlertPageOut:
    """Every alert raised for this business, newest first.

    All three producers appear here -- rule engine, monitoring agent and
    social reader -- because an owner wants one place to look. `rule_name`
    is how they tell which produced a given row.
    """
    base = select(Alert).where(Alert.business_id == business.id)
    if unread_only:
        base = base.where(Alert.read_at.is_(None))

    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    unread = (
        db.scalar(
            select(func.count())
            .select_from(Alert)
            .where(Alert.business_id == business.id, Alert.read_at.is_(None))
        )
        or 0
    )
    rows = db.scalars(base.order_by(Alert.created_at.desc()).limit(limit).offset(offset)).all()

    deliveries = {
        delivery.alert_id: delivery
        for delivery in db.scalars(
            select(AlertDelivery).where(
                AlertDelivery.alert_id.in_([alert.id for alert in rows] or [uuid.uuid4()])
            )
        ).all()
    }
    return AlertPageOut(
        items=[_alert_out(alert, deliveries.get(alert.id)) for alert in rows],
        total=total,
        unread=unread,
        limit=limit,
        offset=offset,
    )


@alerts_router.post("/{alert_id}/read", response_model=AlertOut)
def mark_read(db: DbDep, business: CurrentOwnedBusiness, alert_id: uuid.UUID) -> AlertOut:
    alert = db.scalar(select(Alert).where(Alert.id == alert_id, Alert.business_id == business.id))
    if alert is None:
        raise NotFoundError("No such alert")
    if alert.read_at is None:
        alert.read_at = func.now()
        alert.status = AlertStatus.READ
        db.flush()
        db.refresh(alert)
    delivery = db.scalar(select(AlertDelivery).where(AlertDelivery.alert_id == alert.id))
    return _alert_out(alert, delivery)


@alerts_router.post("/read-all", response_model=AlertPageOut)
def mark_all_read(db: DbDep, business: CurrentOwnedBusiness) -> AlertPageOut:
    for alert in db.scalars(
        select(Alert).where(Alert.business_id == business.id, Alert.read_at.is_(None))
    ).all():
        alert.read_at = func.now()
        alert.status = AlertStatus.READ
    db.flush()
    return list_alerts(db, business)


@alerts_router.post("/evaluate", response_model=AlertPageOut)
def evaluate_now(
    db: DbDep,
    business: CurrentOwnedBusiness,
) -> AlertPageOut:
    """Run this business's rules over its recent matches, now.

    The scheduler does this on a timer; this exists so a newly written rule
    can be tried against what has already been collected instead of leaving
    the owner to wonder whether it works. It is cheap and idempotent -- an
    insight that already has an alert is skipped -- so it needs no rate
    limit of its own beyond the shared one on the router.
    """
    alerting.run_for_business(db, business)
    return list_alerts(db, business)
