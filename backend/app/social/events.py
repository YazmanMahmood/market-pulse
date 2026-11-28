"""Grouping findings into reports, and alerting once per report.

The brief's rule, and the right one: *avoid sending alerts for every post;
deduplicate similar posts and group related events into a single intelligence
report*. A reader who gets five alerts about one competitor opening one plant
learns to ignore alerts, and then misses the sixth that mattered.

So findings are grouped by what they are *about* -- a competitor or a subject
-- and what *kind* of thing happened, inside a window. The group is the unit
that gets a title, a stance, an importance and an alert. A finding joining an
existing group updates it and does not re-alert.

`first_seen` and `last_seen` are what make a group a story rather than a
snapshot. Five posts in an hour and five posts over a fortnight are different
developments, and the dashboard can tell them apart because the dates are
kept rather than collapsed into a count.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models.business import Business
from app.db.models.enums import AlertChannel, AlertStatus, FindingStance, ImpactLevel
from app.db.models.intelligence import Alert, AlertPreference
from app.db.models.social import SocialEvent, SocialFinding

logger = logging.getLogger(__name__)

# How far back a finding can reach to join an existing group. Past this, the
# same competitor doing the same kind of thing is a new development rather
# than a continuation of the old one.
GROUPING_WINDOW = timedelta(days=14)

# A floor against trivia, not a second threshold.
#
# The business's own `min_impact` preference is what decides whether an alert
# fires -- that is the setting they chose and the contract the product owes
# them. An earlier version also required importance >= 0.6 on top of it,
# which meant an owner could set "alert me on high impact" and still get
# nothing, with no way to tell why. This floor now only screens out findings
# the model itself called marginal.
ALERT_IMPORTANCE = 0.4

_IMPACT_ORDER = [ImpactLevel.LOW, ImpactLevel.MEDIUM, ImpactLevel.HIGH, ImpactLevel.CRITICAL]
_NON_WORD = re.compile(r"[^0-9a-z؀-ۿ]+")


def group_key(subject: str | None, category: str) -> str:
    """The grouping identity: what it is about, and what kind of thing it is.

    Normalised so "Lucky Cement", "lucky cement" and "Lucky  Cement" are one
    subject. A finding with no subject groups by category alone, which keeps
    general industry chatter together instead of making a group per post.
    """
    normalised = _NON_WORD.sub(" ", (subject or "").lower()).strip() or "general"
    return f"{normalised}|{category}"


@dataclass(slots=True)
class GroupStats:
    events_created: int = 0
    events_updated: int = 0
    findings_grouped: int = 0
    alerts_raised: int = 0

    def summary(self) -> str:
        return (
            f"{self.findings_grouped} findings -> {self.events_created} new reports, "
            f"{self.events_updated} updated, {self.alerts_raised} alerts"
        )


def _stronger(left: ImpactLevel, right: ImpactLevel) -> ImpactLevel:
    return left if _IMPACT_ORDER.index(left) >= _IMPACT_ORDER.index(right) else right


def _merge_stance(existing: FindingStance, incoming: FindingStance) -> FindingStance:
    """Two readings of one development that disagree are `mixed`.

    Not "most recent wins": a competitor announcement that is an opportunity
    for one reason and a threat for another is genuinely both, and flattening
    it loses the half the reader needed.
    """
    if existing is incoming:
        return existing
    if FindingStance.NEUTRAL in (existing, incoming):
        return existing if incoming is FindingStance.NEUTRAL else incoming
    return FindingStance.MIXED


def group_findings(session: Session, business: Business) -> GroupStats:
    """Fold this business's ungrouped findings into reports."""
    stats = GroupStats()
    pending = list(
        session.scalars(
            select(SocialFinding)
            .where(
                SocialFinding.business_id == business.id,
                SocialFinding.event_id.is_(None),
                SocialFinding.dismissed_at.is_(None),
            )
            .order_by(SocialFinding.created_at)
        )
    )
    if not pending:
        return stats

    now = datetime.now(UTC)
    cutoff = now - GROUPING_WINDOW

    for finding in pending:
        key = group_key(finding.subject, finding.category)
        event = session.scalar(
            select(SocialEvent).where(
                SocialEvent.business_id == business.id, SocialEvent.group_key == key
            )
        )

        last_seen = event.last_seen if event is not None else None
        if last_seen is not None and last_seen.tzinfo is None:
            last_seen = last_seen.replace(tzinfo=UTC)

        if event is not None and last_seen is not None and last_seen < cutoff:
            # The group has gone cold. The same rival doing the same kind of
            # thing a month later is a new development, so the old report is
            # closed by moving its key aside rather than reopened.
            event.group_key = f"{key}|{int(last_seen.timestamp())}"
            session.flush()
            event = None

        observed = finding.posted_at or finding.created_at
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=UTC)

        if event is None:
            event = SocialEvent(
                business_id=business.id,
                competitor_id=finding.competitor_id,
                group_key=key,
                subject=finding.subject,
                category=finding.category,
                title=_title_for(finding),
                summary=finding.summary,
                stance=finding.stance,
                impact_level=finding.impact_level,
                importance=finding.importance,
                finding_count=0,
                first_seen=observed,
                last_seen=observed,
            )
            session.add(event)
            try:
                with session.begin_nested():
                    session.flush()
            except IntegrityError:
                # Raced with another pass for the same business and key.
                session.expunge(event)
                event = session.scalar(
                    select(SocialEvent).where(
                        SocialEvent.business_id == business.id, SocialEvent.group_key == key
                    )
                )
                if event is None:
                    continue
            else:
                stats.events_created += 1
        else:
            event.stance = _merge_stance(event.stance, finding.stance)
            event.impact_level = _stronger(event.impact_level, finding.impact_level)
            if finding.importance > event.importance:
                # The strongest finding sets the headline: a group is as
                # important as the most important thing in it.
                event.importance = finding.importance
                event.title = _title_for(finding)
                event.summary = finding.summary
            event.first_seen = min(_aware(event.first_seen), observed)
            event.last_seen = max(_aware(event.last_seen), observed)
            if event.competitor_id is None:
                event.competitor_id = finding.competitor_id
            stats.events_updated += 1

        finding.event_id = event.id
        event.finding_count += 1
        stats.findings_grouped += 1
        session.flush()

    stats.alerts_raised = raise_event_alerts(session, business)
    logger.info("social events for business %s: %s", business.id, stats.summary())
    return stats


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _title_for(finding: SocialFinding) -> str:
    """A headline for the group, from its strongest finding.

    The finding's own title is the post's text, which for a Mastodon status
    is the first line of somebody's prose. Prefixing the subject makes a list
    of reports scannable: "Lucky Cement - competitor announcement" reads as a
    development, where the raw post text reads as a quote.
    """
    label = (finding.subject or "").strip()
    kind = finding.category.replace("_", " ")
    if label:
        return f"{label} - {kind}"[:300]
    return f"{kind}: {finding.title}"[:300]


def raise_event_alerts(session: Session, business: Business) -> int:
    """One alert per report, once, for reports that clear the threshold.

    Three gates, all of which matter: the business's own preference, an
    importance floor, and `alerted_at`. The last is what stops a growing
    report from alerting again every time another post joins it.
    """
    preference = session.scalar(
        select(AlertPreference).where(
            AlertPreference.business_id == business.id,
            AlertPreference.channel == AlertChannel.IN_APP,
        )
    )
    if preference is not None and not preference.enabled:
        return 0
    threshold = preference.min_impact if preference is not None else ImpactLevel.HIGH
    floor = _IMPACT_ORDER.index(threshold)

    events = session.scalars(
        select(SocialEvent).where(
            SocialEvent.business_id == business.id,
            SocialEvent.alerted_at.is_(None),
            SocialEvent.dismissed_at.is_(None),
        )
    ).all()

    raised = 0
    for event in events:
        if _IMPACT_ORDER.index(event.impact_level) < floor:
            continue
        if event.importance < ALERT_IMPORTANCE:
            continue
        session.add(
            Alert(
                business_id=business.id,
                channel=AlertChannel.IN_APP,
                status=AlertStatus.PENDING,
                title=event.title[:300],
                # The body says how many posts are behind it, so the reader
                # knows whether this is one voice or a pattern.
                body=(
                    f"{event.summary}\n\n"
                    f"Based on {event.finding_count} public post(s) between "
                    f"{_aware(event.first_seen).date()} and {_aware(event.last_seen).date()}."
                ),
            )
        )
        event.alerted_at = datetime.now(UTC)
        raised += 1

    if raised:
        session.flush()
    return raised


def recent_events(
    session: Session,
    business_id: object,
    *,
    limit: int = 20,
    include_dismissed: bool = False,
) -> list[SocialEvent]:
    query = select(SocialEvent).where(SocialEvent.business_id == business_id)
    if not include_dismissed:
        query = query.where(SocialEvent.dismissed_at.is_(None))
    return list(
        session.scalars(
            query.order_by(SocialEvent.importance.desc(), SocialEvent.last_seen.desc()).limit(limit)
        )
    )


__all__ = [
    "ALERT_IMPORTANCE",
    "GROUPING_WINDOW",
    "GroupStats",
    "group_findings",
    "group_key",
    "raise_event_alerts",
    "recent_events",
]
