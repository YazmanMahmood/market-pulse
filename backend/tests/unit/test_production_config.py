"""Production refuses to boot with development defaults.

Each of these is a one-line mistake on its own and collectively the
difference between a deployment and an incident: a session cookie sent in
clear, a CORS origin that is somebody's laptop, a rate limiter that resets
per worker, a database on the password from .env.example. They are checked
at startup because the alternative is finding out from a logfile.
"""

from __future__ import annotations

import base64

import pytest
from pydantic import ValidationError

from app.core.config import Settings

GOOD_KEY = base64.b64encode(bytes(range(32))).decode()
GOOD_SECRET = base64.b64encode(bytes(range(32, 64))).decode()

SAFE = {
    "environment": "production",
    "postgres_password": "Hv8k2mQp4nR7wXz9",
    "postgres_host": "db",
    "jwt_secret": GOOD_SECRET,
    "encryption_keys": f"v1:{GOOD_KEY}",
    "cookie_secure": True,
    "frontend_origin": "https://app.marketpulse.pk",
    "rate_limit_backend": "database",
    "database_url_override": None,
    "log_level": "INFO",
}


def build(**overrides) -> Settings:
    return Settings(**{**SAFE, **overrides})  # type: ignore[arg-type]


def test_a_correct_production_configuration_boots() -> None:
    settings = build()
    assert settings.environment == "production"
    assert settings.cookie_secure is True


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        # The refresh cookie carries a live session.
        ({"cookie_secure": False}, "COOKIE_SECURE"),
        # CORS runs with credentials, so the origin is a grant of session
        # access to whoever is named.
        ({"frontend_origin": "http://app.marketpulse.pk"}, "https"),
        ({"frontend_origin": "https://localhost:3000"}, "not a production origin"),
        # N workers would enforce N times the limit.
        ({"rate_limit_backend": "memory"}, "RATE_LIMIT_BACKEND"),
        # A local escape hatch that must not survive a deploy.
        (
            {"database_url_override": "sqlite+pysqlite:///var/dev.db"},
            "DATABASE_URL_OVERRIDE",
        ),
        # Straight out of .env.example.
        ({"postgres_password": "CHANGE_ME_DB_PASSWORD"}, "POSTGRES_PASSWORD"),
        ({"postgres_password": "marketpulse"}, "POSTGRES_PASSWORD"),
        # A test fixture that escaped.
        (
            {"encryption_keys": "v1:" + base64.b64encode(b"k" * 32).decode()},
            "repeated byte pattern",
        ),
        # Logs request internals.
        ({"log_level": "DEBUG"}, "LOG_LEVEL"),
    ],
)
def test_unsafe_production_settings_are_refused(overrides, expected) -> None:
    with pytest.raises(ValidationError, match=expected):
        build(**overrides)


def test_every_problem_is_reported_at_once() -> None:
    """One restart per mistake is a bad way to learn a checklist."""
    with pytest.raises(ValidationError) as caught:
        build(
            cookie_secure=False,
            frontend_origin="http://localhost:3000",
            rate_limit_backend="memory",
        )

    message = str(caught.value)
    assert "COOKIE_SECURE" in message
    assert "FRONTEND_ORIGIN" in message
    assert "RATE_LIMIT_BACKEND" in message


@pytest.mark.parametrize("environment", ["development", "test"])
def test_development_and_test_are_left_alone(environment: str) -> None:
    """The checks are about deploying, not about working on a laptop."""
    settings = build(
        environment=environment,
        cookie_secure=False,
        frontend_origin="http://localhost:3000",
        rate_limit_backend="memory",
        log_level="DEBUG",
    )
    assert settings.cookie_secure is False
