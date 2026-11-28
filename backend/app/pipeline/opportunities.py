"""Tenders -> opportunity insights.

Relevance rule
--------------
A tender becomes an opportunity only when its **title names a key input the
catalog tracks**. Two weaker rules were tried first against 200 live notices
and both were wrong:

* scoring title + buyer matched "Purchase of General Stationery Items" to fuel,
  because the buyer is the Pakistan Atomic *Energy* Commission;
* allowing an entity match matched a computer-server tender to fuel, because
  the buyer is a gas utility.

The buyer is who is spending, not what is being bought. Requiring an input
keyword in the title is what distinguishes PSO's 5,000 MT LPG import from
PSO's office furniture, and it is the difference between an opportunities tab
worth opening and a list of everything.

Nothing is inferred. `estimated_value_pkr` stays null because PPRA's listing
does not publish a value, and guessing one would be fabrication.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.enums import DataOrigin, ImpactLevel, InsightCategory
from app.db.models.intelligence import Insight
from app.ingest.collectors.ppra import SOURCE_NAME, Tender, fetch
from app.ingest.http import PoliteClient
from app.matching.keywords import TermKind, get_keyword_index
from app.matching.tagger import tag_text

logger = logging.getLogger(__name__)

PRODUCER = "ppra-1"


@dataclass(slots=True)
class OpportunityStats:
    fetched: int = 0
    relevant: int = 0
    created: int = 0
    updated: int = 0
    expired: int = 0

    def summary(self) -> str:
        return (
            f"{self.fetched} tenders fetched, {self.relevant} relevant, "
            f"{self.created} new opportunities, {self.updated} updated, "
            f"{self.expired} already closed"
        )


def clean_title(raw: str) -> str:
    """Collapse PPRA's repeated subject and drop its serial number.

    The listing concatenates the tender subject with itself, sometimes three
    times, and appends an internal serial:

        "Semi Trailor Semi Trailor Miscellaneous SN-4794/26"
            -> "Semi Trailor Miscellaneous"
        "Tea Material Tea Material (Milk Powder...) Tea Material"
            -> "Tea Material (Milk Powder...)"

    The longest repeating leading phrase is found first, then *every* later
    copy of it is removed, because the copies are not always adjacent. If no
    phrase repeats, the title is returned untouched: a mangled headline is
    worse than a repetitive one.
    """
    text = re.sub(r"\s+", " ", raw).strip()
    text = re.sub(r"\s*\bSN-\d+/\d+\s*$", "", text, flags=re.IGNORECASE).strip()
    if not text:
        return raw

    words = text.split()
    folded = [word.lower() for word in words]

    for size in range(len(words) // 2, 0, -1):
        phrase = folded[:size]
        # Where else does the opening phrase occur?
        positions = [
            index
            for index in range(size, len(words) - size + 1)
            if folded[index : index + size] == phrase
        ]
        if not positions:
            continue

        keep: list[str] = words[:size]
        index = size
        while index < len(words):
            if folded[index : index + size] == phrase:
                index += size
                continue
            keep.append(words[index])
            index += 1
        cleaned = " ".join(keep).strip()
        return cleaned or text

    return text


def regions_for(tender: Tender) -> list[str]:
    """Pakistani places named in the buying organisation.

    PPRA writes the location into the organisation string
    ("... PSO Karachi - Pakistan"), so the catalog's region terms are scanned
    over it rather than over the tender subject.
    """
    if not tender.organisation:
        return []
    hits = get_keyword_index().scan(tender.organisation)
    return sorted(
        {
            term.key
            for terms in hits.terms.values()
            for term in terms
            if term.kind is TermKind.REGION
        }
    )


def assess(tender: Tender) -> tuple[str, list[str]] | None:
    """Return (category_key, input_keys) when this tender is relevant."""
    result = tag_text(clean_title(tender.title), None)
    top = result.top_category
    if top is None or not top.input_keys:
        return None
    return top.category_key, sorted(top.input_keys)


def _summary_for(tender: Tender) -> str:
    """Facts from the notice, joined. No generated prose."""
    parts = []
    if tender.organisation:
        parts.append(f"Buyer: {tender.organisation}")
    if tender.procurement_category:
        parts.append(f"Category: {tender.procurement_category}")
    if tender.sector:
        parts.append(f"Sector: {tender.sector}")
    if tender.closing_at:
        parts.append(f"Closes: {tender.closing_at:%d %b %Y %H:%M}")
    parts.append(f"Reference: {tender.reference}")
    return ". ".join(parts)


def store(
    session: Session, tenders: list[Tender], *, today: date | None = None
) -> OpportunityStats:
    """Create or refresh opportunity insights from tender notices."""
    stats = OpportunityStats(fetched=len(tenders))
    reference_day = today or datetime.now(UTC).date()

    for tender in tenders:
        assessment = assess(tender)
        if assessment is None:
            continue
        stats.relevant += 1

        deadline = tender.closing_at.date() if tender.closing_at else None
        if deadline is not None and deadline < reference_day:
            # A closed tender is not an opportunity. It is kept out rather
            # than stored and filtered later, so the table holds only things
            # a user could actually still bid on.
            stats.expired += 1
            continue

        category_key, input_keys = assessment
        title = clean_title(tender.title)

        existing = session.scalar(
            select(Insight).where(
                Insight.opportunity_reference == tender.reference,
                Insight.producer == PRODUCER,
            )
        )

        if existing is not None:
            # A tender can be re-advertised or corrected; keep the live copy
            # in step without creating a second row.
            existing.title = title
            existing.summary = _summary_for(tender)
            existing.opportunity_deadline = deadline
            existing.source_url = tender.detail_url
            stats.updated += 1
            continue

        session.add(
            Insight(
                business_id=None,
                event_id=None,
                category=InsightCategory.OPPORTUNITY,
                title=title,
                summary=_summary_for(tender),
                why_it_matters=None,
                impact_level=ImpactLevel.MEDIUM,
                # A keyword match on a tender subject is a strong, checkable
                # signal, but it is a match score and not a bid recommendation.
                confidence=0.8,
                source_name=SOURCE_NAME,
                source_url=tender.detail_url,
                published_at=(
                    datetime.combine(tender.advertised_on, datetime.min.time(), tzinfo=UTC)
                    if tender.advertised_on
                    else None
                ),
                category_key=category_key,
                region_keys=regions_for(tender),
                input_keys=input_keys,
                opportunity_deadline=deadline,
                opportunity_reference=tender.reference,
                # PPRA's listing publishes no contract value.
                estimated_value_pkr=None,
                recommended_actions=[],
                evidence=[
                    {
                        "source_name": SOURCE_NAME,
                        "source_domain": "epms.ppra.gov.pk",
                        "url": tender.detail_url,
                        "title": title,
                        "reference": tender.reference,
                        "published_at": (
                            tender.advertised_on.isoformat() if tender.advertised_on else None
                        ),
                    }
                ],
                origin=DataOrigin.LIVE,
                producer=PRODUCER,
            )
        )
        stats.created += 1

    session.commit()
    logger.info("opportunity build complete: %s", stats.summary())
    return stats


def collect_opportunities(
    session: Session, *, pages: int = 4, client: PoliteClient | None = None
) -> OpportunityStats:
    """Fetch PPRA and store whatever is relevant."""
    owns_client = client is None
    active = client or PoliteClient()
    try:
        tenders = fetch(active, pages=pages)
    finally:
        if owns_client:
            active.close()
    return store(session, tenders)
