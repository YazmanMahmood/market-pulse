"""The migration and the models must describe the same database.

A hand-written migration drifts from the models silently: the app keeps
working against a database built by `create_all` in a test, and only breaks
when a real `alembic upgrade head` produces a different schema. This test
renders both to PostgreSQL DDL without connecting to anything and compares
them, so drift fails the build instead of production.

It is a unit test deliberately — it needs no database, so it runs on every
commit rather than only when Docker is up.
"""

from __future__ import annotations

import io
import re
from contextlib import redirect_stdout
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from alembic import command
from app.db.models import Base

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DIALECT = postgresql.dialect()

# Alembic's own bookkeeping table is not part of the application schema.
_IGNORED_TABLES = {"alembic_version"}


def _normalise(sql: str) -> str:
    # Alembic writes a "-- Running upgrade X -> Y" comment before each
    # revision's first statement. Left in place it prefixes that statement,
    # which then fails the `startswith("CREATE TABLE")` check in
    # `_migration_ddl` and silently drops one table per migration from the
    # comparison -- a hole in exactly the check meant to catch drift.
    sql = re.sub(r"^\s*--[^\n]*$", "", sql, flags=re.MULTILINE)
    sql = sql.replace("\n", " ").strip().rstrip(";").strip()
    sql = re.sub(r"\s+", " ", sql)
    return sql.replace("IF NOT EXISTS ", "")


def _split_top_level(body: str) -> list[str]:
    """Split a CREATE TABLE body on commas that are not inside parentheses."""
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for char in body:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    if current:
        parts.append("".join(current).strip())
    return [p for p in parts if p]


def _parse_create_table(sql: str) -> tuple[str, frozenset[str]]:
    """Reduce a CREATE TABLE to (name, set of column/constraint clauses).

    Compared as a set because physical column order carries no semantics
    here, while a missing column, changed type or dropped constraint does.
    """
    sql = _normalise(sql)
    match = re.match(r"CREATE TABLE (\S+) \((.*)\)$", sql, flags=re.DOTALL)
    assert match, f"unparseable CREATE TABLE: {sql[:120]}"
    name, body = match.group(1), match.group(2)
    return name, frozenset(_split_top_level(body))


def _model_ddl() -> tuple[dict[str, frozenset[str]], set[str]]:
    tables: dict[str, frozenset[str]] = {}
    indexes: set[str] = set()
    for table in Base.metadata.sorted_tables:
        name, clauses = _parse_create_table(str(CreateTable(table).compile(dialect=DIALECT)))
        tables[name] = clauses
        for index in table.indexes:
            indexes.add(_normalise(str(CreateIndex(index).compile(dialect=DIALECT))))
    return tables, indexes


def _migration_ddl() -> tuple[dict[str, frozenset[str]], set[str]]:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        # sql=True is offline mode: statements are emitted, never executed,
        # so this needs no running PostgreSQL.
        command.upgrade(config, "head", sql=True)

    tables: dict[str, frozenset[str]] = {}
    indexes: set[str] = set()
    mutable: dict[str, set[str]] = {}
    for raw in buffer.getvalue().split(";"):
        statement = _normalise(raw)
        if statement.upper().startswith("CREATE TABLE"):
            name, clauses = _parse_create_table(statement)
            if name not in _IGNORED_TABLES:
                mutable[name] = set(clauses)
        elif re.match(r"CREATE (UNIQUE )?INDEX", statement, flags=re.IGNORECASE):
            indexes.add(statement)
        elif re.match(r"(?i)^DROP INDEX ", statement):
            name = statement.split()[2]
            indexes = {i for i in indexes if not re.search(rf"INDEX {re.escape(name)} ", i)}
        else:
            _apply_alter(statement, mutable)
    tables = {name: frozenset(clauses) for name, clauses in mutable.items()}
    return tables, indexes


def _apply_alter(statement: str, tables: dict[str, set[str]]) -> None:
    """Fold an ALTER TABLE into the table built by an earlier migration.

    Without this the comparison only ever sees `CREATE TABLE`, so a column
    introduced by a later `op.add_column` looks like drift even though the
    migration adds it -- which is the opposite of what this test is for.
    Only the subset of ALTER actually used here is handled; anything else
    is reported rather than ignored, so an unhandled operation cannot
    quietly reopen the same hole.
    """
    add = re.match(r"(?i)^ALTER TABLE (\S+) ADD COLUMN (.+)$", statement)
    if add:
        name, clause = add.group(1), add.group(2).strip()
        if name not in _IGNORED_TABLES:
            tables.setdefault(name, set()).add(clause)
        return

    drop = re.match(r"(?i)^ALTER TABLE (\S+) DROP COLUMN (\S+)$", statement)
    if drop:
        name, column = drop.group(1), drop.group(2).strip()
        if name in tables:
            tables[name] = {c for c in tables[name] if c.split()[0] != column}
        return

    # A foreign key added to an existing table. The model side renders the
    # same thing inside CREATE TABLE as `CONSTRAINT <name> FOREIGN KEY(...)`,
    # so the clause is folded in with that spelling and the two match.
    add_fk = re.match(r"(?i)^ALTER TABLE (\S+) ADD CONSTRAINT (\S+) (FOREIGN KEY.+)$", statement)
    if add_fk:
        name, constraint, clause = add_fk.group(1), add_fk.group(2), add_fk.group(3).strip()
        if name not in _IGNORED_TABLES:
            tables.setdefault(name, set()).add(f"CONSTRAINT {constraint} {clause}")
        return

    drop_constraint = re.match(r"(?i)^ALTER TABLE (\S+) DROP CONSTRAINT (\S+)$", statement)
    if drop_constraint:
        name, constraint = drop_constraint.group(1), drop_constraint.group(2).strip()
        if name in tables:
            tables[name] = {
                clause
                for clause in tables[name]
                if not clause.startswith(f"CONSTRAINT {constraint} ")
            }
        return

    # `op.add_column(..., nullable=False, server_default=...)` followed by
    # `op.alter_column(..., server_default=None)` is the only way to make a
    # column NOT NULL on a populated table while leaving the final schema
    # free of a default the model does not declare. The pair has to be
    # folded together here, or the added clause keeps a DEFAULT the model
    # side never renders.
    drop_default = re.match(r"(?i)^ALTER TABLE (\S+) ALTER COLUMN (\S+) DROP DEFAULT$", statement)
    if drop_default:
        name, column = drop_default.group(1), drop_default.group(2).strip()
        if name in tables:
            tables[name] = {
                re.sub(r"(?i)\s+DEFAULT\s+.*?(?=(\s+NOT NULL|\s*$))", "", clause, count=1)
                if clause.split()[0] == column
                else clause
                for clause in tables[name]
            }
        return

    if statement.upper().startswith("ALTER TABLE"):
        raise AssertionError(f"drift test cannot interpret: {statement[:160]}")


@pytest.fixture(scope="module")
def rendered() -> tuple[tuple[dict[str, frozenset[str]], set[str]], ...]:
    return _model_ddl(), _migration_ddl()


def test_same_tables(rendered) -> None:
    (model_tables, _), (migration_tables, _) = rendered
    assert set(model_tables) == set(migration_tables)


def test_every_table_has_identical_columns_and_constraints(rendered) -> None:
    (model_tables, _), (migration_tables, _) = rendered
    differences: dict[str, dict[str, list[str]]] = {}
    for name in sorted(set(model_tables) & set(migration_tables)):
        only_model = sorted(model_tables[name] - migration_tables[name])
        only_migration = sorted(migration_tables[name] - model_tables[name])
        if only_model or only_migration:
            differences[name] = {
                "in models, not in migration": only_model,
                "in migration, not in models": only_migration,
            }
    assert not differences, differences


def test_same_indexes(rendered) -> None:
    (_, model_indexes), (_, migration_indexes) = rendered
    assert model_indexes == migration_indexes


def test_migration_covers_every_model(rendered) -> None:
    """Catches a model added in a later phase with no accompanying migration."""
    (model_tables, _), (migration_tables, _) = rendered
    assert not set(model_tables) - set(migration_tables)
