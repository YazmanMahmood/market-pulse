"""Price endpoints are scoped to the caller's industry.

The regression these cover: every price route authenticated the caller and
then ignored which business they owned, so the entire stored catalogue went
to every industry. Because everything collected so far is construction
material, a freight company opened "Prices & Costs" to a wall of cement and
sariya and read it, reasonably, as somebody else's dashboard.

Scoping here is a relevance filter rather than a confidentiality boundary --
no tenant's private data is in this table -- but the failure looks identical
from the owner's seat, so it is tested like isolation.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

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
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'prices_scope.db'}")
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


def make_owner(
    session: Session,
    email: str,
    *,
    category_key: str = "construction",
    with_business: bool = True,
) -> None:
    user = User(
        email=email, password_hash=hash_password(PASSWORD), full_name="Owner", is_active=True
    )
    session.add(user)
    session.flush()
    if with_business:
        session.add(
            Business(
                owner_user_id=user.id,
                name="Test Co",
                category_key=category_key,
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
            source_name="Test Source",
            source_url="https://example.test/rates",
            collected_at=datetime.now(UTC),
            movement=PriceMovement.NEW_RECORD,
            content_hash=f"{key}-{price}",
        )
    )
    session.flush()
    return product


def test_an_industry_with_no_price_collectors_sees_no_prices(client, factory):
    """A freight company must not be shown cement.

    Transport has no `price_categories` in the catalog, because nothing
    collects diesel or freight rates yet. The honest result is an empty
    section -- never a fallback to whatever happens to be stored.
    """
    with factory() as session:
        make_owner(session, "freight@example.com", category_key="transport")
        add_price(session, category="cement", name="Cement", price=1400)
        add_price(session, category="steel", name="Saria", unit="per kg", price=270)
        session.commit()

    headers = login(client, "freight@example.com")

    assert client.get("/api/v1/prices", headers=headers).json()["total"] == 0

    overview = client.get("/api/v1/prices/overview", headers=headers).json()
    assert overview["summary"]["products"] == 0
    assert overview["summary"]["observations"] == 0
    assert overview["summary"]["new_record"] == 0
    assert overview["summary"]["last_collected_at"] is None
    assert overview["recently_updated"] == []

    facets = client.get("/api/v1/prices/facets", headers=headers).json()
    assert facets["categories"] == []
    assert facets["brands"] == []
    assert facets["sources"] == []


def test_the_industry_that_owns_the_data_still_sees_it(client, factory):
    """The scoping must not be so eager that it empties the real case too."""
    with factory() as session:
        make_owner(session, "builder@example.com", category_key="construction")
        add_price(session, category="cement", name="Cement", price=1400)
        add_price(session, category="steel", name="Saria", unit="per kg", price=270)
        session.commit()

    headers = login(client, "builder@example.com")

    assert client.get("/api/v1/prices", headers=headers).json()["total"] == 2
    overview = client.get("/api/v1/prices/overview", headers=headers).json()
    assert overview["summary"]["products"] == 2
    assert overview["summary"]["last_collected_at"] is not None
    assert sorted(client.get("/api/v1/prices/facets", headers=headers).json()["categories"]) == [
        "cement",
        "steel",
    ]


def test_a_category_filter_cannot_reach_outside_the_industry(client, factory):
    """Narrowing by hand must narrow, never widen."""
    with factory() as session:
        make_owner(session, "freight2@example.com", category_key="transport")
        add_price(session, category="cement", name="Cement", price=1400)
        session.commit()

    headers = login(client, "freight2@example.com")
    body = client.get("/api/v1/prices", params={"category": "cement"}, headers=headers).json()
    assert body["total"] == 0


def test_comparisons_refuse_a_category_from_another_industry(client, factory):
    with factory() as session:
        make_owner(session, "freight3@example.com", category_key="transport")
        add_price(session, category="cement", name="Cement", brand="Lucky", price=1400)
        add_price(session, category="cement", name="Cement", brand="Bestway", price=1380)
        session.commit()

    headers = login(client, "freight3@example.com")
    assert (
        client.get(
            "/api/v1/prices/compare/brands", params={"category": "cement"}, headers=headers
        ).status_code
        == 404
    )
    assert (
        client.get(
            "/api/v1/prices/compare/cities", params={"category": "cement"}, headers=headers
        ).status_code
        == 404
    )


def test_history_of_a_product_outside_the_industry_is_not_found(client, factory):
    """The same 404 as a missing id: the id is all a caller can guess."""
    with factory() as session:
        make_owner(session, "freight4@example.com", category_key="transport")
        product = add_price(session, category="cement", name="Cement", price=1400)
        session.commit()
        product_id = str(product.id)

    headers = login(client, "freight4@example.com")
    assert client.get(f"/api/v1/prices/{product_id}/history", headers=headers).status_code == 404


def test_an_unmapped_industry_sees_nothing_rather_than_everything(client, factory):
    """`unmapped` means "could not file this", not "matches anything"."""
    with factory() as session:
        make_owner(session, "unmapped@example.com", category_key="unmapped")
        add_price(session, category="cement", name="Cement", price=1400)
        session.commit()

    headers = login(client, "unmapped@example.com")
    assert client.get("/api/v1/prices", headers=headers).json()["total"] == 0


def test_a_caller_with_no_business_gets_404_not_the_market(client, factory):
    with factory() as session:
        make_owner(session, "nobiz@example.com", with_business=False)
        add_price(session, category="cement", name="Cement", price=1400)
        session.commit()

    headers = login(client, "nobiz@example.com")
    assert client.get("/api/v1/prices", headers=headers).status_code == 404
    assert client.get("/api/v1/prices/overview", headers=headers).status_code == 404
    assert client.get("/api/v1/prices/facets", headers=headers).status_code == 404
