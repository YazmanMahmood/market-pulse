"""The price endpoints.

Prices are market-wide rather than per-tenant, so what is checked here is
not isolation but that the API never mixes things that must not be compared,
and that "latest" really means the newest row in an append-only table.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import hash_password
from app.db.base import Base
from app.db.models import *  # noqa: F403 - register every table
from app.db.models.business import Business
from app.db.models.enums import (
    BusinessSize,
    PriceMovement,
    PriceType,
    PriceVerification,
)
from app.db.models.materials import MaterialPrice, MaterialProduct
from app.db.models.user import User
from app.db.session import get_db
from app.main import create_app

PASSWORD = "a-long-enough-password-123"


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'prices_api.db'}")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def client(factory) -> Iterator[TestClient]:
    app = create_app()

    def override() -> Iterator[Session]:
        session = factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[get_db] = override
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def make_owner(session: Session, email: str) -> None:
    user = User(
        email=email, password_hash=hash_password(PASSWORD), full_name="Owner", is_active=True
    )
    session.add(user)
    session.flush()
    session.add(
        Business(
            owner_user_id=user.id,
            name="Builder Co",
            category_key="construction",
            city_key="lahore",
            size=BusinessSize.SMALL,
            onboarding_completed=True,
        )
    )
    session.commit()


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def add_price(
    session: Session,
    *,
    category: str = "cement",
    name: str = "Cement",
    brand: str | None = "Lucky",
    unit: str = "50 kg bag",
    city: str = "lahore",
    price: float = 1400,
    movement: PriceMovement = PriceMovement.NEW_RECORD,
    percent: float | None = None,
    collected: datetime | None = None,
    source_name: str = "Test Source",
) -> MaterialProduct:
    key = f"{category}|{brand}|{name}|{unit}|{city}".lower()
    product = session.query(MaterialProduct).filter_by(identity_key=key).one_or_none()
    if product is None:
        product = MaterialProduct(
            category=category,
            name=name,
            brand=brand,
            unit=unit,
            city=city,
            identity_key=key,
        )
        session.add(product)
        session.flush()

    session.add(
        MaterialPrice(
            product_id=product.id,
            price=price,
            currency="PKR",
            price_type=PriceType.MARKET_RATE,
            verification=PriceVerification.AGGREGATOR,
            source_name=source_name,
            source_url="https://example.test/rates",
            collected_at=collected or datetime.now(UTC),
            movement=movement,
            percent_change=percent,
            content_hash=f"{key}-{price}-{collected}",
        )
    )
    session.commit()
    return product


def test_prices_require_a_session(client) -> None:
    assert client.get("/api/v1/prices").status_code == 401


def test_latest_price_is_the_newest_observation(client, factory) -> None:
    with factory() as session:
        make_owner(session, "a@x.pk")
        now = datetime.now(UTC)
        add_price(session, price=1400, collected=now - timedelta(days=2))
        add_price(
            session,
            price=1550,
            collected=now,
            movement=PriceMovement.INCREASED,
            percent=10.71,
        )

    body = client.get("/api/v1/prices", headers=login(client, "a@x.pk")).json()
    assert body["total"] == 1
    row = body["items"][0]
    assert row["latest"]["price"] == 1550
    assert row["latest"]["movement"] == "increased"
    # Both observations are kept; only the newest is shown as latest.
    assert row["observation_count"] == 2


def test_history_returns_every_observation_oldest_first(client, factory) -> None:
    with factory() as session:
        make_owner(session, "b@x.pk")
        now = datetime.now(UTC)
        product = add_price(session, price=1400, collected=now - timedelta(days=2))
        add_price(session, price=1500, collected=now - timedelta(days=1))
        add_price(session, price=1450, collected=now)
        product_id = str(product.id)

    body = client.get(
        f"/api/v1/prices/{product_id}/history", headers=login(client, "b@x.pk")
    ).json()
    assert [o["price"] for o in body["observations"]] == [1400, 1500, 1450]


def test_filters_narrow_by_city_category_and_brand(client, factory) -> None:
    with factory() as session:
        make_owner(session, "c@x.pk")
        add_price(session, city="lahore", brand="Lucky")
        add_price(session, city="karachi", brand="Lucky")
        add_price(session, city="lahore", brand="Maple Leaf")
        # A different city as well as a different category, so the city
        # filter below is counting only what it is meant to.
        add_price(
            session, category="steel", name="Saria", unit="per kg", brand="Agha", city="multan"
        )

    headers = login(client, "c@x.pk")
    assert client.get("/api/v1/prices", headers=headers).json()["total"] == 4
    assert (
        client.get("/api/v1/prices", params={"city": "lahore"}, headers=headers).json()["total"]
        == 2
    )
    assert (
        client.get("/api/v1/prices", params={"brand": "Lucky"}, headers=headers).json()["total"]
        == 2
    )
    assert (
        client.get("/api/v1/prices", params={"category": "steel"}, headers=headers).json()["total"]
        == 1
    )


def test_overview_counts_movements_and_ranks_movers(client, factory) -> None:
    with factory() as session:
        make_owner(session, "d@x.pk")
        add_price(session, name="Up big", price=200, movement=PriceMovement.INCREASED, percent=25.0)
        add_price(
            session, name="Up small", price=110, movement=PriceMovement.INCREASED, percent=5.0
        )
        add_price(session, name="Down", price=80, movement=PriceMovement.DECREASED, percent=-12.0)
        add_price(session, name="Flat", price=100, movement=PriceMovement.UNCHANGED, percent=0.0)

    body = client.get("/api/v1/prices/overview", headers=login(client, "d@x.pk")).json()
    assert body["summary"]["increased"] == 2
    assert body["summary"]["decreased"] == 1
    assert body["summary"]["unchanged"] == 1
    # Biggest riser first.
    assert body["top_increases"][0]["product"]["name"] == "Up big"
    assert body["top_decreases"][0]["product"]["name"] == "Down"


def test_brand_comparison_never_mixes_units(client, factory) -> None:
    """A per-kg rate beside a per-tonne rate would rank nonsensically."""
    with factory() as session:
        make_owner(session, "e@x.pk")
        add_price(session, category="steel", name="S", brand="A", unit="per kg", price=277)
        add_price(session, category="steel", name="S", brand="B", unit="per kg", price=262)
        add_price(session, category="steel", name="S", brand="C", unit="per tonne", price=262000)

    body = client.get(
        "/api/v1/prices/compare/brands",
        params={"category": "steel", "unit": "per kg"},
        headers=login(client, "e@x.pk"),
    ).json()
    assert body["unit"] == "per kg"
    assert [r["product"]["brand"] for r in body["rows"]] == ["B", "A"]  # cheapest first
    assert all(r["product"]["unit"] == "per kg" for r in body["rows"])


def test_facets_come_from_stored_rows(client, factory) -> None:
    with factory() as session:
        make_owner(session, "f@x.pk")
        add_price(session, city="lahore", brand="Lucky", category="cement")
        add_price(session, city="karachi", brand="Agha", category="steel", unit="per kg")

    body = client.get("/api/v1/prices/facets", headers=login(client, "f@x.pk")).json()
    assert set(body["cities"]) == {"lahore", "karachi"}
    assert set(body["categories"]) == {"cement", "steel"}
    assert set(body["brands"]) == {"Lucky", "Agha"}


def test_unknown_product_history_is_404(client, factory) -> None:
    import uuid

    with factory() as session:
        make_owner(session, "g@x.pk")
    response = client.get(f"/api/v1/prices/{uuid.uuid4()}/history", headers=login(client, "g@x.pk"))
    assert response.status_code == 404
