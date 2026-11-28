"""Password hashing, access tokens, refresh tokens, CSRF."""

from __future__ import annotations

import time
import uuid

import pytest

from app.core import security
from app.core.security import (
    TokenError,
    create_access_token,
    csrf_tokens_match,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)


def test_password_hash_is_argon2id_and_salted() -> None:
    first = hash_password("correct horse battery staple")
    second = hash_password("correct horse battery staple")
    assert first.startswith("$argon2id$")
    # Distinct salts, so identical passwords do not produce identical hashes.
    assert first != second


def test_password_verification_round_trip() -> None:
    stored = hash_password("correct horse battery staple")
    assert verify_password("correct horse battery staple", stored)
    assert not verify_password("Correct horse battery staple", stored)
    assert not verify_password("", stored)


def test_verify_password_rejects_a_corrupt_hash_instead_of_raising() -> None:
    assert not verify_password("anything", "not-a-hash")


def test_access_token_round_trip_carries_subject() -> None:
    user_id = uuid.uuid4()
    payload = decode_access_token(create_access_token(user_id))
    assert payload["sub"] == str(user_id)
    assert payload["typ"] == "access"


def test_access_token_can_carry_a_business_claim() -> None:
    business_id = uuid.uuid4()
    payload = decode_access_token(create_access_token(uuid.uuid4(), business_id=business_id))
    assert payload["biz"] == str(business_id)


def test_tampered_token_is_rejected() -> None:
    token = create_access_token(uuid.uuid4())
    head, body, sig = token.split(".")
    forged = f"{head}.{body}.{'A' * len(sig)}"
    with pytest.raises(TokenError):
        decode_access_token(forged)


def test_token_signed_with_another_secret_is_rejected() -> None:
    import jwt

    forged = jwt.encode(
        {"sub": str(uuid.uuid4()), "typ": "access", "exp": int(time.time()) + 600},
        "a-different-secret-" + "x" * 32,
        algorithm="HS256",
    )
    with pytest.raises(TokenError):
        decode_access_token(forged)


def test_expired_token_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = security.get_settings()
    monkeypatch.setattr(settings, "access_token_ttl_seconds", -1)
    with pytest.raises(TokenError):
        decode_access_token(create_access_token(uuid.uuid4()))


def test_unsigned_token_is_rejected() -> None:
    """The `none` algorithm must never be accepted."""
    import jwt

    forged = jwt.encode(
        {"sub": str(uuid.uuid4()), "typ": "access", "exp": int(time.time()) + 600},
        key="",
        algorithm="none",
    )
    with pytest.raises(TokenError):
        decode_access_token(forged)


def test_refresh_tokens_are_unique_and_opaque() -> None:
    tokens = {generate_refresh_token() for _ in range(200)}
    assert len(tokens) == 200
    assert all("." not in t for t in tokens)  # not a JWT


def test_refresh_token_is_stored_as_a_digest() -> None:
    raw = generate_refresh_token()
    digest = hash_refresh_token(raw)
    assert len(digest) == 64
    assert raw not in digest
    assert hash_refresh_token(raw) == digest


@pytest.mark.parametrize(
    ("cookie", "header", "expected"),
    [
        ("abc", "abc", True),
        ("abc", "abd", False),
        ("abc", None, False),
        (None, "abc", False),
        (None, None, False),
        ("", "", False),
    ],
)
def test_csrf_double_submit(cookie: str | None, header: str | None, expected: bool) -> None:
    assert csrf_tokens_match(cookie, header) is expected
