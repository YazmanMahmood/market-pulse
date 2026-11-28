"""Declarative base, naming conventions and shared column mixins."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum as PyEnum

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, DateTime, Enum, MetaData, String, Uuid, func
from sqlalchemy.dialects.postgresql import ARRAY, CITEXT, JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Predictable constraint names so Alembic can autogenerate drops/renames
# instead of emitting unnamed constraints Postgres names for us.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


# Postgres types carrying a SQLite fallback. Postgres DDL is unchanged — the
# variant only applies when the dialect is SQLite, which lets a developer run
# the auth flow locally without a Postgres server. Migrations stay Postgres-only.
UUIDType = PgUUID(as_uuid=True).with_variant(Uuid(as_uuid=True), "sqlite")
CITextType = CITEXT().with_variant(String(320), "sqlite")
JSONBType = JSONB().with_variant(JSON(), "sqlite")


# The ingestion tables use two more Postgres-only types. Giving them the same
# treatment is what lets the *whole* pipeline — not just auth — run against
# SQLite on a machine with no Postgres.
#
# The SQLite side is a JSON column in both cases, which is enough to store and
# read the values back. What it does not reproduce is the operators: no GIN
# containment on arrays and no vector distance. Those are Postgres-only
# behaviours and the queries that need them are guarded accordingly.
def text_array(length: int) -> ARRAY[str]:
    """`text[]` on Postgres, a JSON array on SQLite."""
    return ARRAY(String(length)).with_variant(JSON(), "sqlite")


def vector_column(dimensions: int) -> Vector:
    """pgvector `vector(n)` on Postgres, a JSON array on SQLite.

    Nothing writes embeddings yet. The variant exists so that creating the
    table locally does not require the extension to be installed.
    """
    return Vector(dimensions).with_variant(JSON(), "sqlite")


def str_enum(enum_class: type[PyEnum], length: int) -> Enum:
    """A VARCHAR + CHECK column storing the enum's *value*.

    Two defaults are overridden deliberately:

    `values_callable` -- SQLAlchemy stores member *names* by default, so a
    `StrEnum` whose value is "small" would be written as "SMALL" and diverge
    from the lowercase keys used everywhere else, including the API contract.

    `create_constraint` -- off by default since SQLAlchemy 1.4, which leaves a
    bare VARCHAR that accepts anything. The CHECK is what stops a bad write
    from a migration, a fixture or a manual query.
    """
    return Enum(
        enum_class,
        native_enum=False,
        length=length,
        validate_strings=True,
        create_constraint=True,
        values_callable=lambda cls: [member.value for member in cls],
    )


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=uuid.uuid4)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
