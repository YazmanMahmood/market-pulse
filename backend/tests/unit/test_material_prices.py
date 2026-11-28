"""Price comparison: the rules that make a percentage mean something.

These run against a throwaway SQLite file and touch no network. What is
pinned here is the comparison contract, because that is the part a wrong
answer in is invisible: a bad percentage looks exactly like a good one.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.models import *  # noqa: F403 - register every table
from app.db.models.enums import PriceMovement, PriceType, PriceVerification
from app.db.models.materials import MaterialPrice, MaterialProduct
from app.ingest.prices.base import PriceObservation
from app.ingest.prices.normalise import (
    content_hash,
    identity_key,
    parse_price,
    parse_published,
    split_unit_and_city,
)
from app.ingest.prices.store import StoreStats, store_observation


@pytest.fixture
def session(tmp_path):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'prices.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as active:
        yield active


def observation(price: float, *, published: str | None = "1 Oct 2026", **kw) -> PriceObservation:
    base = {
        "category": "cement",
        "name": "Cement",
        "brand": "Lucky",
        "specification": "OPC",
        "unit": "50 kg bag",
        "city": "lahore",
        "price": price,
        "source_name": "Test Source",
        "source_url": "https://example.test/rates",
        "price_type": PriceType.MARKET_RATE,
        "verification": PriceVerification.AGGREGATOR,
        "published_text": published,
    }
    base.update(kw)
    return PriceObservation(**base)


# --------------------------------------------------------------------------
# Movement
# --------------------------------------------------------------------------


def test_first_observation_is_a_new_record(session) -> None:
    stats = StoreStats()
    row = store_observation(session, observation(1400), stats)
    assert row is not None
    assert row.movement is PriceMovement.NEW_RECORD
    assert row.previous_price is None
    assert row.percent_change is None
    assert stats.new_record == 1


def test_a_higher_price_is_an_increase_with_the_exact_percentage(session) -> None:
    stats = StoreStats()
    store_observation(session, observation(1400, published="1 Oct 2026"), stats)
    row = store_observation(session, observation(1540, published="1 Nov 2026"), stats)

    assert row is not None
    assert row.movement is PriceMovement.INCREASED
    assert float(row.previous_price) == 1400
    assert float(row.price_difference) == 140
    # ((1540 - 1400) / 1400) * 100
    assert float(row.percent_change) == pytest.approx(10.0)
    assert row.previous_observed_at is not None


def test_a_lower_price_is_a_decrease_with_a_negative_percentage(session) -> None:
    stats = StoreStats()
    store_observation(session, observation(1600, published="1 Oct 2026"), stats)
    row = store_observation(session, observation(1200, published="1 Nov 2026"), stats)

    assert row is not None
    assert row.movement is PriceMovement.DECREASED
    assert float(row.price_difference) == -400
    assert float(row.percent_change) == pytest.approx(-25.0)


def test_same_price_under_a_new_checked_date_is_unchanged(session) -> None:
    """A restated price is a real observation, and its movement is zero."""
    stats = StoreStats()
    store_observation(session, observation(1400, published="1 Oct 2026"), stats)
    row = store_observation(session, observation(1400, published="1 Nov 2026"), stats)

    assert row is not None
    assert row.movement is PriceMovement.UNCHANGED
    assert float(row.percent_change) == 0.0
    assert float(row.price_difference) == 0.0


def test_rereading_an_unchanged_page_stores_nothing(session) -> None:
    """The anti-duplication rule: same figure, same date, same source."""
    stats = StoreStats()
    store_observation(session, observation(1400), stats)
    again = store_observation(session, observation(1400), stats)

    assert again is None
    assert stats.duplicate == 1
    assert session.scalar(select(MaterialPrice).where(MaterialPrice.price == 1400)) is not None
    assert len(list(session.execute(select(MaterialPrice)).scalars())) == 1


def test_history_is_never_overwritten(session) -> None:
    stats = StoreStats()
    for price, when in [(1400, "1 Oct 2026"), (1500, "1 Nov 2026"), (1450, "1 Dec 2026")]:
        store_observation(session, observation(price, published=when), stats)

    rows = list(
        session.execute(select(MaterialPrice).order_by(MaterialPrice.collected_at)).scalars()
    )
    assert [float(r.price) for r in rows] == [1400, 1500, 1450]
    assert [r.movement for r in rows] == [
        PriceMovement.NEW_RECORD,
        PriceMovement.INCREASED,
        PriceMovement.DECREASED,
    ]


# --------------------------------------------------------------------------
# Identity: what must NOT be compared
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "differing",
    [
        {"unit": "per tonne"},
        {"brand": "Maple Leaf"},
        {"city": "karachi"},
        {"specification": "SRC"},
        {"category": "steel"},
    ],
)
def test_a_different_dimension_is_a_different_product(session, differing) -> None:
    """Diffing across any of these would produce a meaningless percentage."""
    stats = StoreStats()
    store_observation(session, observation(1400), stats)
    row = store_observation(session, observation(9999, **differing), stats)

    assert row is not None
    assert row.movement is PriceMovement.NEW_RECORD, differing
    assert row.previous_price is None
    assert len(list(session.execute(select(MaterialProduct)).scalars())) == 2


def test_identity_key_ignores_case_and_punctuation_but_not_meaning() -> None:
    a = identity_key(
        category="cement",
        name="Cement, OPC",
        brand="Lucky",
        specification=None,
        unit="50 kg bag",
        city="Lahore",
    )
    b = identity_key(
        category="cement",
        name="cement opc",
        brand="LUCKY",
        specification=None,
        unit="50  kg   bag",
        city="lahore",
    )
    assert a == b

    different_unit = identity_key(
        category="cement",
        name="Cement, OPC",
        brand="Lucky",
        specification=None,
        unit="per tonne",
        city="Lahore",
    )
    assert a != different_unit


def test_a_zero_or_negative_price_is_rejected(session) -> None:
    stats = StoreStats()
    assert store_observation(session, observation(0), stats) is None
    assert stats.rejected == 1


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "value", "low", "high"),
    [
        ("Rs 1,450", 1450.0, None, None),
        ("PKR 262", 262.0, None, None),
        # En dash, the form these pages actually use.
        ("Rs 202,000–222,000", 212000.0, 202000.0, 222000.0),
        ("1,350 to 1,600", 1475.0, 1350.0, 1600.0),
        ("Rs 45–55", 50.0, 45.0, 55.0),
        # A glued-on unit must not be read as part of the figure.
        ("Rs. 25,000 / day", 25000.0, None, None),
        ("Rs 1,906 per litre", 1906.0, None, None),
    ],
)
def test_price_parsing(raw: str, value: float, low: float | None, high: float | None) -> None:
    parsed = parse_price(raw)
    assert parsed is not None
    assert parsed.value == pytest.approx(value)
    assert parsed.low == (pytest.approx(low) if low is not None else None)
    assert parsed.high == (pytest.approx(high) if high is not None else None)


@pytest.mark.parametrize("raw", ["", "n/a", "ask for price", "-"])
def test_unparseable_prices_return_none_rather_than_zero(raw: str) -> None:
    assert parse_price(raw) is None


def test_a_reversed_range_is_ordered() -> None:
    parsed = parse_price("Rs 1,600–1,350")
    assert parsed is not None
    assert (parsed.low, parsed.high) == (1350.0, 1600.0)


def test_month_only_dates_do_not_become_a_day() -> None:
    """ "Oct 2026" is not 1 October: the publisher did not say a day."""
    parsed_date, text = parse_published("Oct 2026")
    assert parsed_date is None
    assert text == "Oct 2026"

    full_date, full_text = parse_published("29 Oct 2026")
    assert full_date == date(2026, 10, 29)
    assert full_text == "29 Oct 2026"


def test_city_is_lifted_out_of_the_unit() -> None:
    assert split_unit_and_city("per 1,000 (Islamabad)") == ("per 1,000", "islamabad")
    assert split_unit_and_city("per 1,000 (national)") == ("per 1,000", "national")
    # A parenthetical that is not a city stays part of the unit.
    assert split_unit_and_city("a sq ft (5 mm)") == ("a sq ft (5 mm)", "national")


def test_content_hash_changes_with_the_figure_and_the_checked_date() -> None:
    base = {
        "identity": "cement|lucky|cement|opc|50 kg bag|lahore",
        "price": 1400.0,
        "low": None,
        "high": None,
        "source_url": "https://example.test/rates",
        "published_text": "Oct 2026",
    }
    same = content_hash(**base)
    assert content_hash(**base) == same
    assert content_hash(**{**base, "price": 1401.0}) != same
    assert content_hash(**{**base, "published_text": "Nov 2026"}) != same
    assert content_hash(**{**base, "high": 1500.0}) != same
