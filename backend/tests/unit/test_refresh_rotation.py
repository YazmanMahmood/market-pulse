"""Refresh-token rotation under concurrent requests.

Rotation used to be read-then-write: the endpoint checked `revoked_at IS
NULL` in Python, then revoked the row and issued a successor. Two requests
carrying the same cookie -- a single-page app firing two calls on load, a
browser retrying a request whose response was lost, or an attacker replaying
a captured cookie -- could both pass the check and both rotate, leaving one
cookie with two live refresh chains behind it. That is precisely the state
reuse detection exists to make impossible, and it was reachable without an
attacker.

The fix has two halves, and both are tested here:

* `claim_refresh_token` makes the revocation itself the claim, so exactly one
  caller can ever rotate a given token.
* the endpoint tells a genuine race from a replay by whether the two requests
  *overlapped*, rather than by a grace period, so a second tab does not end
  every session and a replay still does.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app.api.v1.auth import _rotation_overlapped
from app.db.base import Base
from app.db.models.user import RefreshToken, User
from app.services.auth import claim_refresh_token, issue_refresh_token


@pytest.fixture
def factory(tmp_path):
    """A file-backed SQLite engine that gives each thread its own connection.

    `NullPool` rather than the default: a pooled -- or worse, shared --
    sqlite3 connection used from two threads raises "bad parameter or other
    API misuse" instead of doing anything interesting, and the race is the
    whole point of the test. The busy timeout lets the loser wait for the
    winner's write lock the way a Postgres row lock would make it wait.
    """
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'rotation.db'}",
        poolclass=NullPool,
        connect_args={"timeout": 10},
    )
    Base.metadata.create_all(engine, tables=[User.__table__, RefreshToken.__table__])
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def user_id(factory) -> uuid.UUID:
    with factory() as session:
        user = User(email="race@example.com", password_hash="x", full_name="Racer")
        session.add(user)
        session.commit()
        return user.id


class TestClaim:
    def test_exactly_one_caller_can_claim_a_token(self, factory, user_id) -> None:
        """The core guarantee. Without it both callers rotate."""
        with factory() as session:
            _, token = issue_refresh_token(session, user_id)
            session.commit()
            token_id = token.id

        outcomes: list[bool] = []
        lock = threading.Lock()
        start = threading.Barrier(2)

        def attempt() -> None:
            with factory() as session:
                held = session.get(RefreshToken, token_id)
                # End the read transaction before the race, so the claim runs
                # as a write from a clean transaction rather than as a lock
                # upgrade -- SQLite refuses the latter outright.
                session.commit()
                start.wait()
                try:
                    won = claim_refresh_token(session, held)
                    session.commit()
                except OperationalError:
                    # SQLite answers a write-write conflict with "database is
                    # locked" instead of queueing. Postgres queues and then
                    # re-evaluates the predicate; either way this caller did
                    # not get the token, which is the invariant under test.
                    session.rollback()
                    won = False
            with lock:
                outcomes.append(won)

        threads = [threading.Thread(target=attempt) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert sorted(outcomes) == [False, True], f"both callers claimed the same token: {outcomes}"

    def test_a_claim_revokes_the_row(self, factory, user_id) -> None:
        with factory() as session:
            _, token = issue_refresh_token(session, user_id)
            session.commit()

            assert claim_refresh_token(session, token) is True
            session.commit()

            stored = session.get(RefreshToken, token.id)
            assert stored is not None
            assert stored.revoked_at is not None

    def test_claiming_twice_fails_the_second_time(self, factory, user_id) -> None:
        with factory() as session:
            _, token = issue_refresh_token(session, user_id)
            session.commit()

            assert claim_refresh_token(session, token) is True
            session.commit()
            assert claim_refresh_token(session, token) is False

    def test_an_already_revoked_token_cannot_be_claimed(self, factory, user_id) -> None:
        with factory() as session:
            _, token = issue_refresh_token(session, user_id)
            token.revoked_at = datetime.now(UTC)
            session.commit()

            assert claim_refresh_token(session, token) is False

    def test_only_the_named_token_is_revoked(self, factory, user_id) -> None:
        """A claim must not touch the account's other sessions."""
        with factory() as session:
            _, first = issue_refresh_token(session, user_id)
            _, second = issue_refresh_token(session, user_id)
            session.commit()

            claim_refresh_token(session, first)
            session.commit()

            live = session.scalars(
                select(RefreshToken).where(RefreshToken.revoked_at.is_(None))
            ).all()
            assert [row.id for row in live] == [second.id]


class TestOverlapTest:
    """Telling a concurrent request from a replayed one.

    The discriminator is overlap, not elapsed time: a racing request was
    already in flight when the rotation committed, a replay was not.
    """

    def _token(self, revoked_at: datetime | None) -> RefreshToken:
        return RefreshToken(
            user_id=uuid.uuid4(),
            token_hash="h",
            expires_at=datetime.now(UTC) + timedelta(days=1),
            revoked_at=revoked_at,
        )

    def test_a_request_that_began_before_the_rotation_is_a_race(self) -> None:
        started = datetime.now(UTC)
        # The winner committed a moment after this request began: the loser
        # was blocked on its row lock the whole time.
        token = self._token(started + timedelta(milliseconds=40))
        assert _rotation_overlapped(token, started) is True

    def test_a_request_that_began_after_the_rotation_is_a_replay(self) -> None:
        revoked = datetime.now(UTC)
        # The rotation finished and its response was delivered; only then did
        # this request start. Nobody legitimate does that with a dead cookie.
        started = revoked + timedelta(seconds=2)
        assert _rotation_overlapped(self._token(revoked), started) is False

    def test_a_long_dead_token_is_a_replay(self) -> None:
        revoked = datetime.now(UTC) - timedelta(days=3)
        assert _rotation_overlapped(self._token(revoked), datetime.now(UTC)) is False

    def test_a_token_revoked_by_nobody_is_not_a_race(self) -> None:
        """The claim failed and nothing revoked it: the row went away."""
        assert _rotation_overlapped(self._token(None), datetime.now(UTC)) is False

    def test_a_naive_timestamp_is_read_as_utc(self) -> None:
        """SQLite drops the offset; stored values are always UTC."""
        started = datetime.now(UTC)
        token = self._token((started + timedelta(seconds=1)).replace(tzinfo=None))
        assert _rotation_overlapped(token, started) is True
