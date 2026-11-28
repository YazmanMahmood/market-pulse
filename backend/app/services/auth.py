"""Session issuing, rotation and revocation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from fastapi import Response
from sqlalchemy import CursorResult, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import (
    generate_csrf_token,
    generate_refresh_token,
    hash_refresh_token,
)
from app.db.models import RefreshToken

REFRESH_COOKIE = "mp_refresh"
CSRF_COOKIE = "mp_csrf"
CSRF_HEADER = "X-CSRF-Token"

# Scoped to the refresh/logout endpoints so the cookie is not attached to
# every API call, shrinking its exposure.
REFRESH_COOKIE_PATH = "/api/v1/auth"


def issue_refresh_token(
    db: Session,
    user_id: uuid.UUID,
    *,
    user_agent: str | None = None,
    ip_address: str | None = None,
    rotated_from_id: uuid.UUID | None = None,
) -> tuple[str, RefreshToken]:
    settings = get_settings()
    raw = generate_refresh_token()
    record = RefreshToken(
        user_id=user_id,
        token_hash=hash_refresh_token(raw),
        expires_at=datetime.now(UTC) + timedelta(seconds=settings.refresh_token_ttl_seconds),
        user_agent=(user_agent or "")[:300] or None,
        ip_address=ip_address,
        rotated_from_id=rotated_from_id,
    )
    db.add(record)
    db.flush()
    return raw, record


def find_refresh_token(db: Session, raw_token: str) -> RefreshToken | None:
    return db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_token))
    )


def revoke_token(db: Session, token: RefreshToken) -> None:
    if token.revoked_at is None:
        token.revoked_at = datetime.now(UTC)


def revoke_all_for_user(db: Session, user_id: uuid.UUID) -> int:
    """Kill every live session for a user.

    Called on refresh-token reuse: a replayed token means the cookie leaked,
    and the safe response is to end every session rather than guess which
    one is the attacker's.
    """
    result = cast(
        "CursorResult[Any]",
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        ),
    )
    return result.rowcount or 0


def set_session_cookies(response: Response, refresh_token: str) -> str:
    """Attach the refresh cookie and a matching CSRF token.

    Double-submit: the CSRF cookie is readable by script so the SPA can echo
    it in a header; an attacker's cross-site form can send the cookie but
    cannot read it to set the header.
    """
    settings = get_settings()
    csrf = generate_csrf_token()
    domain = settings.cookie_domain or None
    response.set_cookie(
        REFRESH_COOKIE,
        refresh_token,
        httponly=True,
        max_age=settings.refresh_token_ttl_seconds,
        path=REFRESH_COOKIE_PATH,
        secure=settings.cookie_secure,
        samesite="lax",
        domain=domain,
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf,
        httponly=False,
        max_age=settings.refresh_token_ttl_seconds,
        path="/",
        secure=settings.cookie_secure,
        samesite="lax",
        domain=domain,
    )
    return csrf


def clear_session_cookies(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        REFRESH_COOKIE, path=REFRESH_COOKIE_PATH, domain=settings.cookie_domain or None
    )
    response.delete_cookie(CSRF_COOKIE, path="/", domain=settings.cookie_domain or None)
