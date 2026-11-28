"""Print freshly generated secrets for .env. Run: python scripts/gen_secrets.py"""

from __future__ import annotations

import base64
import secrets


def b64_key(n: int = 32) -> str:
    return base64.b64encode(secrets.token_bytes(n)).decode()


if __name__ == "__main__":
    print("# Paste into .env — these are new every run, do not commit them.")
    print(f"POSTGRES_PASSWORD={secrets.token_urlsafe(24)}")
    print(f"JWT_SECRET={b64_key()}")
    print(f"ENCRYPTION_KEYS=v1:{b64_key()}")
    print("ENCRYPTION_ACTIVE_KEY=v1")
