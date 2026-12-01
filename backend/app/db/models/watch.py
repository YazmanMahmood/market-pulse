"""What a business asked to be watched, and when it wants to be told.

Two tables, and they answer different questions.

`watch_topics` is **what matters to this business in its own words**. Until
now the only things the platform knew to look for came from the catalog (an
industry's key inputs) or from the model (the generated intelligence
configuration). Neither can be edited by the owner, so a haulier who needs
one specific customer watched had nowhere to say so. A topic raises an
insight's relevance and, for a named organisation in a headline, can reach
past the industry gate -- see `matching/relevance` for why that exception is
narrow.

`alert_rules` is **when to interrupt**. The existing `alert_preferences` row
says how a channel delivers; a rule says what is worth delivering. They are
separate because "send email to ops@" and "tell me about any supply shortage
affecting diesel in Sindh" are different decisions with different owners,
and folding them together is what produces a settings page where turning off
email also silently stops the in-app list.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, JSONBType, TimestampMixin, UUIDPrimaryKeyMixin, UUIDType, str_enum
from app.db.models.enums import AlertChannel, ImpactLevel, WatchKind, WatchOrigin


class WatchTopic(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One thing this business wants watched, named by its owner."""

    __tablename__ = "watch_topics"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[WatchKind] = mapped_column(str_enum(WatchKind, 16), nullable=False)

    #: Exactly what the owner typed, shown back to them unchanged.
    label: Mapped[str] = mapped_column(String(160), nullable=False)
    #: The folded form the matcher scans for, and the uniqueness key. Kept
    #: beside the label rather than derived on read, so that changing the
    #: normalisation rules cannot silently merge two distinct watches.
    term: Mapped[str] = mapped_column(String(160), nullable=False)

    #: False means "raise this in my feed" and true means "and tell me".
    #: Separate from the alert rules because a topic is a long-lived
    #: statement of interest and an alert is an interruption; most owners
    #: want several of the first and very few of the second.
    notify: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    #: `owner` survives a regeneration; `generated` is replaced by it. The
    #: same rule `social/watches.py` already applies, for the same reason:
    #: a hand-added watch is a decision and must not be overwritten by the
    #: next model run.
    origin: Mapped[WatchOrigin] = mapped_column(
        str_enum(WatchOrigin, 16), nullable=False, default=WatchOrigin.OWNER
    )

    #: Set when the matcher last saw this term in a story, so a watch that
    #: never fires is visible as such instead of looking like a quiet market.
    last_matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    match_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint("business_id", "kind", "term", name="uq_watch_topics_term"),
        Index("ix_watch_topics_business", "business_id", "active"),
    )

    def __repr__(self) -> str:
        return f"WatchTopic(kind={self.kind}, term={self.term!r})"


class AlertRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A standing instruction: when a matched insight looks like this, say so.

    Every filter is a list, and **an empty list means "do not filter on
    this"** rather than "match nothing". That is the only reading under
    which a newly created rule with nothing filled in does something useful,
    and the UI creates rules that way.

    A rule with no filters at all is therefore "alert me on everything at or
    above `min_impact`", which is a legitimate and common thing to want.
    `max_per_day` is what stops it from being a mistake.
    """

    __tablename__ = "alert_rules"

    business_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    channel: Mapped[AlertChannel] = mapped_column(
        str_enum(AlertChannel, 16), nullable=False, default=AlertChannel.IN_APP
    )
    min_impact: Mapped[ImpactLevel] = mapped_column(
        str_enum(ImpactLevel, 16), nullable=False, default=ImpactLevel.HIGH
    )

    #: Cross-industry business events, from `config/event_taxonomy.yaml`.
    #: This is the filter the taxonomy was built to make possible: before
    #: it, "any supply disruption" could not be expressed at all.
    event_taxonomy_keys: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    categories: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    region_keys: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)
    input_keys: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    #: True narrows the rule to insights that named one of this business's
    #: own watch topics. The combination -- "a supply shortage, but only
    #: when it names someone I buy from" -- is the one that makes alerting
    #: bearable, and it cannot be expressed with the other filters.
    requires_watch_topic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    #: A ceiling, not a target. A rule that would fire thirty times in a
    #: morning has been written wrongly, and the right failure is a quiet
    #: cap with a visible counter rather than thirty interruptions.
    max_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=10)

    last_fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fired_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint("business_id", "name", name="uq_alert_rules_name"),
        Index("ix_alert_rules_business", "business_id", "enabled"),
    )

    def __repr__(self) -> str:
        return f"AlertRule(name={self.name!r}, enabled={self.enabled})"


class AlertDelivery(UUIDPrimaryKeyMixin, Base):
    """Why one alert exists: which rule fired, and what it matched on.

    A separate row rather than columns on `alerts`, because `alerts` is
    written by three independent producers -- the monitoring agent, the
    social reader and now the rule engine -- and only the third has a rule
    behind it. Nullable columns on the shared table would invite the other
    two to fill them with something plausible.
    """

    __tablename__ = "alert_deliveries"

    alert_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("alerts.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    rule_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("alert_rules.id", ondelete="SET NULL")
    )
    #: The rule's name as it was when it fired. Kept verbatim so an alert
    #: stays readable after the rule is renamed or deleted -- the same
    #: reason `forecast_checks` keeps its subject as text.
    rule_name: Mapped[str] = mapped_column(String(120), nullable=False)
    #: Which clauses matched, in the same shape as `insight_matches.reasons`,
    #: so the UI renders "why did this alert me?" with the component it
    #: already has.
    reasons: Mapped[list[Any]] = mapped_column(JSONBType, nullable=False, default=list)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (Index("ix_alert_deliveries_rule", "rule_id"),)
