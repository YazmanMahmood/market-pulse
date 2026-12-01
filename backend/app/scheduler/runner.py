"""Scheduler process.

Runs as its own container. APScheduler inside the API would fire every job
once per uvicorn worker; here there is a single process, and it additionally
holds a PostgreSQL advisory lock so that a rolling restart, a second copy
started by hand, or a scaled deployment cannot double-run ingestion.

Seven jobs, on intervals set by how often each source actually changes and by
what each one costs. Collection is nearly free and runs every half hour;
the model-backed jobs -- the market analyst and the per-business monitoring
agent -- run on their own timers and exit immediately when no model is
configured, so the whole scheduler still works on rules alone.
"""

from __future__ import annotations

import logging
import signal
import sys
from datetime import UTC, datetime
from types import FrameType

from apscheduler.schedulers.blocking import BlockingScheduler
from sqlalchemy import Connection, select, text

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.models.business import Business
from app.db.models.enums import IntelligenceRunStatus
from app.db.session import get_engine, get_session_factory
from app.impact.accuracy import resolve_due_checks
from app.ingest.collectors import run_collectors
from app.ingest.pipeline import poll_all, sync_sources
from app.intelligence import alerting
from app.intelligence.orchestrator import run_all
from app.matching.relevance import match_all
from app.matching.tagger import tag_pending_articles
from app.pipeline.analyst import analyse_insights
from app.pipeline.insights import build_pending_insights
from app.pipeline.opportunities import collect_opportunities
from app.pipeline.projects import assess_impacts, extract_projects
from app.providers.llm import get_llm_client
from app.social.analyse import analyse_for_business
from app.social.collect import collect_for_business
from app.social.events import group_findings

logger = logging.getLogger(__name__)

# Arbitrary but fixed: every scheduler instance competes for this one key.
ADVISORY_LOCK_KEY = 0x6D70_5343


def acquire_singleton_lock(connection: Connection) -> bool:
    """Try to become the one scheduler. Non-blocking.

    The lock is held for as long as the connection lives and is released
    automatically if the process dies, so a crashed scheduler does not need
    manual cleanup before a replacement can start.
    """
    return bool(
        connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": ADVISORY_LOCK_KEY})
    )


def run_collection() -> None:
    """Poll every feed, then tag and consolidate whatever arrived.

    One session for the whole pass. Each stage commits its own work, so a
    failure in tagging does not discard articles that were already stored.
    """
    session = get_session_factory()()
    try:
        sync_sources(session)
        session.commit()
        report = poll_all(session)
        logger.info("collection: %s", report.summary())
        logger.info("tagging: %s", tag_pending_articles(session).summary())
        logger.info("insights: %s", build_pending_insights(session).summary())
        logger.info("matching: %s", match_all(session).summary())
    except Exception:
        logger.exception("collection run failed")
        session.rollback()
    finally:
        session.close()


def run_indicators() -> None:
    session = get_session_factory()()
    try:
        logger.info("indicators: %s", run_collectors(session).summary())
    except Exception:
        logger.exception("indicator run failed")
        session.rollback()
    finally:
        session.close()


def run_opportunities() -> None:
    session = get_session_factory()()
    try:
        pages = get_settings().ppra_pages
        logger.info("opportunities: %s", collect_opportunities(session, pages=pages).summary())
        # New opportunities are market-wide until they are matched to a
        # business, so matching runs here too rather than waiting for the
        # next news pass.
        logger.info("matching: %s", match_all(session).summary())
    except Exception:
        logger.exception("opportunity run failed")
        session.rollback()
    finally:
        session.close()


def run_alerting() -> None:
    """Fire the owner-written alert rules over recent matches.

    Separate from `collection` and `opportunities`, both of which call
    `match_all`, because a rule that has just been written should be tried
    against what is already stored rather than waiting for the next news
    cycle. The pass is idempotent -- an insight that already has an alert
    for this business is skipped -- so running it on its own timer costs a
    query per business when nothing is new.
    """
    session = get_session_factory()()
    try:
        logger.info("alerting: %s", alerting.run_all(session).summary())
        session.commit()
    except Exception:
        logger.exception("alerting run failed")
        session.rollback()
    finally:
        session.close()


def run_analysis() -> None:
    """The market-level model steps: analyst, then project extraction.

    Separate from `collection` because they are the parts that cost money.
    A feed poll that returns 304 is free; this is one call per unanalysed
    insight, so it runs on its own timer and exits immediately when no model
    is configured.
    """
    client = get_llm_client()
    if not client.is_enabled:
        logger.info("analysis: no model configured, skipping")
        return

    session = get_session_factory()()
    try:
        logger.info("analyst: %s", analyse_insights(session).as_dict())
        session.commit()
        logger.info("projects: %s", extract_projects(session).summary())
        session.commit()
        logger.info("project impacts: %s", assess_impacts(session).summary())
        session.commit()
    except Exception:
        logger.exception("analysis run failed")
        session.rollback()
    finally:
        session.close()


def run_intelligence() -> None:
    """The per-business monitoring pass.

    Each business decides its own interval through its configuration, so this
    job ticks hourly and `run_for_business` does the deciding: a business
    monitored daily is skipped on twenty-three of those ticks, cheaply and
    without a model call. `run_all` commits per tenant.
    """
    client = get_llm_client()
    if not client.is_enabled:
        logger.info("intelligence: no model configured, skipping")
        return

    session = get_session_factory()()
    try:
        results = run_all(session, client=client, trigger="scheduled")
        ran = [result for result in results if result.status is not IntelligenceRunStatus.SKIPPED]
        logger.info(
            "intelligence: %d businesses, %d ran, %d findings",
            len(results),
            len(ran),
            sum(result.findings for result in results),
        )
        for result in ran:
            logger.info("intelligence business=%s %s", result.business_id, result.summary())
    except Exception:
        logger.exception("intelligence run failed")
        session.rollback()
    finally:
        session.close()


def run_social() -> None:
    """Collect public social content, then read it against each profile.

    Separate from `intelligence` because the two fail differently: this one
    is bounded by what platforms permit, and a refusal here disables a watch
    rather than retrying. Collection runs even with no model configured --
    the posts are still worth having -- and only the analysis step is
    skipped, which is why the LLM check is inside the loop rather than at
    the top.
    """
    session = get_session_factory()()
    try:
        businesses = list(session.scalars(select(Business).order_by(Business.created_at)))
        analyse = get_llm_client().is_enabled
        for business in businesses:
            try:
                stats = collect_for_business(session, business)
                if analyse:
                    analyse_for_business(session, business)
                    # Group before committing: an alert belongs to the report
                    # it was raised for, and splitting the two across
                    # transactions could leave one without the other.
                    group_findings(session, business)
                session.commit()
                if stats.watches:
                    logger.info("social business=%s %s", business.id, stats.summary())
            except Exception:
                logger.exception("social run failed for business %s", business.id)
                session.rollback()
    except Exception:
        logger.exception("social run failed")
        session.rollback()
    finally:
        session.close()


def run_forecast_scoring() -> None:
    """Score forecasts whose horizon has elapsed against collected prices.

    Deliberately not done on the dashboard read. Resolving a check writes,
    and a GET that scored its own forecasts would give different numbers
    depending on who opened the page and when -- the accuracy figure has to
    be a property of the data, not of the traffic.

    Cheap and model-free: it reads price rows that were collected anyway and
    does arithmetic. Re-running it is harmless because a resolved check is
    never rescored.
    """
    session = get_session_factory()()
    try:
        result = resolve_due_checks(session)
        session.commit()
        if result.checked:
            logger.info("forecast scoring %s", result.summary())
    except Exception:
        logger.exception("forecast scoring failed")
        session.rollback()
    finally:
        session.close()


def register_jobs(scheduler: BlockingScheduler) -> None:
    """Attach scheduled jobs.

    Intervals are set by how often each source actually changes, not by how
    often we could ask. News feeds carry conditional-request headers so an
    unchanged poll costs the publisher almost nothing; the exchange rate
    refreshes once a day; PPRA's notice board turns over slowly.

    `max_instances=1` and `coalesce=True` matter: a slow run must never be
    overlapped by the next tick, and a scheduler that was down for an hour
    should resume with one run rather than replaying every missed tick.
    """
    scheduler.add_job(
        run_collection,
        "interval",
        minutes=30,
        id="collection",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=600,
        next_run_time=datetime.now(UTC),
    )
    scheduler.add_job(
        run_indicators,
        "interval",
        hours=6,
        id="indicators",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        run_opportunities,
        "interval",
        hours=12,
        id="opportunities",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    # Offset from `collection` by design: analysing insights the same minute
    # they are consolidated means every run competes with ingestion for the
    # same rate limit.
    scheduler.add_job(
        run_analysis,
        "interval",
        hours=2,
        id="analysis",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=1800,
    )
    # Hourly tick, per-business intervals. The job is nearly free when
    # nothing is due; see `run_intelligence`.
    scheduler.add_job(
        run_intelligence,
        "interval",
        hours=1,
        id="intelligence",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=1800,
    )
    # Six-hourly, and each watch carries its own conservative rate limit.
    # Public social content does not move fast enough to justify more, and a
    # slower cadence is part of what makes reading it acceptable.
    scheduler.add_job(
        run_social,
        "interval",
        hours=6,
        id="social",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    # Twenty minutes, offset from everything that writes matches. Rules are
    # the one part of the product a reader expects to respond to a change
    # they just made, and the pass is a handful of queries when nothing has
    # arrived since the last one.
    scheduler.add_job(
        run_alerting,
        "interval",
        minutes=20,
        id="alerting",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=600,
    )
    # Daily. A forecast comes due on the horizon's timescale -- a week at
    # the shortest -- so checking more often would spend queries to discover
    # nothing, and checking less often would leave scored results stale on
    # the dashboard for days after the price that settled them arrived.
    scheduler.add_job(
        run_forecast_scoring,
        "interval",
        hours=24,
        id="forecast_scoring",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=7200,
    )
    logger.info("registered %s jobs", len(scheduler.get_jobs()))


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)

    engine = get_engine()
    connection = engine.connect()

    if engine.dialect.name == "postgresql":
        if not acquire_singleton_lock(connection):
            logger.warning("another scheduler already holds the lock; exiting")
            connection.close()
            return 0
        logger.info("scheduler acquired the singleton lock")
    else:
        # Advisory locks are a PostgreSQL feature. The local SQLite setup is
        # single-process by definition, so the guard is skipped rather than
        # faked — and it is said out loud, because running two schedulers
        # against SQLite would double-collect with nothing to stop it.
        logger.warning(
            "running on %s: no advisory lock available, "
            "do not start a second scheduler against this database",
            engine.dialect.name,
        )
    scheduler = BlockingScheduler(timezone="Asia/Karachi")
    register_jobs(scheduler)

    def shutdown(signum: int, _frame: FrameType | None) -> None:
        logger.info("received signal %s, shutting down", signum)
        scheduler.shutdown(wait=False)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    try:
        scheduler.start()
    finally:
        connection.close()
        logger.info("scheduler stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
