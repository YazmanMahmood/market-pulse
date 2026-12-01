"""Turning matched insights into alerts, according to rules the owner wrote.

`alerts` already existed and was already written by two producers -- the
monitoring agent and the social reader -- against a single per-channel
impact threshold. What it had no way to express is the thing owners
actually ask for: *"tell me about supply disruptions, but only when they
name someone I buy from"*. That needs the business-event axis and the
watchlist, which is why this module arrives after both.

Idempotence without a watermark
-------------------------------
A pass evaluates matches from the last `LOOKBACK` days that have no alert
row for this (business, insight) pair yet. There is no "last evaluated"
column, deliberately: a watermark that advances past a crash loses the
alerts in the gap silently, and a watermark that does not advance replays
them. Keying on the alert's own existence makes a re-run cost a query and
produce nothing, which is the behaviour a scheduled job should have.

`LOOKBACK` is what stops a first run, or a re-match after a profile edit,
from alerting on a year of archive at once. An insight older than that can
still be found by search; it is just not news.

Caps are per rule and per day
-----------------------------
`max_per_day` is a ceiling, not a target. A rule that would fire thirty
times before lunch has been written wrongly, and the useful failure is a
quiet cap with a visible counter rather than thirty interruptions. The cap
is counted from `alerts` rather than from `alert_rules.fired_count`, so
that resetting a counter cannot be used to get around it and a deleted
alert genuinely frees a slot.

What this does not do
---------------------
Nothing here sends anything. A rule may name a channel, but only `in_app`
has a delivery path, and `IMPLEMENTATION.md` records why: no email or
WhatsApp provider is configured. A rule naming an undeliverable channel
still creates the in-app row -- losing the alert as well as the delivery
would be the worse failure -- and the row says which channel was asked for.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.catalog.events import event_type_label
from app.db.models.business import Business
from app.db.models.enums import AlertChannel, AlertStatus, ImpactLevel
from app.db.models.intelligence import Alert, Insight, InsightMatch
from app.db.models.watch import AlertDelivery, AlertRule
from app.intelligence.watchlist import Watchlist

logger = logging.getLogger(__name__)

#: How far back a pass will look for matches it has not alerted on.
LOOKBACK = timedelta(days=7)

#: Most matches one pass examines, so a backlog cannot turn into a long
#: transaction. The rest are picked up by the next pass.
MAX_PER_PASS = 200

#: Ordered so a rule's `min_impact` can be compared with `>=`.
_IMPACT_ORDER: dict[ImpactLevel, int] = {
    ImpactLevel.LOW: 0,
    ImpactLevel.MEDIUM: 1,
    ImpactLevel.HIGH: 2,
    ImpactLevel.CRITICAL: 3,
}

#: Channels that can actually deliver today. Everything else records the
#: request and delivers in-app; see the module docstring.
DELIVERABLE: frozenset[AlertChannel] = frozenset({AlertChannel.IN_APP})


@dataclass(slots=True)
class AlertStats:
    considered: int = 0
    raised: int = 0
    capped: int = 0
    rules: int = 0

    def summary(self) -> str:
        return (
            f"{self.rules} rules over {self.considered} matches -> "
            f"{self.raised} alerts, {self.capped} suppressed by a daily cap"
        )


# ---------------------------------------------------------------------------
# Rule evaluation
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RuleVerdict:
    fired: bool
    reasons: list[dict[str, str]] = field(default_factory=list)


def evaluate_rule(rule: AlertRule, insight: Insight, *, watch_labels: list[str]) -> RuleVerdict:
    """Does this insight satisfy this rule, and which clauses said so.

    Every list filter reads "empty means do not filter on this". That is the
    only interpretation under which a newly created rule with nothing filled
    in does something useful, and it is the one the UI creates rules under.
    """
    reasons: list[dict[str, str]] = []

    if _IMPACT_ORDER.get(insight.impact_level, 0) < _IMPACT_ORDER.get(rule.min_impact, 0):
        return RuleVerdict(fired=False)
    reasons.append(
        {"kind": "impact", "detail": f"impact {insight.impact_level.value}, at or above your floor"}
    )

    if rule.event_taxonomy_keys:
        if insight.event_taxonomy_key not in rule.event_taxonomy_keys:
            return RuleVerdict(fired=False)
        label = event_type_label(insight.event_taxonomy_key) or insight.event_taxonomy_key
        reasons.append({"kind": "event", "detail": f"business event: {label}"})

    if rule.categories and insight.category.value not in rule.categories:
        return RuleVerdict(fired=False)
    if rule.categories:
        reasons.append({"kind": "category", "detail": f"category: {insight.category.value}"})

    if rule.region_keys:
        shared = sorted(set(insight.region_keys or ()) & set(rule.region_keys))
        if not shared:
            return RuleVerdict(fired=False)
        reasons.append({"kind": "region", "detail": f"mentions {', '.join(shared)}"})

    if rule.input_keys:
        shared = sorted(set(insight.input_keys or ()) & set(rule.input_keys))
        if not shared:
            return RuleVerdict(fired=False)
        reasons.append({"kind": "input", "detail": f"affects {', '.join(shared)}"})

    if rule.requires_watch_topic:
        if not watch_labels:
            return RuleVerdict(fired=False)
        reasons.append(
            {"kind": "watch", "detail": f"names what you watch: {', '.join(sorted(watch_labels))}"}
        )

    return RuleVerdict(fired=True, reasons=reasons)


# ---------------------------------------------------------------------------
# A pass
# ---------------------------------------------------------------------------


def _fired_today(session: Session, rule: AlertRule, *, now: datetime) -> int:
    """How many alerts this rule has produced since midnight UTC.

    Counted from `alerts` through `alert_deliveries` rather than from
    `fired_count`, so clearing a counter cannot defeat the cap and deleting
    an alert genuinely frees a slot.
    """
    since = datetime.combine(now.date(), datetime.min.time(), tzinfo=UTC)
    return (
        session.scalar(
            select(func.count())
            .select_from(AlertDelivery)
            .join(Alert, Alert.id == AlertDelivery.alert_id)
            .where(AlertDelivery.rule_id == rule.id, Alert.created_at >= since)
        )
        or 0
    )


def _already_alerted(session: Session, business_id: Any, insight_id: Any) -> bool:
    return (
        session.scalar(
            select(Alert.id).where(Alert.business_id == business_id, Alert.insight_id == insight_id)
        )
        is not None
    )


def _body(insight: Insight, reasons: list[dict[str, str]]) -> str:
    """The alert text: the publisher's words, then why it reached you.

    Nothing is generated here. The summary is the publisher's own, and the
    reasons are the rule's clauses restated -- so an alert cannot assert
    something the stored row does not already say.
    """
    lines = [insight.summary.strip()]
    if reasons:
        lines.append("")
        lines.extend(f"- {reason['detail']}" for reason in reasons)
    if insight.source_name:
        lines.append("")
        lines.append(f"Source: {insight.source_name}")
    return "\n".join(lines)


def run_for_business(
    session: Session, business: Business, *, now: datetime | None = None
) -> AlertStats:
    """Evaluate this business's rules over its recent, un-alerted matches."""
    moment = now or datetime.now(UTC)
    stats = AlertStats()

    rules = list(
        session.scalars(
            select(AlertRule)
            .where(AlertRule.business_id == business.id, AlertRule.enabled.is_(True))
            .order_by(AlertRule.created_at)
        ).all()
    )
    stats.rules = len(rules)
    if not rules:
        return stats

    rows = session.execute(
        select(InsightMatch, Insight)
        .join(Insight, Insight.id == InsightMatch.insight_id)
        .where(
            InsightMatch.business_id == business.id,
            InsightMatch.dismissed_at.is_(None),
            InsightMatch.created_at >= moment - LOOKBACK,
        )
        .order_by(InsightMatch.created_at.desc())
        .limit(MAX_PER_PASS)
    ).all()

    watchlist = Watchlist.load(session, business.id)
    budget = {rule.id: rule.max_per_day - _fired_today(session, rule, now=moment) for rule in rules}

    for _match, insight in rows:
        stats.considered += 1
        if _already_alerted(session, business.id, insight.id):
            continue

        labels = [hit.label for hit in watchlist.scan(insight.title, insight.summary)]
        for rule in rules:
            verdict = evaluate_rule(rule, insight, watch_labels=labels)
            if not verdict.fired:
                continue
            if budget.get(rule.id, 0) <= 0:
                stats.capped += 1
                # Only the first rule that would have fired is counted, for
                # the same reason only the first that does fires: one
                # insight produces at most one alert.
                break

            alert = Alert(
                business_id=business.id,
                insight_id=insight.id,
                channel=rule.channel,
                status=AlertStatus.SENT if rule.channel in DELIVERABLE else AlertStatus.PENDING,
                title=insight.title[:300],
                body=_body(insight, verdict.reasons),
                delivered_at=moment if rule.channel in DELIVERABLE else None,
                failure_reason=(
                    None
                    if rule.channel in DELIVERABLE
                    else f"no provider configured for {rule.channel.value}; shown in-app only"
                ),
            )
            session.add(alert)
            session.flush()
            session.add(
                AlertDelivery(
                    alert_id=alert.id,
                    rule_id=rule.id,
                    rule_name=rule.name,
                    reasons=verdict.reasons,
                )
            )

            rule.last_fired_at = moment
            rule.fired_count += 1
            budget[rule.id] -= 1
            stats.raised += 1
            # One insight, one alert. Two rules matching the same story is
            # a statement about the rules, not a reason to interrupt twice.
            break

    session.flush()
    return stats


def run_all(session: Session, *, now: datetime | None = None) -> AlertStats:
    """Every onboarded business, one pass each."""
    totals = AlertStats()
    businesses = session.scalars(
        select(Business).where(Business.onboarding_completed.is_(True))
    ).all()
    for business in businesses:
        stats = run_for_business(session, business, now=now)
        totals.rules += stats.rules
        totals.considered += stats.considered
        totals.raised += stats.raised
        totals.capped += stats.capped
    logger.info("alerting: %s", totals.summary())
    return totals
