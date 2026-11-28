"""Uploaded financial sheets: the file, its column mapping, its parsed rows.

Encryption boundary, deliberately drawn narrow:

  * The uploaded file itself is encrypted at rest (envelope, AES-256-GCM).
  * `encrypted_raw_row` keeps the original row as the user supplied it,
    encrypted, so nothing is lost by a wrong mapping.
  * `value` — the normalised number — is stored in plaintext.

Encrypting `value` would make it impossible to SUM, filter or compare in
SQL, which is exactly what the later analysis features need. The sensitive
artefact (the sheet) is protected; the derived metric stays usable.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UUIDPrimaryKeyMixin, str_enum
from app.db.models.enums import UploadStatus


class FinancialUpload(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "financial_uploads"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)

    # Opaque key in the storage backend (local filesystem now, S3 later).
    storage_key: Mapped[str] = mapped_column(String(300), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    status: Mapped[UploadStatus] = mapped_column(
        str_enum(UploadStatus, 16),
        nullable=False,
        default=UploadStatus.UPLOADED,
    )
    detected_columns: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    error: Mapped[str | None] = mapped_column(Text)

    # Envelope encryption metadata for the stored file.
    key_version: Mapped[str] = mapped_column(String(16), nullable=False)
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    column_maps: Mapped[list[FinancialColumnMap]] = relationship(
        back_populates="upload", cascade="all, delete-orphan"
    )
    records: Mapped[list[FinancialRecord]] = relationship(
        back_populates="upload", cascade="all, delete-orphan"
    )

    __table_args__ = (Index("ix_financial_uploads_business", "business_id", "created_at"),)

    def __repr__(self) -> str:
        return f"FinancialUpload(id={self.id}, status={self.status})"


class FinancialColumnMap(UUIDPrimaryKeyMixin, Base):
    """User-confirmed mapping from a sheet column to a schema field.

    `confidence` records how sure the fuzzy auto-suggestion was; the stored
    mapping is always the one the user confirmed.
    """

    __tablename__ = "financial_column_maps"

    upload_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("financial_uploads.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_column: Mapped[str] = mapped_column(String(255), nullable=False)
    target_field: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float)

    upload: Mapped[FinancialUpload] = relationship(back_populates="column_maps")

    __table_args__ = (
        UniqueConstraint("upload_id", "source_column", name="uq_financial_column_maps_pair"),
    )


class FinancialRecord(UUIDPrimaryKeyMixin, Base):
    """One normalised metric for one period."""

    __tablename__ = "financial_records"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    upload_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("financial_uploads.id", ondelete="CASCADE"),
        nullable=False,
    )

    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)

    # "revenue", "cogs", or an input cost as "input_cost:wheat".
    metric_key: Mapped[str] = mapped_column(String(80), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")

    # The source row, encrypted. Envelope metadata rides with it.
    encrypted_raw_row: Mapped[bytes | None] = mapped_column(LargeBinary)
    raw_key_version: Mapped[str | None] = mapped_column(String(16))
    raw_wrapped_dek: Mapped[bytes | None] = mapped_column(LargeBinary)
    raw_nonce: Mapped[bytes | None] = mapped_column(LargeBinary)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    upload: Mapped[FinancialUpload] = relationship(back_populates="records")

    __table_args__ = (
        UniqueConstraint(
            "business_id",
            "upload_id",
            "period_start",
            "metric_key",
            name="uq_financial_records_metric",
        ),
        Index("ix_financial_records_business_period", "business_id", "period_start"),
    )
