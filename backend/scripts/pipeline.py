"""Run the full intelligence pipeline end to end.

    collect -> tag -> consolidate -> match

The scheduler runs these same four functions on separate timers. This script
is how you run them by hand and see what each stage did.

Usage:
    python scripts/pipeline.py                 # every stage
    python scripts/pipeline.py --skip-collect  # re-process what is stored
    python scripts/pipeline.py --stats         # what is in the database now
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
load_dotenv(BACKEND_DIR.parent / ".env")

from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.db.models.business import Business  # noqa: E402
from app.db.models.event import Event  # noqa: E402
from app.db.models.intelligence import Insight, InsightMatch  # noqa: E402
from app.db.models.source import Article, Source  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.ingest.collectors import run_collectors  # noqa: E402
from app.ingest.pipeline import poll_all, sync_sources  # noqa: E402
from app.ingest.prices import collect_prices  # noqa: E402
from app.matching.relevance import match_all  # noqa: E402
from app.matching.tagger import tag_pending_articles  # noqa: E402
from app.pipeline.analyst import analyse_insights  # noqa: E402
from app.pipeline.competitors import match_competitors  # noqa: E402
from app.pipeline.insights import build_pending_insights  # noqa: E402
from app.pipeline.opportunities import collect_opportunities  # noqa: E402
from app.pipeline.projects import assess_impacts, extract_projects  # noqa: E402


def _count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def print_stats(session: Session) -> None:
    print("\nstored:")
    for label, model in (
        ("sources", Source),
        ("articles", Article),
        ("events (tagged)", Event),
        ("insights", Insight),
        ("businesses", Business),
        ("insight matches", InsightMatch),
    ):
        print(f"  {label:20} {_count(session, model):>6}")

    by_category = session.execute(
        select(Insight.category, func.count())
        .group_by(Insight.category)
        .order_by(func.count().desc())
    ).all()
    if by_category:
        print("\ninsights by kind:")
        for category, count in by_category:
            print(f"  {category.value:20} {count:>6}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-collect", action="store_true", help="do not fetch feeds")
    parser.add_argument("--stats", action="store_true", help="print counts and exit")
    parser.add_argument("--skip-analyst", action="store_true", help="do not call the LLM analyst")
    parser.add_argument(
        "--skip-prices", action="store_true", help="do not collect construction prices"
    )
    parser.add_argument(
        "--skip-projects", action="store_true", help="do not extract or assess projects"
    )
    parser.add_argument(
        "--project-limit", type=int, default=15, help="max items sent to the project extractor"
    )
    parser.add_argument(
        "--analyst-limit",
        type=int,
        default=None,
        help="max insights to analyse this run (default: LLM_MAX_INSIGHTS_PER_RUN)",
    )
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level)
    session = get_session_factory()()

    try:
        if args.stats:
            print_stats(session)
            return 0

        if not args.skip_collect:
            print("== collect ==")
            sync_sources(session)
            session.commit()
            report = poll_all(session)
            print(f"   {report.summary()}")
            for failure in report.failures:
                print(f"   ! {failure.source_key}: {failure.status} {failure.error}")
            print("== indicators ==")
            print(f"   {run_collectors(session).summary()}")

            print("== opportunities ==")
            print(f"   {collect_opportunities(session, pages=settings.ppra_pages).summary()}")

        else:
            print("== collect (skipped) ==")

        # Its own stage rather than part of `collect`: --skip-collect means
        # "do not poll the feeds", and prices are rate pages, not feeds.
        # Refreshing prices without re-polling the news is a normal thing to
        # want.
        if args.skip_prices:
            print("== construction prices (skipped) ==")
        else:
            print("== construction prices ==")
            price_stats, price_notes = collect_prices(session)
            session.commit()
            print(f"   {price_stats.summary()}")
            for key, note in price_notes.items():
                print(f"   ! {key}: {note[:110]}")

        print("== tag ==")
        print(f"   {tag_pending_articles(session).summary()}")

        print("== consolidate ==")
        print(f"   {build_pending_insights(session).summary()}")
        session.commit()

        if args.skip_analyst:
            print("== analyse (skipped) ==")
        else:
            print("== analyse ==")
            stats = analyse_insights(session, limit=args.analyst_limit)
            if stats.considered == 0:
                print("   nothing new to analyse")
            else:
                print(
                    f"   analysed {stats.analysed}/{stats.considered}"
                    f" (failed {stats.failed}, skipped {stats.skipped});"
                    f" tokens in/out {stats.prompt_tokens}/{stats.completion_tokens}"
                )
            session.commit()

        if args.skip_projects:
            print("== projects (skipped) ==")
        else:
            print("== projects ==")
            print(f"   {extract_projects(session, limit=args.project_limit).summary()}")
            session.commit()
            print(f"   {assess_impacts(session, limit=args.project_limit).summary()}")
            session.commit()

        print("== competitors ==")
        print(f"   {match_competitors(session).summary()}")
        session.commit()

        print("== match ==")
        business_count = _count(session, Business)
        if business_count == 0:
            print("   no businesses yet — complete onboarding to get a personalised feed")
        else:
            print(f"   {match_all(session).summary()}")

        print_stats(session)
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
