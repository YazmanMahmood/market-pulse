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


def claim_refresh_token(db: Session, token: RefreshToken) -> bool:
    """Atomically take ownership of a token for rotation.

    Read-then-write is wrong here, and the window is not theoretical: a web
    app that fires two API calls on page load sends two refreshes with the
    same cookie, and a browser retrying a dropped response sends the same
    thing. If both read `revoked_at IS NULL` in Python and both then rotate,
    the account ends up with two live refresh chains from one cookie -- which
    is precisely the state reuse detection exists to make impossible, and it
    is reached without an attacker.

    So the revocation is the claim, expressed as one conditional UPDATE. Under
    READ COMMITTED the second transaction blocks on the first's row lock, then
    re-evaluates `revoked_at IS NULL` against the committed row and matches
    nothing. Exactly one caller gets `True`; the loser is told no and the
    endpoint decides what that means.

    The ORM copy is refreshed afterwards so `token.revoked_at` is not stale
    for whatever the caller does next.
    """
    now = datetime.now(UTC)
    result = cast(
        "CursorResult[Any]",
        db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.id == token.id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        ),
    )
    won = bool(result.rowcount)
    # Drop the identity-map copy so the next read sees the committed row --
    # ours when we won, the winner's when we lost.
    db.expire(token, ["revoked_at"])
    return won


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
