"""Request and response shapes for watch topics, alert rules and alerts."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import Field, field_validator

from app.db.models.enums import AlertChannel, AlertStatus, ImpactLevel, WatchKind, WatchOrigin
from app.schemas.common import ApiModel
from app.schemas.intelligence import MatchReasonOut

MAX_RULE_LIST = 25


class WatchTopicIn(ApiModel):
    kind: WatchKind
    label: str = Field(min_length=1, max_length=160)
    notify: bool = False


class WatchTopicPatch(ApiModel):
    notify: bool | None = None
    active: bool | None = None


class WatchTopicOut(ApiModel):
    id: uuid.UUID
    kind: WatchKind
    label: str
    term: str
    notify: bool
    active: bool
    origin: WatchOrigin

    # How often this term has actually appeared in a story. The number
    # matters more than it looks: without it, a mistyped supplier name is
    # indistinguishable from a supplier who has not been in the news.
    match_count: int
    last_matched_at: datetime | None = None
    created_at: datetime


class WatchlistOut(ApiModel):
    topics: list[WatchTopicOut]
    #: The ceiling, returned so the UI can say how much room is left rather
    #: than discovering the limit by hitting it.
    max_topics: int
    active_count: int


class AlertRuleIn(ApiModel):
    """A rule as the owner writes it.

    Every list defaults to empty, and empty means *do not filter on this*.
    A rule created with nothing but a name is therefore "alert me on
    anything at or above `min_impact`", which is a real thing to want and
    is what `max_per_day` exists to make safe.
    """

    name: str = Field(min_length=1, max_length=120)
    enabled: bool = True
    channel: AlertChannel = AlertChannel.IN_APP
    min_impact: ImpactLevel = ImpactLevel.HIGH
    event_taxonomy_keys: list[str] = Field(default_factory=list, max_length=MAX_RULE_LIST)
    categories: list[str] = Field(default_factory=list, max_length=MAX_RULE_LIST)
    region_keys: list[str] = Field(default_factory=list, max_length=MAX_RULE_LIST)
    input_keys: list[str] = Field(default_factory=list, max_length=MAX_RULE_LIST)
    requires_watch_topic: bool = False
    max_per_day: int = Field(default=10, ge=1, le=50)

    @field_validator("event_taxonomy_keys", "categories", "region_keys", "input_keys")
    @classmethod
    def _tidy(cls, value: list[str]) -> list[str]:
        """Deduplicate and drop blanks, keeping the order given.

        A rule holding the same key twice behaves identically and reads as a
        bug to whoever opens it next.
        """
        seen: list[str] = []
        for item in value:
            text = " ".join(str(item).split())
            if text and text not in seen:
                seen.append(text)
        return seen


class AlertRuleOut(AlertRuleIn):
    id: uuid.UUID
    last_fired_at: datetime | None = None
    fired_count: int
    created_at: datetime

    #: False when the channel has no provider configured. The rule still
    #: works and still produces in-app alerts; this is what the UI uses to
    #: say so instead of implying an email was sent.
    channel_can_deliver: bool


class AlertOut(ApiModel):
    id: uuid.UUID
    insight_id: uuid.UUID | None = None
    channel: AlertChannel
    status: AlertStatus
    title: str
    body: str | None = None
    created_at: datetime
    delivered_at: datetime | None = None
    read_at: datetime | None = None
    failure_reason: str | None = None

    # Present only for alerts a rule produced. The monitoring agent and the
    # social reader write to the same table and have no rule behind them,
    # and this is how a reader tells the three apart.
    rule_name: str | None = None
    reasons: list[MatchReasonOut] = Field(default_factory=list)


class AlertPageOut(ApiModel):
    items: list[AlertOut]
    total: int
    unread: int
    limit: int
    offset: int
