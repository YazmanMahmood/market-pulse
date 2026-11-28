"""Envelope encryption: AES-256-GCM under a per-record data-encryption key."""

from __future__ import annotations

import os
from functools import lru_cache

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings
from app.core.crypto.base import KeyProvider, SealedBlob
from app.core.crypto.providers import EnvKeyProvider

_DEK_BYTES = 32
_NONCE_BYTES = 12


class EnvelopeCipher:
    """Seals and opens values using a fresh DEK per call.

    `aad` binds a ciphertext to its context (for example the owning business
    id and column name). A row copied into another tenant's record then fails
    to decrypt instead of silently revealing its contents.
    """

    def __init__(self, key_provider: KeyProvider) -> None:
        self._keys = key_provider

    def seal(self, plaintext: bytes, *, aad: bytes | None = None) -> SealedBlob:
        dek = os.urandom(_DEK_BYTES)
        nonce = os.urandom(_NONCE_BYTES)
        ciphertext = AESGCM(dek).encrypt(nonce, plaintext, aad)
        key_version, wrapped_dek = self._keys.wrap(dek)
        return SealedBlob(
            key_version=key_version,
            wrapped_dek=wrapped_dek,
            nonce=nonce,
            ciphertext=ciphertext,
        )

    def open(self, blob: SealedBlob, *, aad: bytes | None = None) -> bytes:
        dek = self._keys.unwrap(blob.key_version, blob.wrapped_dek)
        return AESGCM(dek).decrypt(blob.nonce, blob.ciphertext, aad)

    def seal_text(self, plaintext: str, *, aad: bytes | None = None) -> SealedBlob:
        return self.seal(plaintext.encode("utf-8"), aad=aad)

    def open_text(self, blob: SealedBlob, *, aad: bytes | None = None) -> str:
        return self.open(blob, aad=aad).decode("utf-8")


@lru_cache
def get_cipher() -> EnvelopeCipher:
    settings = get_settings()
    provider = EnvKeyProvider(settings.key_material, settings.encryption_active_key)
    return EnvelopeCipher(provider)
