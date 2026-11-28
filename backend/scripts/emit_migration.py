"""Emit Alembic `op.create_table` calls for named tables.

Autogenerate needs a live database to diff against. This renders the same
calls straight from the model metadata instead, so a migration can be written
without Postgres running. The output is a starting point that still gets read
and committed by hand; `tests/unit/test_schema_matches_models.py` is what
proves the result actually matches.

Usage:
    python scripts/emit_migration.py insights alerts ...
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import Column, Table  # noqa: E402
from sqlalchemy.schema import (  # noqa: E402
    ForeignKeyConstraint,
    PrimaryKeyConstraint,
    UniqueConstraint,
)

from app.db.models import Base  # noqa: E402

INDENT = " " * 8


def render_type(column: Column[object]) -> str:
    type_ = column.type
    name = type_.__class__.__name__

    if name == "Enum":
        values = ", ".join(repr(v) for v in type_.enums)  # type: ignore[attr-defined]
        length = type_.length  # type: ignore[attr-defined]
        return (
            f"sa.Enum({values}, native_enum=False, length={length}, "
            f"validate_strings=True, create_constraint=True, "
            f"name={type_.name!r})"  # type: ignore[attr-defined]
        )
    if name == "Variant":
        # Postgres is the migration target; the SQLite variant never ships.
        inner = type_.__class__.__mro__
        del inner
        impl = type_.impl_instance if hasattr(type_, "impl_instance") else type_  # type: ignore[attr-defined]
        return render_type_for(impl)
    return render_type_for(type_)


def render_type_for(type_: object) -> str:
    name = type_.__class__.__name__
    if name == "UUID":
        return "postgresql.UUID(as_uuid=True)"
    if name == "JSONB":
        return "postgresql.JSONB(astext_type=sa.Text())"
    if name == "CITEXT":
        return "postgresql.CITEXT()"
    if name in {"String", "Numeric"}:
        args = []
        length = getattr(type_, "length", None)
        precision = getattr(type_, "precision", None)
        scale = getattr(type_, "scale", None)
        if length is not None:
            args.append(str(length))
        if precision is not None:
            args.append(f"precision={precision}")
        if scale is not None:
            args.append(f"scale={scale}")
        return f"sa.{name}({', '.join(args)})"
    if name == "DateTime":
        return f"sa.DateTime(timezone={getattr(type_, 'timezone', False)})"
    return f"sa.{name}()"


def render_column(column: Column[object]) -> str:
    parts = [repr(column.name), render_type(column)]
    for fk in sorted(column.foreign_keys, key=lambda f: str(f.target_fullname)):
        del fk  # rendered as a table-level constraint instead
    parts.append(f"nullable={column.nullable}")
    if column.server_default is not None:
        text = column.server_default.arg  # type: ignore[union-attr]
        parts.append(f"server_default=sa.text({str(text)!r})")
    return f"{INDENT}sa.Column({', '.join(parts)}),"


def render_table(table: Table) -> str:
    lines = [f"    op.create_table(\n{INDENT}{table.name!r},"]
    for column in table.columns:
        lines.append(render_column(column))

    for constraint in sorted(table.constraints, key=lambda c: c.__class__.__name__):
        if isinstance(constraint, PrimaryKeyConstraint):
            cols = ", ".join(repr(c.name) for c in constraint.columns)
            lines.append(f"{INDENT}sa.PrimaryKeyConstraint({cols}, name={constraint.name!r}),")
        elif isinstance(constraint, ForeignKeyConstraint):
            local = ", ".join(repr(c.name) for c in constraint.columns)
            remote = ", ".join(repr(e.target_fullname) for e in constraint.elements)
            ondelete = constraint.ondelete
            extra = f", ondelete={ondelete!r}" if ondelete else ""
            lines.append(
                f"{INDENT}sa.ForeignKeyConstraint([{local}], [{remote}], "
                f"name={constraint.name!r}{extra}),"
            )
        elif isinstance(constraint, UniqueConstraint):
            cols = ", ".join(repr(c.name) for c in constraint.columns)
            lines.append(f"{INDENT}sa.UniqueConstraint({cols}, name={constraint.name!r}),")

    lines.append("    )")

    for index in sorted(table.indexes, key=lambda i: i.name or ""):
        cols = ", ".join(repr(c.name) for c in index.columns)
        unique = ", unique=True" if index.unique else ""
        lines.append(f"    op.create_index({index.name!r}, {table.name!r}, [{cols}]{unique})")

    return "\n".join(lines)


def main(names: list[str]) -> int:
    if not names:
        print(__doc__)
        return 2
    for name in names:
        table = Base.metadata.tables.get(name)
        if table is None:
            print(f"# unknown table: {name}", file=sys.stderr)
            return 1
        print(render_table(table))
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
