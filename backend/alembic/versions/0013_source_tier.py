"""Source tier: whose word a collected row carries.

`sources` already records whether a feed is *working*. It records nothing
about whether the publisher is the body that made the decision, a newspaper
reporting it, or a site republishing the newspaper. Those are different
claims, and until now the feed ranked them identically.

The value is mirrored from `config/sources.yaml`, which stays the source of
truth, by `sync_sources`. It is stored rather than joined because search
ranks and filters on it on every query and the config file is not something
the database can read.

Nullable with no default, for two reasons. A populated table cannot take a
NOT NULL column without inventing a value for every existing row, and the
value that would have to be invented is exactly the judgement the column
exists to record -- `national` for an aggregator would be a worse answer
than no answer. `sync_sources` fills every row on the next startup, and
`credibility.tier_authority` treats a null pessimistically rather than
generously, so the window between the two does not flatter anyone.

Deliberately a plain `String(16)` and not an enum. The tier list is declared
in Python (`matching/credibility.SourceTier`) and validated when the YAML
loads, so the database constraint would be a second copy of a list that is
already enforced twice, and changing it would need a migration to rename a
type rather than an edit to one Literal.

Revision ID: 0013
Revises: 0012
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0013_source_tier"
down_revision: str | None = "0012_event_taxonomy"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("sources", sa.Column("tier", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("sources", "tier")
