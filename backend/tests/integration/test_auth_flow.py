"""End-to-end auth: signup, login, rotation, reuse detection, logout."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AuditLog, RefreshToken, User
from app.services.auth import CSRF_COOKIE, CSRF_HEADER, REFRESH_COOKIE

pytestmark = pytest.mark.needs_db

PASSWORD = "a-sufficiently-long-password"


def _signup(client: TestClient, email: str = "owner@example.com") -> dict:
    response = client.post(
        "/api/v1/auth/signup",
        json={"email": email, "password": PASSWORD, "full_name": "Test Owner"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _csrf_headers(client: TestClient) -> dict[str, str]:
    return {CSRF_HEADER: client.cookies[CSRF_COOKIE]}


def _as_text(body: dict) -> str:
    return json.dumps(body)


def test_signup_returns_access_token_and_sets_cookies(client: TestClient) -> None:
    body = _signup(client)

    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["user"]["email"] == "owner@example.com"
    # The refresh token belongs in a cookie, never in the response body.
    assert "refresh_token" not in body
    assert REFRESH_COOKIE in client.cookies
    assert CSRF_COOKIE in client.cookies


def test_password_hash_is_never_returned(client: TestClient) -> None:
    body = _signup(client)
    assert "password" not in _as_text(body)


def test_password_is_stored_as_argon2id(client: TestClient, db: Session) -> None:
    _signup(client)
    user = db.scalar(select(User).where(User.email == "owner@example.com"))
    assert user is not None
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash


def test_duplicate_email_is_rejected(client: TestClient) -> None:
    _signup(client)
    response = client.post(
        "/api/v1/auth/signup", json={"email": "owner@example.com", "password": PASSWORD}
    )
    assert response.status_code == 409


def test_email_uniqueness_ignores_case(client: TestClient) -> None:
    _signup(client, "Owner@Example.com")
    response = client.post(
        "/api/v1/auth/signup", json={"email": "owner@example.com", "password": PASSWORD}
    )
    assert response.status_code == 409


def test_short_password_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/signup", json={"email": "new@example.com", "password": "short"}
    )
    assert response.status_code == 422


def test_login_succeeds_with_correct_credentials(client: TestClient) -> None:
    _signup(client)
    response = client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["access_token"]


def test_login_fails_with_wrong_password(client: TestClient) -> None:
    _signup(client)
    response = client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": "wrong-password-x"}
    )
    assert response.status_code == 401


def test_login_error_does_not_reveal_whether_the_account_exists(client: TestClient) -> None:
    _signup(client)
    known = client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": "wrong-password-x"}
    )
    unknown = client.post(
        "/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong-password-x"}
    )
    assert known.status_code == unknown.status_code == 401
    assert known.json() == unknown.json()


def test_me_returns_the_authenticated_user(client: TestClient) -> None:
    token = _signup(client)["access_token"]
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["email"] == "owner@example.com"


def test_refresh_rotates_the_token(client: TestClient, db: Session) -> None:
    _signup(client)
    original_cookie = client.cookies[REFRESH_COOKIE]

    response = client.post("/api/v1/auth/refresh", headers=_csrf_headers(client))
    assert response.status_code == 200
    assert response.json()["access_token"]
    assert client.cookies[REFRESH_COOKIE] != original_cookie

    # One revoked, one live.
    live = db.scalar(
        select(func.count()).select_from(RefreshToken).where(RefreshToken.revoked_at.is_(None))
    )
    assert live == 1


def test_refresh_without_csrf_header_is_rejected(client: TestClient) -> None:
    _signup(client)
    response = client.post("/api/v1/auth/refresh")
    assert response.status_code == 401


def test_refresh_with_mismatched_csrf_header_is_rejected(client: TestClient) -> None:
    _signup(client)
    response = client.post("/api/v1/auth/refresh", headers={CSRF_HEADER: "not-the-cookie-value"})
    assert response.status_code == 401


def test_replaying_a_rotated_token_revokes_every_session(client: TestClient, db: Session) -> None:
    _signup(client)
    stolen = client.cookies[REFRESH_COOKIE]
    csrf = client.cookies[CSRF_COOKIE]

    assert client.post("/api/v1/auth/refresh", headers=_csrf_headers(client)).status_code == 200

    # The attacker replays the cookie they captured before rotation.
    client.cookies.set(REFRESH_COOKIE, stolen, path="/api/v1/auth")
    replay = client.post("/api/v1/auth/refresh", headers={CSRF_HEADER: csrf})
    assert replay.status_code == 401

    live = db.scalar(
        select(func.count()).select_from(RefreshToken).where(RefreshToken.revoked_at.is_(None))
    )
    assert live == 0

    reuse_logged = db.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.action == "token_reuse_detected")
    )
    assert reuse_logged == 1


def test_logout_revokes_the_session(client: TestClient, db: Session) -> None:
    _signup(client)
    response = client.post("/api/v1/auth/logout", headers=_csrf_headers(client))
    assert response.status_code == 200

    live = db.scalar(
        select(func.count()).select_from(RefreshToken).where(RefreshToken.revoked_at.is_(None))
    )
    assert live == 0


def test_logins_and_failures_are_audited(client: TestClient, db: Session) -> None:
    _signup(client)
    client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD})
    client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": "wrong-password-x"}
    )

    actions = set(db.scalars(select(AuditLog.action)).all())
    assert {"signup", "login_success", "login_failure"} <= actions


def test_audit_log_never_stores_the_password(client: TestClient, db: Session) -> None:
    _signup(client)
    client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": "wrong-password-x"}
    )
    for entry in db.scalars(select(AuditLog)).all():
        assert PASSWORD not in str(entry.meta)
        assert "wrong-password-x" not in str(entry.meta)


def test_auth_endpoints_are_rate_limited(client: TestClient) -> None:
    """The configured budget is 10 per 60s; the eleventh attempt is refused."""
    codes = [
        client.post(
            "/api/v1/auth/login", json={"email": "nobody@example.com", "password": "bad-password-x"}
        ).status_code
        for _ in range(12)
    ]
    assert 429 in codes
    assert codes.index(429) >= 10
