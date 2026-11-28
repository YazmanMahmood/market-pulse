"""Social reports, and the competitor links that feed them.

`social_events` groups several findings about one development into the unit a
person should actually read -- five posts about one competitor opening one
plant are one report, and alerting on each would train the reader to ignore
alerts. `first_seen` and `last_seen` are what make it a story rather than a
count: five posts in an hour and five over a fortnight are different things.

The `competitor_id` columns on watches and findings turn competitor names,
which were previously only search strings, into links to the `competitors`
table the rest of the product already understands.

Revision ID: 0008
Revises: 0007
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0008_social_events"
down_revision: str | None = "0007_social_intelligence"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "social_events",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("competitor_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("group_key", sa.String(300), nullable=False),
        sa.Column("subject", sa.String(200), nullable=True),
        sa.Column("category", sa.String(48), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column(
            "stance",
            sa.Enum(
                "opportunity",
                "threat",
                "mixed",
                "neutral",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="findingstance",
            ),
            nullable=False,
        ),
        sa.Column(
            "impact_level",
            sa.Enum(
                "low",
                "medium",
                "high",
                "critical",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="impactlevel",
            ),
            nullable=False,
        ),
        sa.Column("importance", sa.Float(), nullable=False),
        sa.Column("finding_count", sa.Integer(), nullable=False),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("alerted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name="fk_social_events_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["competitor_id"],
            ["competitors.id"],
            name="fk_social_events_competitor_id_competitors",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_social_events"),
        sa.UniqueConstraint("business_id", "group_key", name="uq_social_events_group"),
    )
    op.create_index("ix_social_events_business_seen", "social_events", ["business_id", "last_seen"])

    # --- competitor and report links on the existing social tables --------
    op.add_column(
        "social_watches", sa.Column("competitor_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.create_foreign_key(
        "fk_social_watches_competitor_id_competitors",
        "social_watches",
        "competitors",
        ["competitor_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "social_findings", sa.Column("competitor_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.create_foreign_key(
        "fk_social_findings_competitor_id_competitors",
        "social_findings",
        "competitors",
        ["competitor_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "social_findings", sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.create_foreign_key(
        "fk_social_findings_event_id_social_events",
        "social_findings",
        "social_events",
        ["event_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_social_findings_event_id_social_events", "social_findings", type_="foreignkey"
    )
    op.drop_column("social_findings", "event_id")
    op.drop_constraint(
        "fk_social_findings_competitor_id_competitors", "social_findings", type_="foreignkey"
    )
    op.drop_column("social_findings", "competitor_id")
    op.drop_constraint(
        "fk_social_watches_competitor_id_competitors", "social_watches", type_="foreignkey"
    )
    op.drop_column("social_watches", "competitor_id")

    op.drop_index("ix_social_events_business_seen", table_name="social_events")
    op.drop_table("social_events")
