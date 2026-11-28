"""Envelope encryption behaviour."""

from __future__ import annotations

import os

import pytest
from cryptography.exceptions import InvalidTag

from app.core.config import parse_key_material
from app.core.crypto import EnvelopeCipher, EnvKeyProvider
from app.core.crypto.base import UnknownKeyVersionError


def _provider(active: str = "v1", versions: tuple[str, ...] = ("v1",)) -> EnvKeyProvider:
    keys = {v: os.urandom(32) for v in versions}
    return EnvKeyProvider(keys, active)


def test_roundtrip_returns_original_plaintext() -> None:
    cipher = EnvelopeCipher(_provider())
    blob = cipher.seal(b"monthly revenue 1,250,000 PKR")
    assert cipher.open(blob) == b"monthly revenue 1,250,000 PKR"


def test_text_roundtrip_handles_urdu() -> None:
    cipher = EnvelopeCipher(_provider())
    original = "آٹے کی قیمت میں اضافہ"
    assert cipher.open_text(cipher.seal_text(original)) == original


def test_each_seal_uses_a_fresh_key_and_nonce() -> None:
    cipher = EnvelopeCipher(_provider())
    first = cipher.seal(b"same plaintext")
    second = cipher.seal(b"same plaintext")
    # Identical input must not produce identical ciphertext, or an observer
    # could tell that two records hold the same value.
    assert first.ciphertext != second.ciphertext
    assert first.nonce != second.nonce
    assert first.wrapped_dek != second.wrapped_dek


def test_tampered_ciphertext_is_rejected() -> None:
    cipher = EnvelopeCipher(_provider())
    blob = cipher.seal(b"revenue figures")
    flipped = bytearray(blob.ciphertext)
    flipped[0] ^= 0x01
    tampered = type(blob)(blob.key_version, blob.wrapped_dek, blob.nonce, bytes(flipped))
    with pytest.raises(InvalidTag):
        cipher.open(tampered)


def test_tampered_wrapped_key_is_rejected() -> None:
    cipher = EnvelopeCipher(_provider())
    blob = cipher.seal(b"revenue figures")
    flipped = bytearray(blob.wrapped_dek)
    flipped[-1] ^= 0x01
    tampered = type(blob)(blob.key_version, bytes(flipped), blob.nonce, blob.ciphertext)
    with pytest.raises(InvalidTag):
        cipher.open(tampered)


def test_aad_binds_ciphertext_to_its_context() -> None:
    """A blob moved to another business must fail, not decrypt."""
    cipher = EnvelopeCipher(_provider())
    blob = cipher.seal(b"secret", aad=b"business:aaa")
    assert cipher.open(blob, aad=b"business:aaa") == b"secret"
    with pytest.raises(InvalidTag):
        cipher.open(blob, aad=b"business:bbb")


def test_key_rotation_keeps_old_records_readable() -> None:
    keys = {"v1": os.urandom(32), "v2": os.urandom(32)}
    old = EnvelopeCipher(EnvKeyProvider(keys, "v1"))
    blob = old.seal(b"written before rotation")

    rotated = EnvelopeCipher(EnvKeyProvider(keys, "v2"))
    assert rotated.open(blob) == b"written before rotation"
    assert rotated.seal(b"new").key_version == "v2"


def test_dropping_a_key_version_raises_a_clear_error() -> None:
    keys = {"v1": os.urandom(32)}
    blob = EnvelopeCipher(EnvKeyProvider(keys, "v1")).seal(b"x")

    survivor = EnvelopeCipher(EnvKeyProvider({"v2": os.urandom(32)}, "v2"))
    with pytest.raises(UnknownKeyVersionError):
        survivor.open(blob)


def test_wrapped_dek_cannot_be_replayed_under_another_version() -> None:
    keys = {"v1": os.urandom(32), "v2": os.urandom(32)}
    provider = EnvKeyProvider(keys, "v1")
    _, wrapped = provider.wrap(os.urandom(32))
    with pytest.raises(InvalidTag):
        provider.unwrap("v2", wrapped)


def test_repr_never_leaks_ciphertext() -> None:
    blob = EnvelopeCipher(_provider()).seal(b"sensitive")
    assert "sensitive" not in repr(blob)
    assert blob.ciphertext.hex() not in repr(blob)


@pytest.mark.parametrize(
    "raw",
    [
        "v1:not-base64!!",
        "v1:" + "c2hvcnQ=",  # decodes to 5 bytes, not 32
        "missing-colon",
    ],
)
def test_bad_key_material_is_rejected(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_key_material(raw)


def test_provider_rejects_active_version_it_does_not_hold() -> None:
    with pytest.raises(ValueError):
        EnvKeyProvider({"v1": os.urandom(32)}, "v9")
