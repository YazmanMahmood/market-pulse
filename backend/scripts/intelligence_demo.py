"""Run five hypothetical businesses through the Groq intelligence layer.

What this proves, or fails to: that the configuration a business gets is
*its own*. Five profiles across five industries go in; five configurations
come out, and the script prints what each one decided to monitor plus the
overlap between them. A high overlap would mean the model is emitting an
industry template with the name changed, which is the specific failure this
design is meant to avoid.

Nothing is persisted. The profiles are hypothetical, so writing them into the
database would put five fictional tenants next to the real one. The whole run
happens inside one transaction that is rolled back at the end -- which also
means the monitoring pass reads the *real* collected archive, rather than an
empty temporary database where every search would return nothing and prove
nothing.

Usage:
    python scripts/intelligence_demo.py              # configurations only
    python scripts/intelligence_demo.py --monitor    # also run a full pass
    python scripts/intelligence_demo.py --json out.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
load_dotenv(BACKEND_DIR.parent / ".env")

# Model output contains non-breaking hyphens, rupee signs and Urdu. The
# Windows console defaults to cp1252 and raises on all three, which would
# fail the run over a character in a report.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.db.models.ai import BusinessProfile  # noqa: E402
from app.db.models.business import Business, BusinessInput, BusinessRegion  # noqa: E402
from app.db.models.enums import BusinessSize  # noqa: E402
from app.db.models.user import User  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.intelligence.config import ConfigUnavailableError, generate_config  # noqa: E402
from app.intelligence.orchestrator import run_for_business  # noqa: E402
from app.intelligence.profile import seal_revenue  # noqa: E402
from app.providers.llm import get_llm_client  # noqa: E402

# Five hypothetical businesses. They are not customers and are never
# committed; see the module docstring.
PROFILES: list[dict[str, Any]] = [
    {
        "name": "Shaheen Builders",
        "category_key": "construction",
        "city_key": "lahore",
        "regions": ["punjab"],
        "industry": "Construction",
        "sub_industry": "Residential and small commercial contracting",
        "description": (
            "A mid-size contractor building houses and small commercial plazas in and "
            "around Lahore. Pours its own slabs, buys cement and steel directly, and "
            "subcontracts electrical and finishing work."
        ),
        "operating_cities": ["Lahore"],
        "products_services": ["House construction", "Plaza construction", "Renovation"],
        "suppliers": ["Maple Leaf Cement", "Ittefaq Steel", "local sand and crush suppliers"],
        "competitors": ["Izhar Group", "local Lahore contractors"],
        "major_expenses": ["cement", "steel bars", "labour wages", "diesel for machinery"],
        "risks": ["Steel price swings", "Payment delays from clients", "Labour shortage"],
        "goals": ["Win two public-sector contracts", "Reduce material wastage"],
        "market_dependencies": ["Housing demand", "Cement and steel prices", "Interest rates"],
        "revenue_range": "PKR 300-500 million a year",
    },
    {
        "name": "Indus Freight Movers",
        "category_key": "transport",
        "city_key": "karachi",
        "regions": ["sindh", "punjab"],
        "industry": "Transport and logistics",
        "sub_industry": "Long-haul goods transport",
        "description": (
            "Runs forty prime movers hauling containers from Karachi port to upcountry "
            "Punjab, plus a small bonded warehouse near the port."
        ),
        "operating_cities": ["Karachi", "Lahore", "Faisalabad"],
        "products_services": ["Container haulage", "Bonded warehousing", "Customs clearing"],
        "suppliers": ["PSO for fuel", "General Tyre", "local workshops"],
        "competitors": ["NLC", "TCS Logistics", "local fleet owners"],
        "major_expenses": ["high speed diesel", "tyres", "driver wages", "tolls", "spare parts"],
        "risks": ["Fuel price rises", "Port congestion", "Highway closures"],
        "goals": ["Add ten trucks", "Win a retail distribution contract"],
        "market_dependencies": ["Import volumes at Karachi port", "Diesel price", "Toll rates"],
        "revenue_range": "PKR 800 million a year",
    },
    {
        "name": "Punjab Foods Processing",
        "category_key": "food",
        "city_key": "faisalabad",
        "regions": ["punjab"],
        "industry": "Food manufacturing",
        "sub_industry": "Flour milling and packaged snacks",
        "description": (
            "Mills wheat into flour and produces packaged snacks sold through "
            "distributors across Punjab. Runs its own cold store for seasonal inputs."
        ),
        "operating_cities": ["Faisalabad", "Lahore", "Multan"],
        "products_services": ["Wheat flour", "Packaged snacks", "Contract milling"],
        "suppliers": ["Punjab wheat growers", "packaging film importers"],
        "competitors": ["Bake Parlor", "local millers"],
        "major_expenses": ["wheat", "electricity", "packaging film", "gas for boilers"],
        "risks": ["Wheat support price changes", "Gas load shedding", "Import duty on film"],
        "goals": ["Launch a retail brand", "Reduce energy cost per tonne"],
        "market_dependencies": ["Wheat crop and support price", "Energy tariffs", "Rupee"],
        "revenue_range": "PKR 1.2 billion a year",
    },
    {
        "name": "Ravi Agri Trading",
        "category_key": "agriculture",
        "city_key": "multan",
        "regions": ["punjab", "sindh"],
        "industry": "Agricultural trading",
        "sub_industry": "Commodity buying and export brokerage",
        "description": (
            "Buys cotton, rice and maize from growers and mandis across southern Punjab "
            "and Sindh, and sells to exporters and processors. Holds limited stock."
        ),
        "operating_cities": ["Multan", "Rahim Yar Khan", "Sukkur"],
        "products_services": ["Cotton trading", "Rice procurement", "Maize supply"],
        "suppliers": ["Growers", "mandi arhtis"],
        "competitors": ["Larger trading houses", "mandi commission agents"],
        "major_expenses": ["commodity purchases", "storage", "freight", "financing cost"],
        "risks": ["Crop failure", "Export policy changes", "Price volatility", "Credit exposure"],
        "goals": ["Begin direct exports", "Secure warehouse financing"],
        "market_dependencies": [
            "Crop output",
            "Export policy",
            "International commodity prices",
            "Rupee",
        ],
        "revenue_range": "PKR 2 billion a year",
    },
    {
        "name": "Capital Precision Engineering",
        "category_key": "manufacturing",
        "city_key": "islamabad",
        "regions": ["punjab", "kp"],
        "industry": "Manufacturing",
        "sub_industry": "Precision metal components and light fabrication",
        "description": (
            "Machines metal components for industrial and auto-parts customers from a "
            "workshop in the Islamabad industrial estate. Imports specialist tooling."
        ),
        "operating_cities": ["Islamabad", "Rawalpindi", "Peshawar"],
        "products_services": ["CNC machined parts", "Light fabrication", "Tooling repair"],
        "suppliers": ["Imported steel stock", "tooling importers", "local scrap dealers"],
        "competitors": ["Gujranwala engineering workshops", "importers of finished parts"],
        "major_expenses": ["steel and alloys", "electricity", "imported tooling", "skilled labour"],
        "risks": ["Import duty changes", "Electricity tariffs", "Rupee depreciation"],
        "goals": ["Qualify as an auto-parts tier-2 supplier", "Add a second CNC line"],
        "market_dependencies": ["Industrial demand", "Import tariffs", "Energy cost", "Rupee"],
        "revenue_range": "PKR 150 million a year",
    },
]


def build(session: Session, spec: dict[str, Any]) -> Business:
    """Create an uncommitted business and profile for one hypothetical."""
    user = User(
        email=f"demo-{spec['category_key']}@example.invalid",
        # Not a hash and not loggable-into; the row is rolled back anyway.
        password_hash="not-a-real-account",  # noqa: S106 - placeholder, never committed
        is_active=False,
    )
    session.add(user)
    session.flush()

    business = Business(
        owner_user_id=user.id,
        name=spec["name"],
        category_key=spec["category_key"],
        city_key=spec["city_key"],
        size=BusinessSize.SMALL,
        description=spec["description"],
        products_services=spec["products_services"],
        target_customers=[],
        suppliers=spec["suppliers"],
        onboarding_completed=True,
    )
    for region in {*spec["regions"], spec["city_key"]}:
        business.regions.append(BusinessRegion(region_key=region))
    session.add(business)
    session.flush()

    from app.catalog.loader import get_category

    for item in get_category(spec["category_key"]).key_inputs:
        if item.default_selected:
            business.inputs.append(
                BusinessInput(input_key=item.key, label=item.label, is_custom=False)
            )

    profile = BusinessProfile(
        business_id=business.id,
        industry=spec["industry"],
        sub_industry=spec["sub_industry"],
        description=spec["description"],
        operating_cities=spec["operating_cities"],
        operating_regions=spec["regions"],
        products_services=spec["products_services"],
        suppliers=spec["suppliers"],
        competitors=spec["competitors"],
        major_expenses=spec["major_expenses"],
        risks=spec["risks"],
        goals=spec["goals"],
        market_dependencies=spec["market_dependencies"],
        category_key=spec["category_key"],
        category_confidence=1.0,
        completeness=1.0,
        producer="demo-fixture",
    )
    session.add(profile)
    session.flush()
    seal_revenue(profile, {"revenue_range": spec["revenue_range"]})
    session.flush()
    return business


def names(payload: dict[str, Any], section: str) -> list[str]:
    return [
        str(item.get("name"))
        for item in (payload.get(section) or [])
        if isinstance(item, dict) and item.get("name")
    ]


def overlap(first: list[str], second: list[str]) -> float:
    """Jaccard overlap, casefolded. 1.0 would mean an identical list."""
    left = {item.strip().lower() for item in first}
    right = {item.strip().lower() for item in second}
    if not left or not right:
        return 0.0
    return round(len(left & right) / len(left | right), 3)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--monitor",
        action="store_true",
        help="also run a full monitoring pass for each profile against the stored archive",
    )
    parser.add_argument("--json", type=Path, help="write the configurations to this file")
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level)

    client = get_llm_client()
    if not client.is_enabled:
        print("LLM_ENABLED is false. Set it, with a key and model, and run again.")
        return 1

    session = get_session_factory()()
    report: dict[str, Any] = {"profiles": {}}

    try:
        for spec in PROFILES:
            print(f"\n=== {spec['name']} ({spec['category_key']}, {spec['city_key']}) ===")
            business = build(session, spec)
            try:
                config = generate_config(session, business)
            except ConfigUnavailableError as exc:
                print(f"   configuration failed: {exc}")
                continue

            payload = config.payload
            print(f"   summary: {payload.get('summary', '')[:300]}")
            for section in (
                "commodities",
                "competitors",
                "government_departments",
                "economic_indicators",
                "regulatory_changes",
                "project_categories",
                "tender_categories",
                "threats",
                "opportunities",
            ):
                found = names(payload, section)
                print(f"   {section:24} {', '.join(found) if found else '-'}")
            print(f"   {'search terms':24} {', '.join(payload.get('search_terms') or [])}")
            print(f"   {'regions':24} {', '.join(config.region_keys)}")
            print(f"   {'monitored every':24} {config.monitoring_frequency_hours}h")

            report["profiles"][spec["name"]] = {
                "category_key": spec["category_key"],
                "config": payload,
                "region_keys": config.region_keys,
                "frequency_hours": config.monitoring_frequency_hours,
            }

            if args.monitor:
                result = run_for_business(session, business, client=client, force=True)
                print(f"   monitoring: {result.summary()}")
                report["profiles"][spec["name"]]["run"] = {
                    "status": result.status.value,
                    "tool_calls": result.tool_calls,
                    "rows": result.rows,
                    "findings": result.findings,
                    "rejected": result.rejected,
                    "note": result.note,
                }
                from app.intelligence.orchestrator import recent_findings

                for finding in recent_findings(session, business.id, limit=5):
                    print(f"      - [{finding.impact_level.value}] {finding.what_happened[:90]}")
                    print(f"        why: {finding.why_it_matters[:160]}")
                    print(f"        source: {finding.source_name} {finding.source_url[:80]}")

        # --- how different are they? ---------------------------------------
        print("\n=== commodity-list overlap between profiles ===")
        print("   1.0 would mean two businesses were handed the same list.")
        entries = list(report["profiles"].items())
        pairs = []
        for index, (name_a, data_a) in enumerate(entries):
            for name_b, data_b in entries[index + 1 :]:
                score = overlap(
                    names(data_a["config"], "commodities"), names(data_b["config"], "commodities")
                )
                pairs.append(score)
                print(f"   {name_a[:28]:30} vs {name_b[:28]:30} {score}")
        if pairs:
            print(f"   mean overlap: {round(sum(pairs) / len(pairs), 3)}")
            report["mean_commodity_overlap"] = round(sum(pairs) / len(pairs), 3)

        if args.json:
            args.json.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
            print(f"\nwritten to {args.json}")
        return 0
    finally:
        # Nothing from this script reaches the database. The five profiles are
        # hypothetical and a committed row would be a fictional tenant.
        session.rollback()
        session.close()
        print("\n(rolled back: no demo rows were written)")


if __name__ == "__main__":
    sys.exit(main())
