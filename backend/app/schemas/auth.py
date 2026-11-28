"""Auth request/response models."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import EmailStr, Field, field_validator

from app.schemas.common import ApiModel

# 12 characters is the NIST SP 800-63B floor for a user-chosen secret with no
# composition rules. Length beats character classes; we do not impose the
# latter because they push people towards predictable substitutions.
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 200


class SignupRequest(ApiModel):
    email: EmailStr
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)
    full_name: str | None = Field(default=None, max_length=200)

    @field_validator("password")
    @classmethod
    def _reject_whitespace_only_padding(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("password cannot be blank")
        return value


class LoginRequest(ApiModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class UserResponse(ApiModel):
    id: uuid.UUID
    email: EmailStr
    full_name: str | None
    created_at: datetime
    last_login_at: datetime | None


class TokenResponse(ApiModel):
    """The refresh token is NOT in this body — it is set as an httpOnly cookie.

    The access token is returned so the SPA can hold it in memory only. Keeping
    it out of storage means XSS cannot read it from localStorage, and keeping
    the refresh token httpOnly means script cannot read it at all.
    """

    access_token: str
    token_type: str = "bearer"  # noqa: S105 - the OAuth token_type literal
    expires_in: int
    user: UserResponse
