"""Create the local development database and load the config-driven rows.

This is the no-Docker path. It builds the schema directly from the SQLAlchemy
models instead of running Alembic, because the migrations are Postgres-only
(they create extensions and pgvector columns that SQLite has no answer for).

That difference matters and is the reason this script refuses to run anywhere
but development: against Postgres the schema must come from `alembic upgrade
head`, so that what runs in production is the thing that was reviewed. The
drift test (`tests/unit/test_schema_matches_models.py`) is what keeps the two
definitions honest with each other.

Usage:
    python scripts/init_local_db.py            # create missing tables
    python scripts/init_local_db.py --recreate # drop everything first
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
load_dotenv(BACKEND_DIR.parent / ".env")

from sqlalchemy import inspect  # noqa: E402

from app.catalog.loader import load_categories, load_regions  # noqa: E402
from app.catalog.sources import load_sources  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.models import *  # noqa: E402, F403 - registers every table on the metadata
from app.db.session import get_engine, get_session_factory  # noqa: E402
from app.ingest.pipeline import sync_sources  # noqa: E402
from app.seed.indicators import seed_indicators  # noqa: E402
from app.seed.plans import seed_plans  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--recreate",
        action="store_true",
        help="drop every table before creating it again (destroys local data)",
    )
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level)

    if settings.environment != "development":
        print(
            f"refusing to run with ENVIRONMENT={settings.environment!r}. "
            "Use `alembic upgrade head` outside development.",
            file=sys.stderr,
        )
        return 1

    engine = get_engine()
    print(f"database: {engine.url.render_as_string(hide_password=True)}")

    if engine.dialect.name == "sqlite":
        # The database file lives under backend/var/, which may not exist on a
        # fresh clone.
        database_path = engine.url.database
        if database_path and database_path != ":memory:":
            Path(database_path).parent.mkdir(parents=True, exist_ok=True)

    if args.recreate:
        print("dropping all tables")
        Base.metadata.drop_all(engine)

    Base.metadata.create_all(engine)
    tables = sorted(inspect(engine).get_table_names())
    print(f"schema ready: {len(tables)} tables")

    # Validate the configs before touching rows, so a typo fails here rather
    # than halfway through seeding.
    categories = load_categories()
    regions = load_regions()
    sources = load_sources()
    print(
        f"catalog: {len(categories)} categories, {len(regions.cities)} cities, "
        f"{len(sources)} sources"
    )

    session = get_session_factory()()
    try:
        changed = sync_sources(session)
        plans = seed_plans(session)
        indicators = seed_indicators(session)
        session.commit()
        print(f"sources synced: {changed} changed")
        print(f"plans seeded: {plans}")
        print(f"indicator definitions seeded: {indicators}")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    print("\nlocal database ready. Next:")
    print("  python scripts/ingest.py --once     # poll the live feeds")
    return 0


if __name__ == "__main__":
    sys.exit(main())
