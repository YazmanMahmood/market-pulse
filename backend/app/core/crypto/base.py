"""Key management interface and the on-disk shape of an encrypted value.

`KeyProvider` is the seam that AWS KMS slides into later: a KmsKeyProvider
would implement wrap/unwrap as KMS API calls and never expose raw key bytes,
while everything above this interface stays unchanged.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SealedBlob:
    """An AES-256-GCM ciphertext plus everything needed to open it again.

    The data-encryption key (DEK) is random per record and stored only in
    wrapped form, so compromising the database without the key-encryption key
    (KEK) yields nothing.
    """

    key_version: str
    wrapped_dek: bytes
    nonce: bytes
    ciphertext: bytes

    def __repr__(self) -> str:
        # Never let ciphertext or wrapped keys reach a log line or traceback.
        return f"SealedBlob(key_version={self.key_version!r}, {len(self.ciphertext)} bytes)"


class KeyProvider(abc.ABC):
    """Wraps and unwraps data-encryption keys.

    Implementations must not expose the key-encryption key itself; only the
    wrap/unwrap operations, so a KMS-backed provider is a drop-in replacement.
    """

    @property
    @abc.abstractmethod
    def active_version(self) -> str:
        """Version identifier new records should be encrypted under."""

    @abc.abstractmethod
    def wrap(self, dek: bytes) -> tuple[str, bytes]:
        """Encrypt a DEK. Returns (key_version, wrapped_dek)."""

    @abc.abstractmethod
    def unwrap(self, key_version: str, wrapped_dek: bytes) -> bytes:
        """Decrypt a DEK that was wrapped under `key_version`."""


class UnknownKeyVersionError(KeyError):
    """Raised when a record references a KEK version that is not configured.

    Almost always means a key was dropped from ENCRYPTION_KEYS after rotation
    while rows encrypted under it still exist.
    """
