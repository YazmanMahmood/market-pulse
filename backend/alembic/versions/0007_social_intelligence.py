"""Social intelligence: watches, collected posts, findings and run log.

Four tables following the same split as the rest of the schema.
`social_watches` is per tenant -- what one business asked to watch.
`social_posts` is a public fact stored once and deduplicated on the
canonicalised URL, holding a bounded excerpt rather than the post body.
`social_findings` is the private reading of one post for one business, with
the collected columns and the written columns kept apart.
`social_collection_runs` records every pass, including the ones a platform
refused, because a source that silently stops is indistinguishable from a
quiet market.

There is no column anywhere for likes, shares, views or follower counts.
None of the compliant interfaces supply them, so a column for them could
only ever be filled by guessing.

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0007_social_intelligence"
down_revision: str | None = "0006_groq_intelligence"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "social_watches",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("platform", sa.String(64), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "channel",
                "hashtag",
                "feed",
                "query",
                "link",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="socialwatchkind",
            ),
            nullable=False,
        ),
        sa.Column("value", sa.String(500), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "origin",
            sa.Enum(
                "config",
                "manual",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="socialwatchorigin",
            ),
            nullable=False,
        ),
        sa.Column("subject", sa.String(200), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("disabled_reason", sa.String(400), nullable=True),
        sa.Column("last_collected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False),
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
            name="fk_social_watches_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_social_watches"),
        sa.UniqueConstraint("business_id", "platform", "value", name="uq_social_watches_target"),
    )
    op.create_index("ix_social_watches_business", "social_watches", ["business_id", "enabled"])

    op.create_table(
        "social_posts",
        sa.Column("platform", sa.String(64), nullable=False),
        sa.Column("method", sa.String(32), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("url_hash", sa.String(64), nullable=False),
        sa.Column("external_id", sa.String(190), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column("language", sa.String(8), nullable=True),
        sa.Column("author_name", sa.String(200), nullable=True),
        sa.Column("author_handle", sa.String(200), nullable=True),
        sa.Column("source_name", sa.String(200), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "collected_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("discovered_by_watch_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["discovered_by_watch_id"],
            ["social_watches.id"],
            name="fk_social_posts_discovered_by_watch_id_social_watches",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_social_posts"),
        sa.UniqueConstraint("url_hash", name="uq_social_posts_url_hash"),
    )
    op.create_index(
        "ix_social_posts_platform_collected", "social_posts", ["platform", "collected_at"]
    )
    op.create_index("ix_social_posts_posted", "social_posts", ["posted_at"])

    op.create_table(
        "social_findings",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("post_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("watch_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("platform", sa.String(64), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("category", sa.String(48), nullable=False),
        sa.Column(
            "sentiment",
            sa.Enum(
                "positive",
                "negative",
                "mixed",
                "neutral",
                "unclear",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="socialsentiment",
            ),
            nullable=False,
        ),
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
        sa.Column("importance", sa.Float(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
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
        sa.Column("business_impact", sa.Text(), nullable=True),
        sa.Column("recommended_action", sa.Text(), nullable=True),
        sa.Column("assumptions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("subject", sa.String(200), nullable=True),
        sa.Column("location", sa.String(120), nullable=True),
        sa.Column("producer", sa.String(64), nullable=False),
        sa.Column("model", sa.String(64), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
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
            ["watch_id"],
            ["social_watches.id"],
            name="fk_social_findings_watch_id_social_watches",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name="fk_social_findings_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["post_id"],
            ["social_posts.id"],
            name="fk_social_findings_post_id_social_posts",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_social_findings"),
        sa.UniqueConstraint("business_id", "post_id", name="uq_social_findings_pair"),
    )
    op.create_index(
        "ix_social_findings_business_created", "social_findings", ["business_id", "created_at"]
    )
    op.create_index(
        "ix_social_findings_importance", "social_findings", ["business_id", "importance"]
    )

    op.create_table(
        "social_collection_runs",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("watch_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("platform", sa.String(64), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("items_seen", sa.Integer(), nullable=False),
        sa.Column("items_new", sa.Integer(), nullable=False),
        sa.Column("items_duplicate", sa.Integer(), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("note", sa.String(400), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["watch_id"],
            ["social_watches.id"],
            name="fk_social_collection_runs_watch_id_social_watches",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name="fk_social_collection_runs_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_social_collection_runs"),
    )
    op.create_index(
        "ix_social_runs_business", "social_collection_runs", ["business_id", "started_at"]
    )
    op.create_index(
        "ix_social_runs_platform_started", "social_collection_runs", ["platform", "started_at"]
    )


def downgrade() -> None:
    for index, table in (
        ("ix_social_runs_business", "social_collection_runs"),
        ("ix_social_runs_platform_started", "social_collection_runs"),
        ("ix_social_findings_importance", "social_findings"),
        ("ix_social_findings_business_created", "social_findings"),
        ("ix_social_posts_posted", "social_posts"),
        ("ix_social_posts_platform_collected", "social_posts"),
        ("ix_social_watches_business", "social_watches"),
    ):
        op.drop_index(index, table_name=table)

    # Dependency order: findings and runs point at posts and watches.
    for table in (
        "social_collection_runs",
        "social_findings",
        "social_posts",
        "social_watches",
    ):
        op.drop_table(table)
