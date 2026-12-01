"""Enumerations stored as VARCHAR + CHECK (native_enum=False).

Category and region keys are deliberately *not* enums: they are config-driven
and adding one must not require a migration.
"""

from __future__ import annotations

from enum import StrEnum


class BusinessSize(StrEnum):
    MICRO = "micro"
    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"


class SourceKind(StrEnum):
    RSS = "rss"
    LISTING = "listing"


class CompetitorSource(StrEnum):
    OSM = "osm"
    MANUAL = "manual"


class UploadStatus(StrEnum):
    UPLOADED = "uploaded"
    MAPPED = "mapped"
    PARSED = "parsed"
    FAILED = "failed"


class EventDirection(StrEnum):
    """Filled by the LLM step later; null until then."""

    POSITIVE = "positive"
    NEGATIVE = "negative"
    NEUTRAL = "neutral"


class AuditAction(StrEnum):
    LOGIN_SUCCESS = "login_success"
    LOGIN_FAILURE = "login_failure"
    LOGOUT = "logout"
    TOKEN_REFRESH = "token_refresh"  # noqa: S105 - audit action name
    TOKEN_REUSE_DETECTED = "token_reuse_detected"  # noqa: S105 - audit action name
    SIGNUP = "signup"
    BUSINESS_CREATED = "business_created"
    BUSINESS_UPDATED = "business_updated"
    FILE_UPLOADED = "file_uploaded"
    FILE_DOWNLOADED = "file_downloaded"
    FINANCIALS_PARSED = "financials_parsed"
    DATA_ACCESS = "data_access"
    INSIGHT_VIEWED = "insight_viewed"
    ANALYST_QUERY = "analyst_query"
    SUBSCRIPTION_CHANGED = "subscription_changed"


class InsightCategory(StrEnum):
    """How the pipeline classifies a piece of intelligence."""

    OPPORTUNITY = "opportunity"
    RISK = "risk"
    MARKET_TREND = "market_trend"
    REGULATORY_UPDATE = "regulatory_update"
    COMPETITOR_UPDATE = "competitor_update"
    COST_CHANGE = "cost_change"
    INDUSTRY_INTEL = "industry_intel"


class ImpactLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class DataOrigin(StrEnum):
    """Where a row came from.

    `SAMPLE` rows exist so the product is explorable before ingestion is
    wired up. Every API response carries this field and the UI labels it:
    sample data is never presented as real intelligence.
    """

    LIVE = "live"
    SAMPLE = "sample"


class IndicatorKind(StrEnum):
    FX = "fx"
    FUEL = "fuel"
    INFLATION = "inflation"
    POLICY_RATE = "policy_rate"
    COMMODITY = "commodity"


class AlertChannel(StrEnum):
    IN_APP = "in_app"
    EMAIL = "email"
    # Architecture only until a provider is configured; see IMPLEMENTATION.md.
    WHATSAPP = "whatsapp"


class AlertStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    READ = "read"
    DISMISSED = "dismissed"


class PlanTier(StrEnum):
    FREE = "free"
    GROWTH = "growth"
    BUSINESS = "business"


class SubscriptionStatus(StrEnum):
    TRIALING = "trialing"
    ACTIVE = "active"
    PAST_DUE = "past_due"
    CANCELLED = "cancelled"


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class PriceType(StrEnum):
    """What kind of number this is. Never collapsed into one bucket.

    A manufacturer's own list rate, an aggregator's observed range and a
    government schedule rate are three different claims about the market,
    and a reader comparing them has to know which is which.
    """

    MANUFACTURER_LIST = "manufacturer_list"
    MARKET_RATE = "market_rate"
    AGGREGATED_RANGE = "aggregated_range"
    GOVERNMENT_SCHEDULE = "government_schedule"
    SUPPLIER_QUOTE = "supplier_quote"
    RENTAL_RATE = "rental_rate"


class PriceMovement(StrEnum):
    """How this observation compares with the last one for the same product."""

    INCREASED = "increased"
    DECREASED = "decreased"
    UNCHANGED = "unchanged"
    NEW_RECORD = "new_record"


class PriceVerification(StrEnum):
    """How far this number is from the party that set it.

    `PRIMARY` is the manufacturer or authority publishing its own rate.
    `AGGREGATOR` is a site republishing someone else's figure, which is most
    of the Pakistani construction-rate web; the upstream name it credits is
    stored alongside so the chain stays visible.
    """

    PRIMARY = "primary"
    AGGREGATOR = "aggregator"
    UNVERIFIED = "unverified"


class ProjectStatus(StrEnum):
    """How far a publicly announced project has actually got.

    The distinction is the point: a proposal that has cleared no approval is
    not a pipeline a supplier can plan against, and collapsing it into
    "announced" would overstate the market.
    """

    ANNOUNCED = "announced"
    PROPOSED = "proposed"
    APPROVED = "approved"
    TENDERED = "tendered"
    UNDER_CONSTRUCTION = "under_construction"
    COMPLETED = "completed"
    UNKNOWN = "unknown"


class BusinessImpact(StrEnum):
    """Which way a development cuts for one particular business.

    `MIXED` exists because most real developments are both: a new housing
    scheme is demand for a cement supplier and competition for a builder.
    Forcing it to positive or negative would lose the part that matters.
    """

    POSITIVE = "positive"
    NEGATIVE = "negative"
    MIXED = "mixed"
    NEUTRAL = "neutral"


class OnboardingStatus(StrEnum):
    """How far a conversational onboarding thread has got."""

    ACTIVE = "active"
    COMPLETED = "completed"
    ABANDONED = "abandoned"


class IntelligenceRunStatus(StrEnum):
    """Outcome of one monitoring pass.

    `SKIPPED` is a first-class result and the common one: a pass that finds
    no new data since its watermark must not spend a model call to say so.
    """

    RUNNING = "running"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    FAILED = "failed"


class ImpactHorizon(StrEnum):
    """How long an event's effect is expected to last.

    Bands rather than a number of days: an estimate that says "roughly a
    quarter" is honest, and one that says "87 days" is false precision
    dressed up as rigour. The bands are also what the dashboard groups by.
    """

    IMMEDIATE = "immediate"  # days
    SHORT_TERM = "short_term"  # weeks, up to a month
    MEDIUM_TERM = "medium_term"  # one to six months
    LONG_TERM = "long_term"  # beyond six months


#: Representative day counts per horizon, used only to place an estimate on a
#: time axis. They are the midpoint of the band, not a prediction of a date.
HORIZON_DAYS: dict[str, int] = {
    ImpactHorizon.IMMEDIATE: 7,
    ImpactHorizon.SHORT_TERM: 30,
    ImpactHorizon.MEDIUM_TERM: 90,
    ImpactHorizon.LONG_TERM: 270,
}


class EstimateBasis(StrEnum):
    """What a money figure was actually computed from.

    This is the field that keeps the product honest. A PKR number is only
    ever shown when it was derived from a turnover figure the owner supplied;
    with no such figure the backend stores `NO_REVENUE_BASELINE` and the UI
    says "Insufficient data" instead of inventing one. `MODEL_ONLY` is for a
    percentage that stands on its own with no monetary conversion.
    """

    OWNER_REVENUE = "owner_revenue"
    NO_REVENUE_BASELINE = "no_revenue_baseline"
    MODEL_ONLY = "model_only"


class SupplyChainStatus(StrEnum):
    """The supply-chain health indicator's four states."""

    HEALTHY = "healthy"
    WATCH = "watch"
    STRAINED = "strained"
    DISRUPTED = "disrupted"
    UNKNOWN = "unknown"


class ForecastCheckStatus(StrEnum):
    """Where one prediction stands in the business of being proved wrong.

    A forecast nobody ever scores is an opinion. These are the three honest
    outcomes of trying to score one:

    * `PENDING` -- the horizon has not elapsed, or no observation has landed
      since. Nothing is known yet, and the dashboard counts it separately
      rather than letting it dilute a hit rate.
    * `RESOLVED` -- an observation arrived after the due date and the error
      has been computed against it.
    * `UNVERIFIABLE` -- the horizon elapsed and the grace period with it, and
      no observation of the thing predicted was ever collected. Recorded
      rather than deleted, because "we could not check this" is a fact about
      the forecast's quality and hiding it would flatter the hit rate.
    """

    PENDING = "pending"
    RESOLVED = "resolved"
    UNVERIFIABLE = "unverifiable"


class FindingStance(StrEnum):
    """Which way a finding cuts for the business it was written for.

    `MIXED` is kept for the same reason as `BusinessImpact.MIXED`: a fuel
    price cut is relief on haulage and pressure on a fuel retailer's margin,
    and collapsing that into one direction loses the part worth reading.
    """

    OPPORTUNITY = "opportunity"
    THREAT = "threat"
    MIXED = "mixed"
    NEUTRAL = "neutral"


class SocialWatchKind(StrEnum):
    """What a social watch points at.

    `QUERY` is a search phrase and only runs when a search provider is
    configured; `LINK` is a manually pasted URL and is never fetched on a
    timer. The distinction is what keeps a manual fallback manual.
    """

    CHANNEL = "channel"
    HASHTAG = "hashtag"
    FEED = "feed"
    QUERY = "query"
    LINK = "link"


class SocialWatchOrigin(StrEnum):
    """Who decided to watch this.

    `CONFIG` came from the business's intelligence configuration, so it moves
    when the profile does. `MANUAL` was added by the owner and survives a
    regeneration -- deleting someone's own entry because a model rebuilt the
    config would be the wrong trade.
    """

    CONFIG = "config"
    MANUAL = "manual"


class SocialSentiment(StrEnum):
    """How the collected text reads, as judged by the model.

    `UNCLEAR` is a first-class answer: a factual product announcement carries
    no sentiment, and forcing it to "neutral" would make a sentiment trend
    out of rows that never expressed one.
    """

    POSITIVE = "positive"
    NEGATIVE = "negative"
    MIXED = "mixed"
    NEUTRAL = "neutral"
    UNCLEAR = "unclear"


class WatchKind(StrEnum):
    """What a watch topic points at.

    The split is not cosmetic: it decides how far a match is allowed to
    reach. The four *named-party* kinds -- an organisation this business
    deals with or competes against -- can carry a story past the industry
    gate when the name appears in a headline, because naming a specific
    company is an instruction and not a guess. `KEYWORD` and `TOPIC` are
    subject matter and only add weight inside the industry, where the gate
    still applies. See `matching/relevance` for the rule and its reasoning.
    """

    COMPETITOR = "competitor"
    SUPPLIER = "supplier"
    CUSTOMER = "customer"
    ENTITY = "entity"
    KEYWORD = "keyword"
    TOPIC = "topic"


#: The kinds that name a specific organisation, and so may reach past the
#: industry gate. Derived from `WatchKind` rather than re-listed at each
#: call site, so adding a kind forces a decision here rather than silently
#: defaulting to the narrow behaviour.
NAMED_PARTY_WATCH_KINDS: frozenset[WatchKind] = frozenset(
    {WatchKind.COMPETITOR, WatchKind.SUPPLIER, WatchKind.CUSTOMER, WatchKind.ENTITY}
)


class WatchOrigin(StrEnum):
    """Who decided to watch this.

    Same contract as `SocialWatchOrigin`, with the names the rest of this
    module uses: `GENERATED` came from the intelligence configuration and is
    replaced when that is rebuilt, `OWNER` was typed by a person and is not.
    """

    OWNER = "owner"
    GENERATED = "generated"
