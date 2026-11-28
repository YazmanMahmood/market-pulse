"""The HTML notice-board parser.

Fixtures are trimmed from the real pages: FBR's homepage ticker and the
tender list on mnfsr.gov.pk. Both were fetched and confirmed before the
sources were added, as docs/SOURCES.md requires.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.ingest.listing import ListingSelectors, parse_date, parse_listing

FBR_TICKER = """
<html><body>
  <div class="modern-ticker-wrapper"><div class="modern-ticker-content">
    <span><a href="https://download1.fbr.gov.pk/Docs/AC-Business.pdf">
      Modification in Anomaly Committee - Business (17.06.2026)</a></span>
    <span><a href="/Docs/FinanceAct2026.pdf">Finance Act 2026</a></span>
    <span><a href="#">more</a></span>
  </div></div>
</body></html>
"""

MNFSR_TENDERS = """
<html><body><ul>
  <li><div class="task-title"><span class="task-title-sp">
    <a href="/TenderDetail/abc123">PROCUREMENT OF NON-CONSULTANCY SERVICES</a>
  </span></div><div class="date">Closing 31.12.2026</div></li>
  <li><div class="task-title"><span class="task-title-sp">
    <a href="/TenderDetail/def456">Corrigendum Notice - Procurement of Stationery</a>
  </span></div><div class="date">09.10.2026</div></li>
</ul></body></html>
"""

FBR_ROW = '//div[contains(@class,"modern-ticker-content")]//span[.//a[@href]]'
MNFSR_ROW = '//li[.//div[contains(@class,"task-title")]]'


def test_reads_rows_and_resolves_relative_links() -> None:
    feed = parse_listing(
        FBR_TICKER, base_url="https://www.fbr.gov.pk/", selectors=ListingSelectors(row=FBR_ROW)
    )
    links = [item.link for item in feed.items]
    assert "https://download1.fbr.gov.pk/Docs/AC-Business.pdf" in links
    assert "https://www.fbr.gov.pk/Docs/FinanceAct2026.pdf" in links


def test_date_in_the_title_is_extracted() -> None:
    feed = parse_listing(
        FBR_TICKER, base_url="https://www.fbr.gov.pk/", selectors=ListingSelectors(row=FBR_ROW)
    )
    anomaly = next(i for i in feed.items if i.title.startswith("Modification in Anomaly"))
    assert anomaly.published_at == datetime(2026, 6, 17, tzinfo=UTC)


def test_an_undated_row_has_no_date_rather_than_today() -> None:
    """Stamping `now` on an undated notice would make old circulars look new."""
    feed = parse_listing(
        FBR_TICKER, base_url="https://www.fbr.gov.pk/", selectors=ListingSelectors(row=FBR_ROW)
    )
    finance_act = next(i for i in feed.items if i.title == "Finance Act 2026")
    assert finance_act.published_at is None


def test_anchors_without_a_real_target_are_skipped() -> None:
    feed = parse_listing(
        FBR_TICKER, base_url="https://www.fbr.gov.pk/", selectors=ListingSelectors(row=FBR_ROW)
    )
    assert all(not item.link.endswith("#") for item in feed.items)
    # "more" is also below the title-length floor.
    assert all(item.title != "more" for item in feed.items)


def test_nested_row_structure_with_separate_date_node() -> None:
    feed = parse_listing(
        MNFSR_TENDERS,
        base_url="https://mnfsr.gov.pk/",
        selectors=ListingSelectors(row=MNFSR_ROW, date='.//div[@class="date"]'),
    )
    assert len(feed) == 2
    assert feed.items[1].published_at == datetime(2026, 10, 9, tzinfo=UTC)
    assert feed.items[0].link == "https://mnfsr.gov.pk/TenderDetail/abc123"


def test_a_selector_that_matches_nothing_is_reported_not_silently_empty() -> None:
    """A redesign must surface as a parse failure, not a healthy empty poll."""
    feed = parse_listing(
        FBR_TICKER, base_url="https://www.fbr.gov.pk/", selectors=ListingSelectors(row="//table")
    )
    assert len(feed) == 0
    assert feed.bozo_reason and "matched nothing" in feed.bozo_reason


def test_malformed_html_does_not_raise() -> None:
    feed = parse_listing(
        "<html><body><div class='modern-ticker-content'><span><a href=",
        base_url="https://www.fbr.gov.pk/",
        selectors=ListingSelectors(row=FBR_ROW),
    )
    assert len(feed) == 0


def test_duplicate_links_in_one_page_are_collapsed() -> None:
    doubled = FBR_TICKER.replace("</div></div>", "")
    doubled += """
      <span><a href="https://download1.fbr.gov.pk/Docs/AC-Business.pdf">
        Modification in Anomaly Committee - Business (17.06.2026)</a></span>
      </div></div></body></html>
    """
    feed = parse_listing(
        doubled, base_url="https://www.fbr.gov.pk/", selectors=ListingSelectors(row=FBR_ROW)
    )
    assert len({item.link for item in feed.items}) == len(feed.items)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("issued on 17.06.2026", datetime(2026, 6, 17, tzinfo=UTC)),
        ("dated 17-06-2026", datetime(2026, 6, 17, tzinfo=UTC)),
        ("2026-06-17 circular", datetime(2026, 6, 17, tzinfo=UTC)),
        ("17 June 2026", datetime(2026, 6, 17, tzinfo=UTC)),
        ("June 17, 2026", datetime(2026, 6, 17, tzinfo=UTC)),
        ("Finance Act 2026", None),
        ("", None),
        # Date-shaped but not a date; must not raise or guess.
        ("31.02.2026", None),
    ],
)
def test_date_formats(text: str, expected: datetime | None) -> None:
    assert parse_date(text) == expected
