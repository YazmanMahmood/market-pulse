"""Environment-backed key provider. Replace with KMS by swapping this class."""

from __future__ import annotations

import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.crypto.base import KeyProvider, UnknownKeyVersionError

_WRAP_NONCE_BYTES = 12


class EnvKeyProvider(KeyProvider):
    """Holds KEKs in process memory, sourced from environment configuration.

    Multiple versions are supported so a key can be rotated without a
    migration: new records use the active version, old records keep naming the
    version they were sealed under.
    """

    def __init__(self, keys: dict[str, bytes], active_version: str) -> None:
        if not keys:
            raise ValueError("at least one key-encryption key is required")
        if active_version not in keys:
            raise ValueError(
                f"active key version {active_version!r} is not present in the configured keys"
            )
        self._keys = dict(keys)
        self._active_version = active_version

    @property
    def active_version(self) -> str:
        return self._active_version

    def wrap(self, dek: bytes) -> tuple[str, bytes]:
        kek = self._keys[self._active_version]
        nonce = os.urandom(_WRAP_NONCE_BYTES)
        # The version is authenticated so a wrapped DEK cannot be replayed
        # under a different key version.
        sealed = AESGCM(kek).encrypt(nonce, dek, self._active_version.encode())
        return self._active_version, nonce + sealed

    def unwrap(self, key_version: str, wrapped_dek: bytes) -> bytes:
        try:
            kek = self._keys[key_version]
        except KeyError as exc:
            raise UnknownKeyVersionError(
                f"no key configured for version {key_version!r}; "
                "it must stay in ENCRYPTION_KEYS while rows reference it"
            ) from exc
        nonce, sealed = wrapped_dek[:_WRAP_NONCE_BYTES], wrapped_dek[_WRAP_NONCE_BYTES:]
        return AESGCM(kek).decrypt(nonce, sealed, key_version.encode())
