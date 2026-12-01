"""Place stored events on the business-event axis.

The tagger fills `events.event_taxonomy_key` as it writes each row, so new
collection needs nothing from this script. Two situations do:

* **Rows tagged before the axis existed.** Migration 0012 deliberately ships
  no backfill -- a backfill inside a migration would mean embedding a copy of
  the phrase table in it, and that copy would drift from
  `config/event_taxonomy.yaml` the moment either changed. This script reads
  the live config instead, which is the only version that can be correct.
* **A taxonomy edit.** Adding a phrase or a type should reach the archive,
  not only what arrives next. `--replace` re-places every row rather than
  only the unplaced ones, so a correction applies retroactively.

Classification is pure: it reads a stored title and excerpt and writes a key
plus the phrases that produced it. Nothing is fetched, no model is called,
and re-running it over an unchanged config is a no-op that costs one pass.

Insights carry a denormalised copy of the key, so they are updated from the
event they were built from. A consolidated insight keeps the key of whichever
of its events carries one -- the same rule `pipeline/insights.py` applies when
it merges a second write-up into an existing item.

Usage:
    python scripts/backfill_event_taxonomy.py            # only unplaced rows
    python scripts/backfill_event_taxonomy.py --replace  # re-place everything
    python scripts/backfill_event_taxonomy.py --dry-run  # count, write nothing
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
load_dotenv(BACKEND_DIR.parent / ".env")

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.catalog.events import event_type_label  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.db.models.event import Event, EventCategory  # noqa: E402
from app.db.models.intelligence import Insight  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.matching import business_events  # noqa: E402

# Flushed in batches so a large archive does not build one enormous
# transaction, and so an interrupted run leaves the rows it finished.
BATCH = 200


def _top_category(session: Session, event_id: object) -> str | None:
    """The strongest category, which is the one the tagger classified under."""
    return session.scalar(
        select(EventCategory.category_key)
        .where(EventCategory.event_id == event_id)
        .order_by(EventCategory.score.desc())
        .limit(1)
    )


def backfill_events(session: Session, *, replace: bool, dry_run: bool) -> Counter[str]:
    stats: Counter[str] = Counter()
    query = select(Event)
    if not replace:
        query = query.where(Event.event_taxonomy_key.is_(None))

    pending = 0
    for event in session.scalars(query).yield_per(BATCH):
        stats["examined"] += 1
        verdict = business_events.classify(
            event.title,
            event.excerpt,
            category_key=_top_category(session, event.id),
            event_type_key=event.event_type,
        )
        if verdict is None:
            # Left null rather than filed under a catch-all. See the
            # taxonomy config header for why there is no catch-all.
            stats["unplaced"] += 1
            continue

        stats["placed"] += 1
        stats[f"via:{verdict.via}"] += 1
        if dry_run:
            continue

        event.event_taxonomy_key = verdict.key
        event.event_taxonomy_evidence = {
            "via": verdict.via,
            "phrases": list(verdict.matched_phrases),
        }
        pending += 1
        if pending >= BATCH:
            session.flush()
            pending = 0

    if not dry_run:
        session.flush()
    return stats


def backfill_insights(session: Session, *, replace: bool, dry_run: bool) -> Counter[str]:
    """Copy each event's key onto the insight built from it."""
    stats: Counter[str] = Counter()
    query = select(Insight).where(Insight.event_id.is_not(None))
    if not replace:
        query = query.where(Insight.event_taxonomy_key.is_(None))

    for insight in session.scalars(query).yield_per(BATCH):
        stats["examined"] += 1
        event = session.get(Event, insight.event_id)
        if event is None or event.event_taxonomy_key is None:
            continue
        if insight.event_taxonomy_key == event.event_taxonomy_key:
            continue
        stats["updated"] += 1
        if not dry_run:
            insight.event_taxonomy_key = event.event_taxonomy_key

    if not dry_run:
        session.flush()
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replace",
        action="store_true",
        help="re-place every row, not only the ones with no key yet",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="report what would change, write nothing"
    )
    args = parser.parse_args()
    configure_logging("INFO")

    session = get_session_factory()()
    try:
        events = backfill_events(session, replace=args.replace, dry_run=args.dry_run)
        insights = backfill_insights(session, replace=args.replace, dry_run=args.dry_run)
        if args.dry_run:
            session.rollback()
        else:
            session.commit()

        examined = events["examined"]
        placed = events["placed"]
        share = f"{placed * 100 // examined}%" if examined else "n/a"
        print()
        print(f"events examined    {examined}")
        print(f"  placed           {placed} ({share})")
        print(f"    by mapping     {events['via:industry_map']}")
        print(f"    by phrases     {events['via:phrases']}")
        print(f"  left unplaced    {events['unplaced']}")
        print(f"insights updated   {insights['updated']} of {insights['examined']} examined")

        if placed:
            print("\ntop business events:")
            counts = session.execute(
                select(Insight.event_taxonomy_key).where(Insight.event_taxonomy_key.is_not(None))
            ).all()
            for key, number in Counter(key for (key,) in counts).most_common(10):
                print(f"  {number:4d}  {event_type_label(key)}")
        if args.dry_run:
            print("\n(dry run — nothing was written)")
    finally:
        session.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
