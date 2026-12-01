"""Onboarding endpoints, exercised against a real (SQLite) database.

The integration suite needs Postgres with pgvector and is skipped without it.
The tables onboarding touches use no Postgres-only types, so these run
everywhere and keep the tenant-isolation checks honest on every commit.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.catalog.loader import catalog_version, category_keys
from app.db.base import Base
from app.db.models import ai as ai_models  # noqa: F401
from app.db.models import business as business_models  # noqa: F401
from app.db.models import competitor as competitor_models  # noqa: F401
from app.db.models import social as social_models  # noqa: F401
from app.db.models import user as user_models  # noqa: F401
from app.db.models import watch as watch_models  # noqa: F401
from app.db.session import get_db
from app.main import create_app

# Creating a business now always writes a monitoring configuration -- the
# model's when one is available, the catalog fallback otherwise -- so the
# tables that configuration touches are part of this endpoint's footprint
# and have to exist here.
TABLES = (
    "users",
    "refresh_tokens",
    "businesses",
    "business_regions",
    "business_inputs",
    "audit_log",
    "business_profiles",
    "intelligence_configs",
    "competitors",
    "social_watches",
    # The configuration also seeds the owner-editable watchlist from the
    # competitors and departments it named.
    "watch_topics",
)


@pytest.fixture
def client(tmp_path) -> Iterator[TestClient]:
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[name] for name in TABLES])
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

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

    app = create_app()
    app.dependency_overrides[get_db] = override
    with TestClient(app) as test_client:
        yield test_client
    engine.dispose()


def signup(client: TestClient, email: str) -> str:
    response = client.post(
        "/api/v1/auth/signup", json={"email": email, "password": "correct-horse-battery"}
    )
    assert response.status_code == 201, response.text
    return str(response.json()["access_token"])


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


DRAFT = {
    "name": "Shaheen Builders",
    "category_key": "construction",
    "subcategory_key": "general_contractor",
    "city_key": "lahore",
    "region_keys": ["punjab"],
    "inputs": [],
    "size": "small",
}


def test_catalog_is_public(client: TestClient) -> None:
    response = client.get("/api/v1/catalog")
    assert response.status_code == 200
    body = response.json()
    # Compared against the catalog rather than a frozen list: industries are
    # config, and adding one must not fail this test.
    assert {c["key"] for c in body["categories"]} == category_keys()


def test_catalog_does_not_publish_matching_rules(client: TestClient) -> None:
    # Counts are fine; the phrase lists would hand someone the match rules.
    text = client.get("/api/v1/catalog").text
    assert "keywords_en" not in text
    assert "phrases_en" not in text
    assert "aliases" not in text


def test_create_business_stores_defaults_and_config_version(client: TestClient) -> None:
    token = signup(client, "owner@example.com")
    response = client.post("/api/v1/businesses", json=DRAFT, headers=auth(token))
    assert response.status_code == 201, response.text
    body = response.json()

    assert body["config_version"] == catalog_version()
    assert body["onboarding_completed"] is True
    # An empty input list falls back to the category defaults.
    assert {i["key"] for i in body["inputs"]} == {"cement", "steel_rebar", "bricks", "sand_gravel"}
    # The home city is always a covered region.
    assert set(body["region_keys"]) == {"punjab", "lahore"}


def test_explicit_inputs_replace_the_defaults(client: TestClient) -> None:
    token = signup(client, "owner@example.com")
    draft = {**DRAFT, "inputs": [{"key": "cement", "label": "Cement", "is_custom": False}]}
    body = client.post("/api/v1/businesses", json=draft, headers=auth(token)).json()
    assert [i["key"] for i in body["inputs"]] == ["cement"]


def test_custom_inputs_are_accepted_and_flagged(client: TestClient) -> None:
    token = signup(client, "owner@example.com")
    draft = {
        **DRAFT,
        "inputs": [{"key": "custom_fittings", "label": "Imported fittings", "is_custom": True}],
    }
    body = client.post("/api/v1/businesses", json=draft, headers=auth(token)).json()
    assert body["inputs"] == [
        {"key": "custom_fittings", "label": "Imported fittings", "is_custom": True}
    ]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("category_key", "crypto_mining"),
        ("city_key", "atlantis"),
        ("subcategory_key", "not_a_real_type"),
    ],
)
def test_unknown_catalog_keys_are_rejected(client: TestClient, field: str, value: str) -> None:
    token = signup(client, "owner@example.com")
    response = client.post("/api/v1/businesses", json={**DRAFT, field: value}, headers=auth(token))
    assert response.status_code == 422
    assert field in response.json()["error"]["message"]


def test_input_from_another_category_is_rejected(client: TestClient) -> None:
    token = signup(client, "owner@example.com")
    draft = {**DRAFT, "inputs": [{"key": "diesel", "label": "Diesel", "is_custom": False}]}
    response = client.post("/api/v1/businesses", json=draft, headers=auth(token))
    assert response.status_code == 422


def test_second_business_for_one_account_is_rejected(client: TestClient) -> None:
    token = signup(client, "owner@example.com")
    client.post("/api/v1/businesses", json=DRAFT, headers=auth(token))
    again = client.post("/api/v1/businesses", json=DRAFT, headers=auth(token))
    assert again.status_code == 409


def test_onboarding_requires_authentication(client: TestClient) -> None:
    assert client.post("/api/v1/businesses", json=DRAFT).status_code == 401
    assert client.get("/api/v1/businesses/me").status_code == 401


def test_update_changes_only_supplied_fields(client: TestClient) -> None:
    token = signup(client, "owner@example.com")
    client.post("/api/v1/businesses", json=DRAFT, headers=auth(token))
    response = client.patch("/api/v1/businesses/me", json={"size": "medium"}, headers=auth(token))
    assert response.status_code == 200
    body = response.json()
    assert body["size"] == "medium"
    assert body["name"] == "Shaheen Builders"


# --- Tenant isolation -------------------------------------------------------


def test_one_owner_cannot_read_another_businesses(client: TestClient) -> None:
    first = signup(client, "first@example.com")
    client.post("/api/v1/businesses", json=DRAFT, headers=auth(first))

    second = signup(client, "second@example.com")
    response = client.get("/api/v1/businesses/me", headers=auth(second))
    # Not the first owner's business, and not a leak of its existence.
    assert response.status_code == 404


def test_one_owner_cannot_edit_another_businesses(client: TestClient) -> None:
    first = signup(client, "first@example.com")
    client.post("/api/v1/businesses", json=DRAFT, headers=auth(first))

    second = signup(client, "second@example.com")
    response = client.patch(
        "/api/v1/businesses/me", json={"name": "Hijacked"}, headers=auth(second)
    )
    assert response.status_code == 404

    unchanged = client.get("/api/v1/businesses/me", headers=auth(first)).json()
    assert unchanged["name"] == "Shaheen Builders"


def test_each_owner_sees_only_their_own_business(client: TestClient) -> None:
    first = signup(client, "first@example.com")
    client.post("/api/v1/businesses", json=DRAFT, headers=auth(first))

    second = signup(client, "second@example.com")
    other = {**DRAFT, "name": "Quetta Fuels", "category_key": "fuel", "city_key": "quetta"}
    other["subcategory_key"] = "petrol_pump"
    other["region_keys"] = []
    client.post("/api/v1/businesses", json=other, headers=auth(second))

    assert client.get("/api/v1/businesses/me", headers=auth(first)).json()["name"] == (
        "Shaheen Builders"
    )
    assert client.get("/api/v1/businesses/me", headers=auth(second)).json()["name"] == (
        "Quetta Fuels"
    )
