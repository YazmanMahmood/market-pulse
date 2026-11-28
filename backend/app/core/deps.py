"""Request dependencies: authentication, tenant scoping, rate limiting.

`get_current_business` is the single chokepoint for tenant isolation. Every
endpoint that touches business-owned data takes it, and every query filters
on the Business it returns — never on an id read straight from the request.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, Header, Path, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import RateLimitRule, Settings, get_settings
from app.core.errors import AuthError, NotFoundError, RateLimitedError
from app.core.ratelimit import RateLimiter, get_rate_limiter
from app.core.security import TokenError, decode_access_token
from app.db.models import Business, User
from app.db.session import get_db

SettingsDep = Annotated[Settings, Depends(get_settings)]
DbDep = Annotated[Session, Depends(get_db)]


def client_ip(request: Request) -> str:
    """The client address, as far as the deployment lets us know it.

    X-Forwarded-For is attacker-controlled: anyone can send one, so trusting
    it by default would let a single client present a new address per request
    and walk straight past the rate limiter. The direct peer is therefore the
    answer unless the operator says otherwise.

    What the operator says is TRUSTED_PROXY_HOPS: how many reverse proxies sit
    in front of the API. Each appends the address it saw, so with N trusted
    hops the client is the entry N from the right, and everything further
    right was written by infrastructure we control. Anything to the *left* of
    that is whatever the client chose to send and is ignored.

    Behind a proxy with this left at zero every request shares the proxy's
    address, which collapses the rate limiter into one global bucket. That is
    the safe failure -- too strict, not too lax -- and the setting exists to
    correct it deliberately.
    """
    peer = request.client.host if request.client else "unknown"
    hops = get_settings().trusted_proxy_hops
    if hops <= 0:
        return peer

    forwarded = request.headers.get("x-forwarded-for")
    if not forwarded:
        return peer

    chain = [part.strip() for part in forwarded.split(",") if part.strip()]
    if not chain:
        return peer
    # Each proxy *appends* the address it received from, so with N trusted
    # proxies the chain ends with: the client's address (appended by the
    # innermost proxy), then N-1 proxy addresses. The client is therefore N
    # entries from the right. Everything to its left is whatever the client
    # chose to send and is ignored.
    #
    # A chain shorter than N means fewer proxies than configured, so fall
    # back to its leftmost entry rather than indexing off the front.
    index = len(chain) - hops
    return chain[index] if index >= 0 else chain[0]


def get_current_user(
    db: DbDep,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthError("Missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = decode_access_token(token)
    except TokenError as exc:
        raise AuthError("Invalid or expired token") from exc

    try:
        user_id = uuid.UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise AuthError("Malformed token subject") from exc

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise AuthError("Account is not active")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_current_business(
    db: DbDep,
    user: CurrentUser,
    business_id: Annotated[uuid.UUID, Path()],
) -> Business:
    """Load a business the caller owns, or 404.

    Returns 404 rather than 403 for a business owned by someone else: a 403
    would confirm the id exists, which is itself a cross-tenant leak.
    """
    business = db.scalar(
        select(Business).where(
            Business.id == business_id,
            Business.owner_user_id == user.id,
        )
    )
    if business is None:
        raise NotFoundError("Business not found")
    return business


CurrentBusiness = Annotated[Business, Depends(get_current_business)]


class RateLimit:
    """Dependency factory: `Depends(RateLimit("auth"))`."""

    def __init__(self, bucket: str) -> None:
        self.bucket = bucket

    def __call__(
        self,
        request: Request,
        settings: SettingsDep,
        limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    ) -> None:
        rule: RateLimitRule = (
            settings.upload_rate_limit if self.bucket == "upload" else settings.auth_rate_limit
        )
        key = f"{self.bucket}:{client_ip(request)}:{request.url.path}"
        allowed, retry_after = limiter.check(key, rule)
        if not allowed:
            raise RateLimitedError("Too many requests, slow down", retry_after)
