"""Test configuration.

Secrets here are throwaway values for the test process only; the real ones
come from .env and are never committed.
"""

from __future__ import annotations

import base64
import os

# Settings reads the repository's .env so that a developer can run the API
# from backend/ without exporting anything. That file is a *developer's*
# configuration, and the test suite must not inherit it: a local
# DATABASE_URL_OVERRIDE pointing at SQLite silently turns the schema-drift
# test, which has to render PostgreSQL DDL, into a SQLite one that fails on
# CITEXT. Anything that would steer the tests is cleared here, before
# app.core.config is imported.
# Note these are *assigned*, not popped. Settings reads the .env file as well
# as the process environment, and popping only clears the latter -- a key left
# in .env would still reach the tests. An explicit empty value overrides the
# file, which is why DATABASE_URL_OVERRIDE was already written this way.
# Without this the suite calls the real inference endpoint: billable, flaky,
# and silently dependent on whoever's machine it runs on.
for leaked in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "DATABASE_URL_OVERRIDE"):
    os.environ[leaked] = ""
os.environ["LLM_ENABLED"] = "false"

os.environ.setdefault("ENVIRONMENT", "test")
# The shared limiter needs the application database, which most of the suite
# does not have. Its own behaviour is covered directly in
# tests/unit/test_ratelimit.py against a SQLite engine.
os.environ.setdefault("RATE_LIMIT_BACKEND", "memory")
os.environ.setdefault("JWT_SECRET", base64.b64encode(b"t" * 32).decode())
os.environ.setdefault("ENCRYPTION_KEYS", f"v1:{base64.b64encode(b'k' * 32).decode()}")
os.environ.setdefault("ENCRYPTION_ACTIVE_KEY", "v1")
os.environ.setdefault("POSTGRES_HOST", "localhost")
os.environ.setdefault("POSTGRES_USER", "marketpulse")
os.environ.setdefault("POSTGRES_PASSWORD", "marketpulse")
os.environ.setdefault("POSTGRES_DB", "marketpulse_test")

import pytest  # noqa: E402

from app.core.config import get_settings  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """Keep rate-limit state from leaking between tests."""
    from app.core.ratelimit import get_rate_limiter

    limiter = get_rate_limiter()
    limiter.reset()  # type: ignore[attr-defined]
    yield
    limiter.reset()  # type: ignore[attr-defined]


@pytest.fixture
def settings():
    return get_settings()
