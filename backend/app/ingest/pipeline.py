"""Feed polling: registry sync, fetch, dedupe, store.

One poll of one source is a transaction-bounded unit of work that always
leaves a `FetchLog` row behind, successful or not. A source that stops
producing is then a query, not a guess.

Nothing here invents content. An article row holds the publisher's own title,
their own RSS summary and a link back to them; the body is fetched only for
sources whose `publisher_policy` is `open` *and* which opt in explicitly, and
no source does today. See docs/SOURCES.md.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.catalog.sources import load_sources
from app.db.models.enums import SourceKind
from app.db.models.source import Article, FetchLog, Source
from app.ingest.http import FetchError, FetchResult, PoliteClient, RobotsDisallowed
from app.ingest.listing import ListingSelectors, parse_listing
from app.ingest.rss import FeedItem, ParsedFeed, parse_feed
from app.text.normalize import canonical_url, content_hash, excerpt_from, url_hash, word_count

logger = logging.getLogger(__name__)

# After this many consecutive failures a source is left alone until someone
# looks at it. It is not disabled in the database — that is an operator's
# decision — but it stops being polled on the normal schedule.
FAILURE_QUARANTINE_THRESHOLD = 10


@dataclass(slots=True)
class PollOutcome:
    """What one poll of one source did."""

    source_key: str
    status: str
    http_status: int | None = None
    items_seen: int = 0
    items_new: int = 0
    items_duplicate: int = 0
    items_skipped: int = 0
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status in {"stored", "not_modified"}


@dataclass(slots=True)
class IngestReport:
    outcomes: list[PollOutcome] = field(default_factory=list)

    @property
    def new_articles(self) -> int:
        return sum(outcome.items_new for outcome in self.outcomes)

    @property
    def failures(self) -> list[PollOutcome]:
        return [outcome for outcome in self.outcomes if not outcome.ok]

    def summary(self) -> str:
        return (
            f"{len(self.outcomes)} sources polled, {self.new_articles} new articles, "
            f"{len(self.failures)} failed"
        )


def sync_sources(session: Session) -> int:
    """Upsert the YAML registry into the `sources` table.

    Config is the source of truth for everything except the fetch-state
    columns (etag, last_modified, counters), which belong to the database and
    are never overwritten from YAML.

    A source removed from the registry is disabled rather than deleted: its
    articles must keep their foreign key, and the rows are still evidence
    behind insights a user has already read.
    """
    configured = {entry.key: entry for entry in load_sources()}
    existing = {row.key: row for row in session.scalars(select(Source)).all()}
    changed = 0

    for key, entry in configured.items():
        row = existing.get(key)
        if row is None:
            session.add(
                Source(
                    key=entry.key,
                    name=entry.name,
                    domain=entry.domain,
                    feed_url=entry.feed_url,
                    language=entry.language,
                    kind=entry.kind,
                    enabled=entry.enabled,
                    store_full_text=entry.store_full_text,
                    tier=entry.tier,
                )
            )
            changed += 1
            logger.info("registered source %s", key)
            continue

        updates = {
            "name": entry.name,
            "domain": entry.domain,
            "feed_url": entry.feed_url,
            "language": entry.language,
            "kind": entry.kind,
            "enabled": entry.enabled,
            "store_full_text": entry.store_full_text,
        }
        dirty = False
        for attribute, value in updates.items():
            if getattr(row, attribute) != value:
                setattr(row, attribute, value)
                dirty = True
        if dirty:
            # The feed moved or the policy changed; conditional-request state
            # for the old URL is meaningless now.
            row.etag = None
            row.last_modified = None
            changed += 1
            logger.info("updated source %s", key)

        # Deliberately outside that set. `tier` says who the publisher is,
        # not where the feed is, so changing it must not discard the etag --
        # otherwise the first sync after the column was added would force an
        # unconditional re-poll of every source for no reason.
        if row.tier != entry.tier:
            row.tier = entry.tier
            logger.info("source %s tier is now %s", key, entry.tier)

    for key, row in existing.items():
        if key not in configured and row.enabled:
            row.enabled = False
            changed += 1
            logger.warning("source %s is no longer in the registry; disabled", key)

    session.flush()
    return changed


def poll_source(session: Session, source: Source, client: PoliteClient) -> PollOutcome:
    """Fetch one feed and store what is new. Always writes a FetchLog row."""
    outcome = PollOutcome(source_key=source.key, status="error")
    log = FetchLog(source_id=source.id, started_at=datetime.now(UTC))
    session.add(log)

    try:
        result = client.get(
            source.feed_url,
            etag=source.etag,
            last_modified=source.last_modified,
            accept="application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.8",
        )
    except RobotsDisallowed as exc:
        outcome.status, outcome.error = "robots_disallowed", str(exc)
    except FetchError as exc:
        outcome.status, outcome.error = "fetch_failed", str(exc)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("unexpected error polling %s", source.key)
        outcome.status, outcome.error = "error", f"{type(exc).__name__}: {exc}"
    else:
        outcome.http_status = result.status_code
        source.last_status = result.status_code
        source.last_fetched_at = datetime.now(UTC)

        if result.not_modified:
            outcome.status = "not_modified"
        elif not result.ok:
            outcome.status = "http_error"
            outcome.error = f"HTTP {result.status_code}"
        else:
            _store_feed(session, source, result, outcome)

    _finalise(session, source, log, outcome)
    return outcome


def _store_feed(
    session: Session, source: Source, result: FetchResult, outcome: PollOutcome
) -> None:
    """Parse a 200 response and persist the articles it contains."""
    feed = _parse(source, result)
    outcome.items_seen = len(feed)

    if feed.bozo_reason and not feed.items:
        outcome.status = "parse_failed"
        outcome.error = feed.bozo_reason
        return
    if feed.bozo_reason:
        logger.info("%s parsed with warnings: %s", source.key, feed.bozo_reason)

    for item in feed.items:
        stored = _store_item(session, source, item)
        if stored == "new":
            outcome.items_new += 1
        elif stored == "duplicate":
            outcome.items_duplicate += 1
        else:
            outcome.items_skipped += 1

    source.etag = result.headers.get("etag")
    source.last_modified = result.headers.get("last-modified")
    outcome.status = "stored"


def _parse(source: Source, result: FetchResult) -> ParsedFeed:
    """Parse by source kind: a feed, or a government notice board.

    Both return `ParsedFeed`, so everything after this point -- dedupe,
    storage, tagging, the analyst -- is shared.
    """
    if source.kind != SourceKind.LISTING:
        return parse_feed(result.content)

    entry = next((s for s in load_sources() if s.key == source.key), None)
    if entry is None or entry.listing is None:
        # The row says listing but the catalog no longer agrees. Reported
        # rather than silently parsed as RSS, which would yield zero items
        # and look like an empty but healthy poll.
        return ParsedFeed(
            items=(),
            feed_title=None,
            bozo_reason=f"source {source.key!r} is kind=listing but has no selectors in config",
        )

    return parse_listing(
        result.content,
        base_url=source.feed_url,
        selectors=ListingSelectors(
            row=entry.listing.row,
            link=entry.listing.link,
            title=entry.listing.title,
            date=entry.listing.date,
        ),
    )


def _store_item(session: Session, source: Source, item: FeedItem) -> str:
    """Insert one article. Returns 'new', 'duplicate' or 'skipped'."""
    try:
        canonical = canonical_url(item.link)
        digest = url_hash(item.link)
    except ValueError as exc:
        logger.debug("skipping item with unusable link %r: %s", item.link, exc)
        return "skipped"

    if session.scalar(select(Article.id).where(Article.url_hash == digest)) is not None:
        return "duplicate"

    body_hash = content_hash(item.title, item.summary)
    if body_hash is not None:
        # The same story syndicated to a second URL. Keeping the first copy
        # is what makes the feed read as one item per event.
        duplicate = session.scalar(select(Article.id).where(Article.content_hash == body_hash))
        if duplicate is not None:
            return "duplicate"

    article = Article(
        source_id=source.id,
        url=item.link,
        canonical_url=canonical,
        url_hash=digest,
        content_hash=body_hash,
        title=item.title,
        author=item.author,
        language=source.language,
        published_at=item.published_at,
        excerpt=excerpt_from(item.summary) if item.summary else None,
        # Body text is never taken from the feed. It is populated only by the
        # extraction step, and only for sources permitted to store it.
        full_text=None,
        word_count=word_count(item.summary),
        extraction_ok=False,
    )
    try:
        # A savepoint per article, so that losing a race on the unique
        # url_hash rolls back only this row. A plain session.rollback() here
        # would discard the FetchLog and every article already stored in this
        # poll, turning one duplicate into a lost batch.
        with session.begin_nested():
            session.add(article)
            session.flush()
    except IntegrityError:
        return "duplicate"
    return "new"


def _finalise(session: Session, source: Source, log: FetchLog, outcome: PollOutcome) -> None:
    log.finished_at = datetime.now(UTC)
    log.http_status = outcome.http_status
    log.items_seen = outcome.items_seen
    log.items_new = outcome.items_new
    log.items_duplicate = outcome.items_duplicate
    log.error = outcome.error

    if outcome.ok:
        source.consecutive_failures = 0
    else:
        source.consecutive_failures += 1
        logger.warning(
            "source %s failed (%s): %s [%s consecutive]",
            source.key,
            outcome.status,
            outcome.error,
            source.consecutive_failures,
        )

    try:
        session.commit()
    except Exception:
        session.rollback()
        raise


def poll_all(session: Session, *, client: PoliteClient | None = None) -> IngestReport:
    """Poll every enabled source that is not quarantined."""
    report = IngestReport()
    owns_client = client is None
    active = client or PoliteClient()

    try:
        sources = session.scalars(select(Source).where(Source.enabled.is_(True))).all()
        for source in sources:
            if source.consecutive_failures >= FAILURE_QUARANTINE_THRESHOLD:
                logger.error(
                    "skipping %s: %s consecutive failures, needs attention",
                    source.key,
                    source.consecutive_failures,
                )
                report.outcomes.append(
                    PollOutcome(
                        source_key=source.key,
                        status="quarantined",
                        error=f"{source.consecutive_failures} consecutive failures",
                    )
                )
                continue
            report.outcomes.append(poll_source(session, source, active))
    finally:
        if owns_client:
            active.close()

    logger.info("ingest run complete: %s", report.summary())
    return report
