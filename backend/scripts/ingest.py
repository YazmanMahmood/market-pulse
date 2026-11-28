"""Run the ingestion pipeline by hand.

The scheduler calls the same functions on a timer; this is the way to watch a
run, test a newly added source, or confirm what a feed actually returned.

Usage:
    python scripts/ingest.py --once                  # poll every enabled source
    python scripts/ingest.py --once --source dawn_business
    python scripts/ingest.py --status                # what each source last did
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
from app.db.models.source import Article, Source  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.ingest.http import PoliteClient  # noqa: E402
from app.ingest.pipeline import poll_all, poll_source, sync_sources  # noqa: E402


def _print_status(session: Session) -> None:
    sources = session.scalars(select(Source).order_by(Source.key)).all()
    total = session.scalar(select(func.count()).select_from(Article)) or 0
    print(f"{'source':30} {'on':>3} {'last':>6} {'fails':>6} {'articles':>9}  last fetched")
    print("-" * 92)
    for source in sources:
        count = (
            session.scalar(
                select(func.count()).select_from(Article).where(Article.source_id == source.id)
            )
            or 0
        )
        fetched = (
            source.last_fetched_at.strftime("%Y-%m-%d %H:%M:%S %Z")
            if source.last_fetched_at
            else "never"
        )
        print(
            f"{source.key:30} {'y' if source.enabled else 'n':>3} "
            f"{source.last_status or '-':>6} {source.consecutive_failures:>6} "
            f"{count:>9}  {fetched}"
        )
    print("-" * 92)
    print(f"{'TOTAL':30} {'':>3} {'':>6} {'':>6} {total:>9}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="run one ingestion pass")
    parser.add_argument("--source", help="limit the run to one source key")
    parser.add_argument("--status", action="store_true", help="show per-source state and exit")
    parser.add_argument("--sync", action="store_true", help="re-sync sources.yaml and exit")
    args = parser.parse_args()

    if not (args.once or args.status or args.sync):
        parser.error("choose one of --once, --status or --sync")

    settings = get_settings()
    configure_logging(settings.log_level)

    session = get_session_factory()()
    try:
        if args.sync:
            changed = sync_sources(session)
            session.commit()
            print(f"{changed} source rows changed")
            return 0

        if args.status:
            _print_status(session)
            return 0

        # --once
        sync_sources(session)
        session.commit()

        if args.source:
            source = session.scalar(select(Source).where(Source.key == args.source))
            if source is None:
                print(f"unknown source: {args.source}", file=sys.stderr)
                return 1
            with PoliteClient() as client:
                outcome = poll_source(session, source, client)
            outcomes = [outcome]
        else:
            outcomes = poll_all(session).outcomes

        print()
        print(f"{'source':30} {'status':16} {'http':>5} {'seen':>5} {'new':>5} {'dup':>5}")
        print("-" * 72)
        for outcome in outcomes:
            print(
                f"{outcome.source_key:30} {outcome.status:16} "
                f"{outcome.http_status or '-':>5} {outcome.items_seen:>5} "
                f"{outcome.items_new:>5} {outcome.items_duplicate:>5}"
            )
            if outcome.error:
                print(f"{'':30} error: {outcome.error[:100]}")
        print("-" * 72)
        total_new = sum(outcome.items_new for outcome in outcomes)
        stored = session.scalar(select(func.count()).select_from(Article)) or 0
        print(f"{total_new} new articles this run; {stored} stored in total")
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
