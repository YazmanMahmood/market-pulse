"""Project announcements, per-business impact, and a richer business profile.

The two new tables encode the multi-tenant rule: `project_announcements` is a
public fact stored once, `project_impacts` is the private reading of that
fact for one business. A motorway is demand for a haulier, competition for a
rival contractor and nothing for a software house, so the assessment cannot
live on the shared row.

The `businesses` columns are what onboarding now asks for beyond the catalog
keys — description, products, customers, suppliers — because the analyst
needs to know what a business actually does, not just which industry file it
was filed under.

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0005_projects_profile"
down_revision: str | None = "0004_material_prices"
branch_labels: str | None = None
depends_on: str | None = None


def _enum(*values: str, name: str, length: int) -> sa.Enum:
    return sa.Enum(
        *values,
        native_enum=False,
        validate_strings=True,
        create_constraint=True,
        length=length,
        name=name,
    )


def upgrade() -> None:
    # --- business profile ---------------------------------------------------
    op.add_column("businesses", sa.Column("description", sa.Text(), nullable=True))
    for column in ("products_services", "target_customers", "suppliers"):
        op.add_column(
            "businesses",
            sa.Column(column, postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        )

    # --- project announcements ---------------------------------------------
    op.create_table(
        "project_announcements",
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("organisation", sa.String(200), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("project_category", sa.String(64), nullable=True),
        sa.Column("city_key", sa.String(64), nullable=True),
        sa.Column("region_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "status",
            _enum(
                "announced",
                "proposed",
                "approved",
                "tendered",
                "under_construction",
                "completed",
                "unknown",
                name="projectstatus",
                length=24,
            ),
            nullable=False,
        ),
        sa.Column("announced_on", sa.Date(), nullable=True),
        sa.Column("investment_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("investment_currency", sa.String(8), nullable=True),
        sa.Column("investment_text", sa.String(200), nullable=True),
        sa.Column("size_text", sa.String(200), nullable=True),
        sa.Column("timeline_text", sa.String(200), nullable=True),
        sa.Column("source_name", sa.String(200), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("article_id", sa.Uuid(), nullable=True),
        sa.Column("dedupe_hash", sa.String(64), nullable=False),
        sa.Column(
            "origin",
            _enum("live", "sample", name="dataorigin", length=16),
            nullable=False,
        ),
        sa.Column("producer", sa.String(64), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["article_id"], ["articles.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dedupe_hash"),
    )
    op.create_index(
        "ix_projects_category_announced",
        "project_announcements",
        ["project_category", "announced_on"],
    )
    op.create_index("ix_projects_city", "project_announcements", ["city_key"])
    op.create_index("ix_projects_status", "project_announcements", ["status"])

    # --- per-business impact ------------------------------------------------
    op.create_table(
        "project_impacts",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column(
            "impact",
            _enum("positive", "negative", "mixed", "neutral", name="businessimpact", length=16),
            nullable=False,
        ),
        sa.Column(
            "impact_level",
            _enum("low", "medium", "high", "critical", name="impactlevel", length=16),
            nullable=False,
        ),
        sa.Column("reasoning", sa.Text(), nullable=False),
        sa.Column("affected_operations", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("opportunities", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("risks", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("recommended_actions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("producer", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["project_announcements.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "business_id", name="uq_project_impacts_pair"),
    )
    op.create_index(
        "ix_project_impacts_business", "project_impacts", ["business_id", "impact_level"]
    )


def downgrade() -> None:
    op.drop_index("ix_project_impacts_business", table_name="project_impacts")
    op.drop_table("project_impacts")
    op.drop_index("ix_projects_status", table_name="project_announcements")
    op.drop_index("ix_projects_city", table_name="project_announcements")
    op.drop_index("ix_projects_category_announced", table_name="project_announcements")
    op.drop_table("project_announcements")
    for column in ("suppliers", "target_customers", "products_services", "description"):
        op.drop_column("businesses", column)
