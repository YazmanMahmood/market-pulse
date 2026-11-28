"""Run the Groq monitoring pass by hand.

The scheduler runs this same function hourly and lets each business's
configuration decide whether it is due. This is how you run it now and see
what each pass did -- including the passes that skipped, which are the
common and correct outcome between collections.

Usage:
    python scripts/run_intelligence.py                 # everything that is due
    python scripts/run_intelligence.py --force         # ignore the intervals
    python scripts/run_intelligence.py --config-only   # (re)build configurations
    python scripts/run_intelligence.py --findings      # print what is stored
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
load_dotenv(BACKEND_DIR.parent / ".env")

if hasattr(sys.stdout, "reconfigure"):
    # Findings carry rupee signs, Urdu and non-breaking hyphens; the Windows
    # console defaults to cp1252 and raises on all three.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from sqlalchemy import select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.db.models.business import Business  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.intelligence.config import ConfigUnavailableError, active_config, generate_config  # noqa: E402
from app.intelligence.orchestrator import recent_findings, run_for_business  # noqa: E402
from app.providers.llm import get_llm_client  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="ignore interval and watermark checks")
    parser.add_argument(
        "--config-only", action="store_true", help="generate configurations and stop"
    )
    parser.add_argument("--findings", action="store_true", help="print stored findings and stop")
    parser.add_argument("--limit", type=int, default=10, help="findings to print per business")
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level)
    session = get_session_factory()()

    try:
        businesses = list(session.scalars(select(Business).order_by(Business.created_at)))
        if not businesses:
            print("no businesses registered yet")
            return 0

        for business in businesses:
            print(f"\n=== {business.name} ({business.category_key}, {business.city_key}) ===")

            if args.findings:
                for finding in recent_findings(session, business.id, limit=args.limit):
                    print(
                        f"   [{finding.impact_level.value}/{finding.stance.value}] "
                        f"{finding.what_happened[:100]}"
                    )
                    print(f"      {finding.source_name} — {finding.source_url[:90]}")
                    print(f"      why: {finding.why_it_matters[:200]}")
                continue

            config = active_config(session, business.id)
            if config is None or args.config_only:
                client = get_llm_client()
                if not client.is_enabled:
                    print("   no model configured; set LLM_ENABLED and a key")
                    return 1
                try:
                    config = generate_config(session, business)
                    session.commit()
                    print(f"   configuration v{config.version} written")
                except ConfigUnavailableError as exc:
                    print(f"   configuration failed: {exc}")
                    continue
            if args.config_only:
                continue

            result = run_for_business(session, business, trigger="manual", force=args.force)
            session.commit()
            print(f"   {result.summary()}")
            for finding in recent_findings(session, business.id, limit=5):
                print(f"      - [{finding.impact_level.value}] {finding.what_happened[:90]}")

        return 0
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
