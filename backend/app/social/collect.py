"""Running the connectors, and writing down what happened either way.

The permission check happens here, before a connector is constructed, so a
connector is never in a position to decide whether it may run. Every pass
leaves a `social_collection_runs` row -- including the passes that collected
nothing and the passes a platform refused -- because a source that quietly
stops producing is indistinguishable from a quiet market, and the difference
is exactly what a user needs to know.

A refusal disables the watch. Not "logs a warning and tries again in six
hours": if a platform has told us not to, continuing to ask is the behaviour
the compliance rules exist to prevent. The watch keeps the reason and the UI
shows it, so the owner can see what happened and add a manual link instead.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.catalog.social import (
    PlatformNotCollectableError,
    assert_collectable,
    available_credentials,
    load_platforms,
)
from app.core.config import get_settings
from app.db.models.business import Business
from app.db.models.enums import SocialWatchKind
from app.db.models.social import SocialCollectionRun, SocialPost, SocialWatch
from app.ingest.http import PoliteClient
from app.social.base import CollectedItem, CollectionOutcome, Refused
from app.social.connectors import CONNECTORS
from app.social.watches import active_watches
from app.text.normalize import canonical_url, url_hash

logger = logging.getLogger(__name__)

# A watch that has failed this many times in a row is parked. Not disabled --
# a failure is not a refusal -- but it stops being polled every cycle while
# someone looks at it.
MAX_CONSECUTIVE_FAILURES = 10


@dataclass(slots=True)
class CollectStats:
    watches: int = 0
    collected: int = 0
    new_posts: int = 0
    duplicates: int = 0
    refused: int = 0
    failed: int = 0
    skipped: int = 0

    def summary(self) -> str:
        return (
            f"{self.watches} watches, {self.collected} items, {self.new_posts} new, "
            f"{self.duplicates} duplicates, {self.refused} refused, {self.failed} failed, "
            f"{self.skipped} skipped"
        )


def _store(
    session: Session, watch: SocialWatch, platform_method: str, item: CollectedItem
) -> tuple[SocialPost | None, bool]:
    """Insert one item, or return the row that already held that URL.

    Posts are shared between tenants and deduplicated on the canonical URL:
    two businesses watching the same competitor channel produce one post row
    and two findings.
    """
    canonical = canonical_url(item.url)
    digest = url_hash(canonical)

    existing = session.scalar(select(SocialPost).where(SocialPost.url_hash == digest))
    if existing is not None:
        return existing, False

    post = SocialPost(
        platform=watch.platform,
        method=platform_method,
        url=canonical,
        url_hash=digest,
        external_id=item.external_id,
        title=item.title,
        excerpt=item.excerpt,
        language=item.language,
        author_name=item.author_name,
        author_handle=item.author_handle,
        source_name=item.source_name,
        posted_at=item.posted_at,
        discovered_by_watch_id=watch.id,
    )
    session.add(post)
    try:
        # A savepoint per row: losing the race on the unique url_hash must
        # discard this row only, not the whole pass.
        with session.begin_nested():
            session.flush()
    except IntegrityError:
        return session.scalar(select(SocialPost).where(SocialPost.url_hash == digest)), False
    return post, True


def _record(
    session: Session,
    watch: SocialWatch,
    outcome: CollectionOutcome,
    *,
    new: int = 0,
    duplicates: int = 0,
) -> None:
    session.add(
        SocialCollectionRun(
            business_id=watch.business_id,
            watch_id=watch.id,
            platform=watch.platform,
            finished_at=datetime.now(UTC),
            status=outcome.status,
            items_seen=len(outcome.items),
            items_new=new,
            items_duplicate=duplicates,
            http_status=outcome.http_status,
            note=outcome.note[:400] if outcome.note else None,
        )
    )
    session.flush()


def collect_watch(session: Session, client: PoliteClient, watch: SocialWatch) -> CollectStats:
    """One watch, one pass. Never raises for an ordinary failure."""
    stats = CollectStats(watches=1)

    # A manual link is not collected. It was added by a person and stands as
    # it is; polling it would make the manual fallback automated, which is
    # the whole thing it exists to avoid.
    if watch.kind is SocialWatchKind.LINK:
        stats.skipped = 1
        return stats

    try:
        platform = assert_collectable(watch.platform, credentials=available_credentials())
    except PlatformNotCollectableError as exc:
        watch.enabled = False
        watch.disabled_reason = exc.reason[:400]
        _record(session, watch, CollectionOutcome(status="refused", note=exc.reason))
        stats.refused = 1
        logger.info(
            "social: %s disabled for business %s: %s",
            watch.platform,
            watch.business_id,
            exc.reason,
        )
        return stats

    connector_class = CONNECTORS.get(watch.platform)
    if connector_class is None:
        # Registered as collectable but nothing implements it. A
        # configuration error, not a compliance one.
        watch.enabled = False
        watch.disabled_reason = f"no connector is implemented for {watch.platform!r}"
        _record(session, watch, CollectionOutcome(status="refused", note=watch.disabled_reason))
        stats.refused = 1
        return stats

    connector = connector_class(client, platform)
    if not connector.supports(watch):
        watch.enabled = False
        watch.disabled_reason = (
            f"the {platform.label} connector cannot act on a {watch.kind.value} watch"
        )
        _record(session, watch, CollectionOutcome(status="refused", note=watch.disabled_reason))
        stats.refused = 1
        return stats

    try:
        outcome = connector.collect(watch)
    except Refused as exc:
        watch.enabled = False
        watch.disabled_reason = str(exc)[:400]
        _record(session, watch, CollectionOutcome(status="refused", note=str(exc)))
        stats.refused = 1
        logger.info("social: watch %s refused: %s", watch.id, exc)
        return stats
    except Exception as exc:
        logger.exception("social: watch %s failed", watch.id)
        watch.consecutive_failures += 1
        _record(session, watch, CollectionOutcome(status="failed", note=f"{type(exc).__name__}"))
        stats.failed = 1
        return stats

    if outcome.status == "failed":
        watch.consecutive_failures += 1
        if watch.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
            watch.enabled = False
            watch.disabled_reason = (
                f"parked after {watch.consecutive_failures} consecutive failures: {outcome.note}"
            )
        _record(session, watch, outcome)
        stats.failed = 1
        return stats

    new = duplicates = 0
    for item in outcome.items:
        _post, created = _store(session, watch, platform.method, item)
        if created:
            new += 1
        else:
            duplicates += 1

    watch.consecutive_failures = 0
    watch.last_collected_at = datetime.now(UTC)
    _record(session, watch, outcome, new=new, duplicates=duplicates)

    stats.collected = len(outcome.items)
    stats.new_posts = new
    stats.duplicates = duplicates
    session.flush()
    return stats


def collect_for_business(session: Session, business: Business) -> CollectStats:
    """Every enabled watch for one business, in one polite-client session."""
    watches = active_watches(session, business.id)
    total = CollectStats()
    if not watches:
        return total

    # Slower than the news crawler by design: these are not our feeds, the
    # volume needed is low, and a conservative rate is part of what makes
    # reading them acceptable. The floor comes from the registry defaults.
    delay = max(
        get_settings().scraper_per_domain_delay_seconds,
        min(platform.per_host_delay_seconds for platform in load_platforms()),
    )
    with PoliteClient(per_host_delay=delay) as client:
        for watch in watches:
            stats = collect_watch(session, client, watch)
            total.watches += stats.watches
            total.collected += stats.collected
            total.new_posts += stats.new_posts
            total.duplicates += stats.duplicates
            total.refused += stats.refused
            total.failed += stats.failed
            total.skipped += stats.skipped

    logger.info("social collection for business %s: %s", business.id, total.summary())
    return total


def unanalysed_posts(session: Session, business_id: object, *, limit: int = 20) -> list[SocialPost]:
    """Posts this business has not had a finding written for yet.

    Scoped to posts its own watches surfaced: a post another tenant's watch
    found is not automatically this tenant's business.
    """
    from app.db.models.social import SocialFinding

    analysed = select(SocialFinding.post_id).where(SocialFinding.business_id == business_id)
    watch_ids = select(SocialWatch.id).where(SocialWatch.business_id == business_id)
    return list(
        session.scalars(
            select(SocialPost)
            .where(
                SocialPost.discovered_by_watch_id.in_(watch_ids),
                SocialPost.id.not_in(analysed),
            )
            .order_by(SocialPost.collected_at.desc())
            .limit(limit)
        )
    )


__all__ = ["CollectStats", "collect_for_business", "collect_watch", "unanalysed_posts"]
