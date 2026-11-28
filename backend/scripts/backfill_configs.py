"""Generate the missing intelligence configuration for existing businesses.

Businesses created through the four-step form before this was wired up have
catalog keys and no configuration, which means no search terms, no watched
commodities, no competitors and no social watches -- the monitoring never
ran and nothing on the dashboard said why.

New businesses now get one at creation. This is for the ones already in the
database. It is idempotent: a business that already has an active
configuration is skipped, so it is safe to re-run.

Usage:
    python scripts/backfill_configs.py            # report what is missing
    python scripts/backfill_configs.py --apply    # generate them
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
load_dotenv(BACKEND_DIR.parent / ".env")

from sqlalchemy import select  # noqa: E402

from app.db.models.ai import IntelligenceConfig  # noqa: E402
from app.db.models.business import Business  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.intelligence.config import ConfigUnavailableError, generate_config  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="generate the configurations (otherwise only report what is missing)",
    )
    args = parser.parse_args()

    with get_session_factory()() as session:
        businesses = session.scalars(select(Business).order_by(Business.created_at)).all()
        configured = {
            row.business_id
            for row in session.scalars(
                select(IntelligenceConfig).where(IntelligenceConfig.is_active.is_(True))
            ).all()
        }

        missing = [b for b in businesses if b.id not in configured]

        print(f"{len(businesses)} business(es), {len(missing)} without an active configuration")
        for business in missing:
            print(f"  - {business.name} ({business.category_key} / {business.city_key})")

        if not args.apply or not missing:
            if missing:
                print("\nRe-run with --apply to generate them.")
            return 0

        print()
        failures = 0
        for business in missing:
            try:
                config = generate_config(session, business)
            except ConfigUnavailableError as exc:
                failures += 1
                print(f"  SKIPPED {business.name}: {exc}")
                continue
            plan = config.payload
            print(
                f"  OK      {business.name}: v{config.version}, "
                f"{len(plan.get('commodities') or [])} commodities, "
                f"{len(plan.get('search_terms') or [])} search terms"
            )

        # `generate_config` only flushes -- it is normally called inside a
        # request whose dependency commits. A script has to do it itself, or
        # the session closes and every generated configuration is rolled
        # back while the run still reports success.
        session.commit()

        print(f"\n{len(missing) - failures} generated, {failures} skipped")
        return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
