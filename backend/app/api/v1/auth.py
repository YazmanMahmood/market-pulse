"""Signup, login, refresh, logout."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.deps import CurrentUser, DbDep, RateLimit, client_ip
from app.core.errors import AuthError, ConflictError
from app.core.security import (
    create_access_token,
    csrf_tokens_match,
    hash_password,
    password_needs_rehash,
    verify_password,
)
from app.db.models import RefreshToken, User
from app.db.models.enums import AuditAction
from app.schemas.auth import LoginRequest, SignupRequest, TokenResponse, UserResponse
from app.schemas.common import MessageResponse
from app.services import audit
from app.services.auth import (
    CSRF_COOKIE,
    CSRF_HEADER,
    REFRESH_COOKIE,
    claim_refresh_token,
    clear_session_cookies,
    find_refresh_token,
    issue_refresh_token,
    revoke_all_for_user,
    revoke_token,
    set_session_cookies,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

AuthRateLimit = Depends(RateLimit("auth"))


def _token_response(user: User, access_token: str) -> TokenResponse:
    return TokenResponse(
        access_token=access_token,
        expires_in=get_settings().access_token_ttl_seconds,
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/signup",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[AuthRateLimit],
)
def signup(
    payload: SignupRequest, request: Request, response: Response, db: DbDep
) -> TokenResponse:
    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        # Signup is the one place an account's existence is unavoidably
        # observable; the login path stays uniform instead.
        raise ConflictError("An account with that email already exists") from exc

    raw_refresh, _ = issue_refresh_token(
        db,
        user.id,
        user_agent=request.headers.get("user-agent"),
        ip_address=client_ip(request),
    )
    set_session_cookies(response, raw_refresh)
    audit.record(db, AuditAction.SIGNUP, request=request, user_id=user.id)
    return _token_response(user, create_access_token(user.id))


@router.post("/login", response_model=TokenResponse, dependencies=[AuthRateLimit])
def login(payload: LoginRequest, request: Request, response: Response, db: DbDep) -> TokenResponse:
    user = db.scalar(select(User).where(User.email == payload.email))

    # Verify against a dummy hash when the account is unknown so the response
    # time does not reveal whether the email is registered.
    password_ok = (
        verify_password(payload.password, user.password_hash)
        if user is not None
        else verify_password(payload.password, _DUMMY_HASH)
    )

    if user is None or not password_ok or not user.is_active:
        audit.record(
            db,
            AuditAction.LOGIN_FAILURE,
            request=request,
            user_id=user.id if user else None,
            meta={"reason": "invalid_credentials" if user else "unknown_account"},
        )
        db.commit()
        raise AuthError("Invalid email or password")

    # Transparent upgrade if the argon2 parameters have since been raised.
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)

    user.last_login_at = datetime.now(UTC)
    raw_refresh, _ = issue_refresh_token(
        db,
        user.id,
        user_agent=request.headers.get("user-agent"),
        ip_address=client_ip(request),
    )
    set_session_cookies(response, raw_refresh)
    audit.record(db, AuditAction.LOGIN_SUCCESS, request=request, user_id=user.id)
    return _token_response(user, create_access_token(user.id))


def _rotation_overlapped(token: RefreshToken, request_started_at: datetime) -> bool:
    """True when this request was already in flight when the token was rotated.

    A refresh token presented after it was revoked is, on its face, reuse of
    a leaked cookie, and the answer to that is to end every session. But a
    single-page app that fires two calls on load, or a browser retrying a
    request whose response was lost, presents the same cookie twice -- and
    signing someone out of every device for opening a second tab is a bug,
    not a security control.

    What separates the two is overlap, not elapsed time. In a race, both
    requests are in flight together: the loser blocked on the winner's row
    lock, so the revocation is stamped *after* the loser began. In a replay,
    the rotation finished and its response was delivered long before the
    attacker's request started, so the revocation is stamped *before* it.
    Comparing the revocation against this request's own start time therefore
    tells the two apart exactly, with no grace period to tune and nothing an
    attacker can arrange -- they cannot make their request start before a
    rotation that has already happened.

    REFRESH_ROTATION_LEEWAY_SECONDS adds tolerance on top, for deployments
    whose API hosts disagree about the time by more than their request
    latency. It defaults to zero, because with one clock the overlap test is
    already exact and any tolerance is a window in which a replay is
    forgiven.
    """
    revoked_at = token.revoked_at
    if revoked_at is None:
        # The claim failed and yet nothing revoked it: the row was deleted
        # underneath us. Not a race, and not something to hand a token to.
        return False
    if revoked_at.tzinfo is None:
        # SQLite drops the offset; stored values are always UTC.
        revoked_at = revoked_at.replace(tzinfo=UTC)

    skew = timedelta(seconds=get_settings().refresh_rotation_leeway_seconds)
    return revoked_at >= request_started_at - skew


@router.post("/refresh", response_model=TokenResponse, dependencies=[AuthRateLimit])
def refresh(
    request: Request,
    response: Response,
    db: DbDep,
    mp_refresh: Annotated[str | None, Cookie()] = None,
    mp_csrf: Annotated[str | None, Cookie()] = None,
    x_csrf_token: Annotated[str | None, Header()] = None,
) -> TokenResponse:
    """Rotate the refresh token.

    This endpoint is authenticated by a cookie, so it needs CSRF protection;
    the bearer-token endpoints do not.
    """
    if not csrf_tokens_match(mp_csrf, x_csrf_token):
        raise AuthError("CSRF token missing or mismatched")
    if not mp_refresh:
        raise AuthError("No refresh token")

    # Captured before anything blocks, so it can be compared against the
    # moment the token was revoked. See `_rotation_overlapped`.
    started_at = datetime.now(UTC)

    token = find_refresh_token(db, mp_refresh)
    if token is None:
        raise AuthError("Invalid refresh token")

    if token.revoked_at is None and not token.is_usable:
        # Plainly expired rather than replayed. Nothing to revoke.
        raise AuthError("Refresh token has expired")

    # The revocation *is* the claim: one conditional UPDATE decides which of
    # any concurrent requests owns this rotation. See `claim_refresh_token`.
    if not claim_refresh_token(db, token):
        if not _rotation_overlapped(token, started_at):
            # This request started after the rotation had already
            # committed, so it is a replay rather than a race. End every
            # session for the account.
            revoked = revoke_all_for_user(db, token.user_id)
            audit.record(
                db,
                AuditAction.TOKEN_REUSE_DETECTED,
                request=request,
                user_id=token.user_id,
                meta={"sessions_revoked": revoked},
            )
            db.commit()
            clear_session_cookies(response)
            raise AuthError("Session is no longer valid, please sign in again")

        # The two overlapped: a second tab, or a retry of a request whose
        # response never arrived. Issuing a sibling token in the same family
        # keeps the user signed in; logging them out of every device for
        # opening two tabs would not be a security control.
        logger.info("refresh: concurrent rotation for user %s", token.user_id)

    user = db.get(User, token.user_id)
    if user is None or not user.is_active:
        raise AuthError("Account is not active")

    raw_refresh, _ = issue_refresh_token(
        db,
        user.id,
        user_agent=request.headers.get("user-agent"),
        ip_address=client_ip(request),
        rotated_from_id=token.id,
    )
    set_session_cookies(response, raw_refresh)
    audit.record(db, AuditAction.TOKEN_REFRESH, request=request, user_id=user.id)
    return _token_response(user, create_access_token(user.id))


@router.post("/logout", response_model=MessageResponse)
def logout(
    request: Request,
    response: Response,
    db: DbDep,
    mp_refresh: Annotated[str | None, Cookie()] = None,
    mp_csrf: Annotated[str | None, Cookie()] = None,
    x_csrf_token: Annotated[str | None, Header()] = None,
) -> MessageResponse:
    if not csrf_tokens_match(mp_csrf, x_csrf_token):
        raise AuthError("CSRF token missing or mismatched")

    if mp_refresh:
        token = find_refresh_token(db, mp_refresh)
        if token is not None:
            revoke_token(db, token)
            audit.record(db, AuditAction.LOGOUT, request=request, user_id=token.user_id)

    clear_session_cookies(response)
    return MessageResponse(message="Signed out")


@router.get("/me", response_model=UserResponse)
def me(user: CurrentUser) -> UserResponse:
    return UserResponse.model_validate(user)


# Precomputed argon2 hash of a value nobody can supply, used only to keep the
# failed-login path the same cost as the successful one.
_DUMMY_HASH = hash_password("x" * 32)

__all__ = ["CSRF_COOKIE", "CSRF_HEADER", "REFRESH_COOKIE", "router"]
