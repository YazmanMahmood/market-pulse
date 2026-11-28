"""The application assembles, and its middleware does what it claims.

No database involved: the engine is created lazily, so everything here
exercises routing, CORS and the security headers only.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_health_endpoint_responds() -> None:
    with _client() as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_expected_auth_routes_are_registered() -> None:
    # Read the OpenAPI schema rather than app.routes: recent FastAPI wraps
    # included routers in objects that carry no .path.
    paths = set(create_app().openapi()["paths"])
    assert {
        "/api/v1/auth/signup",
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/auth/logout",
        "/api/v1/auth/me",
    } <= paths


def test_security_headers_are_present() -> None:
    with _client() as client:
        headers = client.get("/health").headers
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Content-Security-Policy"] == "default-src 'none'"


def test_cors_allows_the_frontend_origin_only() -> None:
    settings = get_settings()
    with _client() as client:
        allowed = client.options(
            "/api/v1/auth/login",
            headers={
                "Origin": settings.frontend_origin,
                "Access-Control-Request-Method": "POST",
            },
        )
        denied = client.options(
            "/api/v1/auth/login",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "POST",
            },
        )

    assert allowed.headers.get("access-control-allow-origin") == settings.frontend_origin
    assert allowed.headers.get("access-control-allow-credentials") == "true"
    # A rejected preflight must not echo the origin back.
    assert denied.headers.get("access-control-allow-origin") != "https://evil.example"


def test_unauthenticated_request_to_me_is_rejected() -> None:
    with _client() as client:
        response = client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_error_responses_use_the_shared_envelope() -> None:
    with _client() as client:
        response = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer nonsense"})
    body = response.json()
    assert response.status_code == 401
    assert set(body["error"]) == {"code", "message"}
    # The underlying JWT library message must not reach the client.
    assert "Signature" not in body["error"]["message"]


def test_validation_errors_name_the_field_in_the_shared_envelope() -> None:
    with _client() as client:
        response = client.post(
            "/api/v1/auth/login", json={"email": "not-an-email", "password": "whatever"}
        )
    body = response.json()
    assert response.status_code == 422
    assert set(body["error"]) == {"code", "message"}
    assert body["error"]["code"] == "validation_error"
    # Specific enough to act on: it says which field and why.
    assert "email" in body["error"]["message"]


def test_validation_errors_never_echo_the_rejected_password() -> None:
    secret = "tooshort"
    with _client() as client:
        response = client.post(
            "/api/v1/auth/signup", json={"email": "someone@example.com", "password": secret}
        )
    assert response.status_code == 422
    assert secret not in response.text
