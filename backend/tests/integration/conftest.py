"""Fixtures for tests that need a real PostgreSQL.

Every test runs inside a transaction that is rolled back afterwards, so the
suite leaves no residue and tests cannot see each other's rows. The session
joins the outer transaction with a savepoint, which keeps the `commit()`
calls inside the endpoints working without actually persisting anything.
"""

from __future__ import annotations

import socket
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.orm import Session

from alembic import command
from app.core.config import get_settings
from app.db.session import get_db
from app.main import create_app

BACKEND_ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.needs_db


CONNECT_TIMEOUT_SECONDS = 5


def _admin_url() -> str:
    settings = get_settings()
    return (
        f"postgresql+psycopg://{settings.postgres_user}:{settings.postgres_password}"
        f"@{settings.postgres_host}:{settings.postgres_port}/postgres"
    )


def _postgres_reachable() -> bool:
    """Cheap pre-check so a missing database skips in milliseconds.

    Without it the suite stalls on connection attempts whenever it is run
    outside docker compose, which is the common case on a dev machine.
    """
    settings = get_settings()
    try:
        with socket.create_connection((settings.postgres_host, settings.postgres_port), timeout=2):
            return True
    except OSError:
        return False


def _ensure_database() -> None:
    settings = get_settings()
    admin = create_engine(
        _admin_url(),
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS},
    )
    try:
        with admin.connect() as conn:
            exists = conn.scalar(
                sa.text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": settings.postgres_db},
            )
            if not exists:
                conn.execute(sa.text(f'CREATE DATABASE "{settings.postgres_db}"'))
    finally:
        admin.dispose()


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    settings = get_settings()
    if not _postgres_reachable():
        pytest.skip(
            f"PostgreSQL not listening on {settings.postgres_host}:{settings.postgres_port} "
            "— run these with `make test` (docker compose)"
        )
    try:
        _ensure_database()
    except Exception as exc:  # pragma: no cover - environment problem, not a test failure
        pytest.skip(f"PostgreSQL is not usable: {exc}")

    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", settings.database_url)
    command.upgrade(config, "head")

    eng = create_engine(
        settings.database_url, connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS}
    )
    yield eng
    eng.dispose()


@pytest.fixture
def connection(engine: Engine) -> Iterator[Connection]:
    conn = engine.connect()
    transaction = conn.begin()
    yield conn
    transaction.rollback()
    conn.close()


@pytest.fixture
def db(connection: Connection) -> Iterator[Session]:
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    yield session
    session.close()


@pytest.fixture
def client(db: Session) -> Iterator[TestClient]:
    app = create_app()

    def _override() -> Iterator[Session]:
        # The endpoints commit; the savepoint absorbs it and the outer
        # transaction is still rolled back at teardown.
        yield db

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
