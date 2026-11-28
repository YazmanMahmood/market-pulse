"""Shared rate-limit state, so the limit is the limit regardless of workers.

The limiter kept its sliding window in process memory, which means N uvicorn
workers enforced N times the configured budget and a horizontally scaled API
enforced nothing shared at all. `rate_limit_hits` moves that window into the
database every worker already talks to.

One row per counted request, deleted as it falls out of the window, so the
table stays small: only the auth and upload endpoints are limited.

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0009_shared_rate_limits"
down_revision: str | None = "0008_social_events"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "rate_limit_hits",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("bucket_key", sa.String(length=400), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_rate_limit_hits"),
    )
    # Both access patterns -- "this key inside this window" and the periodic
    # "anything older than this" sweep -- are prefix scans of this index.
    op.create_index(
        "ix_rate_limit_hits_key_time",
        "rate_limit_hits",
        ["bucket_key", "occurred_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_rate_limit_hits_key_time", table_name="rate_limit_hits")
    op.drop_table("rate_limit_hits")
