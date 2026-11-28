"""Creating a business generates its intelligence configuration.

The regression: only the assistant path called `generate_config`. A business
created through the four-step form -- which includes every account that
tried the assistant, hit an error and used the form instead -- got catalog
keys and nothing else. No configuration means no search terms, no watched
commodities, no competitors and no social watches, so the monitoring the
onboarding described never ran, and the dashboard gave no hint why.

What is checked here is the integration point rather than the model: that
the endpoint asks for a configuration for the business it just created, and
that a model being unreachable degrades to a working business instead of a
failed signup.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1 import businesses as businesses_api
from app.core.security import hash_password
from app.db.base import Base
from app.db.models import *  # noqa: F403 - register every table
from app.db.models.business import Business
from app.db.models.user import User
from app.db.session import get_db
from app.intelligence.config import ConfigUnavailableError
from app.main import create_app

PASSWORD = "a-long-enough-password-123"

PAYLOAD = {
    "name": "Indus Freight",
    "category_key": "transport",
    "city_key": "lahore",
    "region_keys": ["punjab"],
    "size": "small",
    "description": "Long-haul freight between Karachi and Lahore.",
}


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'biz_config.db'}")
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


def make_user(session: Session, email: str) -> None:
    session.add(
        User(
            email=email,
            password_hash=hash_password(PASSWORD),
            full_name="Owner",
            is_active=True,
        )
    )
    session.commit()


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_creating_a_business_asks_for_its_configuration(client, factory, monkeypatch):
    """And asks for it for *that* business, not a default one."""
    seen: list[tuple[str, str]] = []

    def fake_generate(session, business, **kwargs):
        seen.append((business.name, business.category_key))
        raise ConfigUnavailableError("no model in tests")

    monkeypatch.setattr(businesses_api, "generate_config", fake_generate)

    with factory() as session:
        make_user(session, "freight@example.com")

    response = client.post(
        "/api/v1/businesses", json=PAYLOAD, headers=login(client, "freight@example.com")
    )
    assert response.status_code == 201, response.text
    assert seen == [("Indus Freight", "transport")]


def test_an_unreachable_model_still_leaves_a_working_business(client, factory, monkeypatch):
    """A signup must not fail because the configuration could not be built."""

    def fake_generate(session, business, **kwargs):
        raise ConfigUnavailableError("no model in tests")

    monkeypatch.setattr(businesses_api, "generate_config", fake_generate)

    with factory() as session:
        make_user(session, "freight2@example.com")

    headers = login(client, "freight2@example.com")
    created = client.post("/api/v1/businesses", json=PAYLOAD, headers=headers)
    assert created.status_code == 201, created.text

    # The business is readable afterwards, with its own catalog keys.
    mine = client.get("/api/v1/businesses/me", headers=headers).json()
    assert mine["category_key"] == "transport"
    assert mine["city_key"] == "lahore"

    with factory() as session:
        stored = session.scalars(select(Business)).all()
        assert len(stored) == 1
        assert stored[0].category_key == "transport"


def test_an_unexpected_failure_is_not_swallowed(client, factory, monkeypatch):
    """Only `ConfigUnavailableError` is a degradation.

    Anything else is a bug, and burying it would leave the same silent
    half-configured business this change exists to prevent.
    """

    def fake_generate(session, business, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(businesses_api, "generate_config", fake_generate)

    with factory() as session:
        make_user(session, "freight3@example.com")

    with pytest.raises(RuntimeError):
        client.post(
            "/api/v1/businesses", json=PAYLOAD, headers=login(client, "freight3@example.com")
        )
