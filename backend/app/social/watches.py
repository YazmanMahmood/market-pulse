"""Turning a business's intelligence configuration into things to watch.

Nothing here names an industry. The watches come from the configuration Groq
already generated from the owner's own profile -- its commodities, its
competitors, its departments, its regions, its search terms -- so a haulier
gets diesel, tolls and its named rivals while a food manufacturer gets wheat,
packaging and its own, from the same twenty lines of code.

Two rules shape what gets created.

**A watch must be answerable.** A hashtag is created only where a platform
can actually serve it, and a search query only when a search provider is
configured. Creating a watch nothing can collect produces a row that reports
"no results" forever, which reads as an absent market rather than an absent
connector.

**A hand-made watch outranks a generated one.** Regenerating the
configuration replaces the `config`-origin watches and leaves `manual` ones
alone. Deleting something an owner typed because a model rebuilt the config
would be the wrong trade every time.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.catalog.social import supported_platforms
from app.core.config import get_settings
from app.db.models.ai import IntelligenceConfig
from app.db.models.business import Business
from app.db.models.enums import SocialWatchKind, SocialWatchOrigin
from app.db.models.social import SocialWatch
from app.social.competitors import by_name, discover_from_config, match_subject

logger = logging.getLogger(__name__)

# How many of each kind to generate. Small on purpose: every watch is a
# scheduled outbound request, and a configuration listing fifteen
# commodities should not turn into fifteen polls an hour.
MAX_HASHTAGS = 8
MAX_QUERIES = 8

_NON_WORD = re.compile(r"[^0-9A-Za-z؀-ۿ]+")


# A real hashtag is a word or two. Configuration sections like
# `regulatory_changes` hold phrases -- "GST/sales-tax rate adjustments on
# construction inputs" -- and joining one produces
# #gstsalestaxrateadjustmentsonconstructioninputs, which nobody has ever
# typed. That watch returns nothing forever and reads as an absent market
# rather than an unusable query, so it is not created at all.
MAX_HASHTAG_WORDS = 3
MAX_HASHTAG_CHARS = 30


def to_hashtag(phrase: str) -> str | None:
    """ "high speed diesel" -> "highspeeddiesel". None when unusable.

    Hashtags are how the Fediverse is searched, and a multi-word phrase has
    to become one token. Rejected: anything longer than a few words, which
    is a sentence rather than a tag, and anything under four characters,
    where "#pk" matches everything and nothing.
    """
    words = [word for word in _NON_WORD.split(phrase or "") if word]
    if not words or len(words) > MAX_HASHTAG_WORDS:
        return None
    joined = "".join(words)
    if len(joined) < 4 or len(joined) > MAX_HASHTAG_CHARS:
        return None
    return joined.lower()


@dataclass(frozen=True, slots=True)
class WatchSpec:
    platform: str
    kind: SocialWatchKind
    value: str
    label: str
    reason: str
    subject: str | None = None


def _config_names(config: IntelligenceConfig, section: str, limit: int) -> list[tuple[str, str]]:
    """(name, reason) pairs from one section of the configuration payload."""
    out: list[tuple[str, str]] = []
    for item in (config.payload or {}).get(section) or []:
        if not isinstance(item, dict):
            continue
        name = " ".join(str(item.get("name") or "").split())
        if not name:
            continue
        out.append((name, " ".join(str(item.get("reason") or "").split())))
        if len(out) >= limit:
            break
    return out


def derive(business: Business, config: IntelligenceConfig) -> list[WatchSpec]:
    """What this business should watch, given what it asked to monitor.

    The configuration is the single source. A business with no competitors
    listed gets no competitor watches rather than a guessed list.
    """
    settings = get_settings()
    available = {platform.key for platform in supported_platforms()}
    has_search = bool(settings.social_search_api_key)

    specs: list[WatchSpec] = []
    payload = config.payload or {}
    regions = [key for key in (config.region_keys or []) if key] or [business.city_key]
    region_word = regions[0] if regions else ""

    # --- Hashtags: commodities and topics, where a platform serves them ---
    if "mastodon" in available:
        seen: set[str] = set()
        sources: list[tuple[str, str]] = [
            *_config_names(config, "commodities", 5),
            *_config_names(config, "regulatory_changes", 2),
            *_config_names(config, "project_categories", 2),
        ]
        # The business's own industry, so a thin configuration still watches
        # something related to it.
        if business.category_key and business.category_key != "unmapped":
            sources.append((business.category_key.replace("_", " "), "your industry"))

        for name, reason in sources:
            tag = to_hashtag(name)
            if not tag or tag in seen:
                continue
            seen.add(tag)
            specs.append(
                WatchSpec(
                    platform="mastodon",
                    kind=SocialWatchKind.HASHTAG,
                    value=tag,
                    label=f"#{tag}",
                    reason=reason or f"from your monitoring configuration: {name}",
                    subject=name,
                )
            )
            if len(seen) >= MAX_HASHTAGS:
                break

    # --- Search queries: competitors and topics, location-qualified -------
    # Only when a provider is configured. Without one these would be rows
    # that never return anything, which is worse than not offering them.
    # `search` is key_required, so it never appears in `supported_platforms()`;
    # the configured key is what makes it collectable.
    if has_search:
        queries: list[tuple[str, str, str]] = []
        for name, reason in _config_names(config, "competitors", 4):
            queries.append((f"{name} {region_word}".strip(), reason, name))
        for name, reason in _config_names(config, "commodities", 2):
            queries.append((f"{name} price {region_word}".strip(), reason, name))
        for term in (payload.get("search_terms") or [])[:3]:
            text = " ".join(str(term).split())
            if text:
                queries.append((text, "a search term from your configuration", text))

        seen_q: set[str] = set()
        for query, reason, subject in queries:
            key = query.lower()
            if not query or key in seen_q:
                continue
            seen_q.add(key)
            specs.append(
                WatchSpec(
                    platform="search",
                    kind=SocialWatchKind.QUERY,
                    value=query,
                    label=query,
                    reason=reason or "from your monitoring configuration",
                    subject=subject,
                )
            )
            if len(seen_q) >= MAX_QUERIES:
                break

    return specs


@dataclass(slots=True)
class SyncStats:
    created: int = 0
    removed: int = 0
    kept_manual: int = 0

    def summary(self) -> str:
        return (
            f"{self.created} watches created, {self.removed} replaced, "
            f"{self.kept_manual} manual kept"
        )


def sync_for_business(
    session: Session, business: Business, config: IntelligenceConfig
) -> SyncStats:
    """Replace this business's generated watches. Manual ones are untouched."""
    # Competitors named in the configuration become rows the owner can see
    # and manage, before any watch points at one.
    discover_from_config(session, business, config)
    tracked = by_name(session, business.id)

    existing = list(
        session.scalars(select(SocialWatch).where(SocialWatch.business_id == business.id))
    )
    manual = [watch for watch in existing if watch.origin is SocialWatchOrigin.MANUAL]
    generated = {
        (watch.platform, watch.value): watch
        for watch in existing
        if watch.origin is SocialWatchOrigin.CONFIG
    }

    stats = SyncStats(kept_manual=len(manual))
    wanted = derive(business, config)
    # A manual watch for the same target wins; a generated duplicate would
    # collect the same thing twice and show it twice.
    manual_targets = {(watch.platform, watch.value) for watch in manual}

    for spec in wanted:
        target = (spec.platform, spec.value)
        if target in manual_targets:
            continue
        if target in generated:
            # Already watched. Refresh the prose, keep the collection state:
            # resetting `last_collected_at` would re-analyse everything.
            watch = generated.pop(target)
            watch.label = spec.label
            watch.reason = spec.reason
            watch.subject = spec.subject
            if watch.competitor_id is None:
                rival = match_subject(tracked, spec.subject)
                watch.competitor_id = rival.id if rival is not None else None
            continue

        rival = match_subject(tracked, spec.subject)
        watch = SocialWatch(
            business_id=business.id,
            platform=spec.platform,
            kind=spec.kind,
            value=spec.value,
            label=spec.label,
            reason=spec.reason,
            subject=spec.subject,
            competitor_id=rival.id if rival is not None else None,
            origin=SocialWatchOrigin.CONFIG,
        )
        session.add(watch)
        try:
            with session.begin_nested():
                session.flush()
        except IntegrityError:
            # Raced with another sync for the same business.
            continue
        stats.created += 1

    # Anything generated that the new configuration no longer wants.
    for watch in generated.values():
        session.delete(watch)
        stats.removed += 1

    session.flush()
    logger.info("social watches for business %s: %s", business.id, stats.summary())
    return stats


def active_watches(session: Session, business_id: object) -> list[SocialWatch]:
    return list(
        session.scalars(
            select(SocialWatch)
            .where(SocialWatch.business_id == business_id, SocialWatch.enabled.is_(True))
            .order_by(SocialWatch.platform, SocialWatch.label)
        )
    )


__all__ = ["SyncStats", "WatchSpec", "active_watches", "derive", "sync_for_business", "to_hashtag"]
