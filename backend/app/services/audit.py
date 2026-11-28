"""Audit trail writes.

Never pass credentials, token values or financial figures in `meta`: this
table is read by humans during incident review and is not encrypted.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from app.db.models import AuditLog
from app.db.models.enums import AuditAction


def record(
    db: Session,
    action: AuditAction,
    *,
    request: Request | None = None,
    user_id: uuid.UUID | None = None,
    business_id: uuid.UUID | None = None,
    object_type: str | None = None,
    object_id: str | uuid.UUID | None = None,
    meta: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        user_id=user_id,
        business_id=business_id,
        action=action.value,
        object_type=object_type,
        object_id=str(object_id) if object_id is not None else None,
        ip_address=(request.client.host if request and request.client else None),
        user_agent=(request.headers.get("user-agent", "")[:300] if request else None),
        meta=meta or {},
    )
    db.add(entry)
    return entry
