"""The log redaction backstop."""

from __future__ import annotations

import logging

import pytest

from app.core.logging import RedactionFilter


@pytest.mark.parametrize(
    "message",
    [
        "login attempt password=hunter2sekret",
        "header Authorization: Bearer abc.def.ghi",
        "api_key: sk-live-0123456789",
        "token = 9f8e7d6c5b4a",
        'payload {"secret": "do-not-print"}',
    ],
)
def test_secrets_are_scrubbed(message: str) -> None:
    scrubbed = RedactionFilter.scrub(message)
    assert "[redacted]" in scrubbed
    for leaked in (
        "hunter2sekret",
        "abc.def.ghi",
        "sk-live-0123456789",
        "9f8e7d6c5b4a",
        "do-not-print",
    ):
        assert leaked not in scrubbed


def test_jwt_shaped_values_are_scrubbed() -> None:
    jwt_like = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl"
    assert jwt_like not in RedactionFilter.scrub(f"issued {jwt_like} to user")


def test_ordinary_messages_pass_through_unchanged() -> None:
    message = "fetched 30 articles from dawn in 1.2s"
    assert RedactionFilter.scrub(message) == message


def test_filter_scrubs_record_args() -> None:
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="auth %s",
        args=("password=hunter2sekret",),
        exc_info=None,
    )
    RedactionFilter().filter(record)
    assert "hunter2sekret" not in record.getMessage()
