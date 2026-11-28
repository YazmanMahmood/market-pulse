"""Groq-driven intelligence: profile, onboarding, configuration, findings, audit.

Six tables. The split between them is the honesty rule in physical form:
`business_profiles` holds what the owner said, `intelligence_configs` holds
what the model decided to watch, `intelligence_findings` keeps the collected
facts in different columns from the written interpretation, and
`ai_tool_calls` records every query the model asked the backend to run, so an
AI conclusion can be traced back to the rows it was drawn from.

`business_profiles.revenue_*` are the envelope-encryption columns for the one
answer in the profile that is genuinely sensitive. The pattern matches
`financial_uploads`: ciphertext, wrapped DEK, nonce and key version together,
AAD-bound to the owning business.

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0006_groq_intelligence"
down_revision: str | None = "0005_projects_profile"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "business_profiles",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("industry", sa.String(200), nullable=True),
        sa.Column("sub_industry", sa.String(200), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("operating_cities", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("operating_regions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("products_services", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("suppliers", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("competitors", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("major_expenses", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("risks", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("goals", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("market_dependencies", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("revenue_sealed", sa.LargeBinary(), nullable=True),
        sa.Column("revenue_key_version", sa.String(16), nullable=True),
        sa.Column("revenue_wrapped_dek", sa.LargeBinary(), nullable=True),
        sa.Column("revenue_nonce", sa.LargeBinary(), nullable=True),
        sa.Column("category_key", sa.String(64), nullable=True),
        sa.Column("category_confidence", sa.Float(), nullable=True),
        sa.Column("category_rationale", sa.Text(), nullable=True),
        sa.Column("skipped_fields", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("completeness", sa.Float(), nullable=False),
        sa.Column("producer", sa.String(64), nullable=False),
        sa.Column("model", sa.String(64), nullable=True),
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
            name="fk_business_profiles_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_business_profiles"),
        sa.UniqueConstraint("business_id", name="uq_business_profiles_business_id"),
    )
    op.create_index("ix_business_profiles_business", "business_profiles", ["business_id"])

    op.create_table(
        "onboarding_sessions",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "active",
                "completed",
                "abandoned",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="onboardingstatus",
            ),
            nullable=False,
        ),
        sa.Column("messages", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("collected", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("skipped_fields", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("turns", sa.Integer(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(64), nullable=True),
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
            name="fk_onboarding_sessions_business_id_businesses",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_onboarding_sessions_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_onboarding_sessions"),
    )
    op.create_index("ix_onboarding_sessions_user", "onboarding_sessions", ["user_id", "status"])

    op.create_table(
        "intelligence_configs",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("category_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("region_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("monitoring_frequency_hours", sa.Integer(), nullable=False),
        sa.Column("producer", sa.String(64), nullable=False),
        sa.Column("model", sa.String(64), nullable=True),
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
            ["profile_id"],
            ["business_profiles.id"],
            name="fk_intelligence_configs_profile_id_business_profiles",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name="fk_intelligence_configs_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_intelligence_configs"),
        sa.UniqueConstraint("business_id", "version", name="uq_intelligence_configs_version"),
    )
    op.create_index(
        "ix_intelligence_configs_active", "intelligence_configs", ["business_id", "is_active"]
    )

    op.create_table(
        "intelligence_runs",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("config_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "running",
                "completed",
                "skipped",
                "failed",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="intelligencerunstatus",
            ),
            nullable=False,
        ),
        sa.Column("trigger", sa.String(32), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tool_calls", sa.Integer(), nullable=False),
        sa.Column("rows_returned", sa.Integer(), nullable=False),
        sa.Column("findings_created", sa.Integer(), nullable=False),
        sa.Column("findings_rejected", sa.Integer(), nullable=False),
        sa.Column("duplicates_skipped", sa.Integer(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("watermarks", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("note", sa.String(400), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["config_id"],
            ["intelligence_configs.id"],
            name="fk_intelligence_runs_config_id_intelligence_configs",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name="fk_intelligence_runs_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_intelligence_runs"),
    )
    op.create_index(
        "ix_intelligence_runs_business_started", "intelligence_runs", ["business_id", "started_at"]
    )
    op.create_index("ix_intelligence_runs_status", "intelligence_runs", ["status"])

    op.create_table(
        "intelligence_findings",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("config_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("what_happened", sa.Text(), nullable=False),
        sa.Column("who_announced", sa.String(300), nullable=True),
        sa.Column("happened_on", sa.Date(), nullable=True),
        sa.Column("source_name", sa.String(200), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("industry", sa.String(120), nullable=True),
        sa.Column("affected_cities", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("why_it_matters", sa.Text(), nullable=False),
        sa.Column("positive_impact", sa.Text(), nullable=True),
        sa.Column("negative_impact", sa.Text(), nullable=True),
        sa.Column("recommended_action", sa.Text(), nullable=True),
        sa.Column("assumptions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("dedupe_hash", sa.String(64), nullable=False),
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
            ["run_id"],
            ["intelligence_runs.id"],
            name="fk_intelligence_findings_run_id_intelligence_runs",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["config_id"],
            ["intelligence_configs.id"],
            name="fk_intelligence_findings_config_id_intelligence_configs",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name="fk_intelligence_findings_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_intelligence_findings"),
        sa.UniqueConstraint("business_id", "dedupe_hash", name="uq_intelligence_findings_dedupe"),
    )
    op.create_index(
        "ix_intelligence_findings_business_created",
        "intelligence_findings",
        ["business_id", "created_at"],
    )
    op.create_index(
        "ix_intelligence_findings_impact", "intelligence_findings", ["business_id", "impact_level"]
    )

    op.create_table(
        "ai_tool_calls",
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("arguments", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("result_count", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(300), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name="fk_ai_tool_calls_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["intelligence_runs.id"],
            name="fk_ai_tool_calls_run_id_intelligence_runs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_ai_tool_calls"),
    )
    op.create_index("ix_ai_tool_calls_business", "ai_tool_calls", ["business_id", "created_at"])
    op.create_index("ix_ai_tool_calls_run", "ai_tool_calls", ["run_id"])


def downgrade() -> None:
    for index, table in (
        ("ix_ai_tool_calls_business", "ai_tool_calls"),
        ("ix_ai_tool_calls_run", "ai_tool_calls"),
        ("ix_intelligence_findings_impact", "intelligence_findings"),
        ("ix_intelligence_findings_business_created", "intelligence_findings"),
        ("ix_intelligence_runs_status", "intelligence_runs"),
        ("ix_intelligence_runs_business_started", "intelligence_runs"),
        ("ix_intelligence_configs_active", "intelligence_configs"),
        ("ix_onboarding_sessions_user", "onboarding_sessions"),
        ("ix_business_profiles_business", "business_profiles"),
    ):
        op.drop_index(index, table_name=table)

    # Dropped in dependency order: findings and tool calls point at runs and
    # configs, which point at profiles.
    for table in (
        "ai_tool_calls",
        "intelligence_findings",
        "intelligence_runs",
        "intelligence_configs",
        "onboarding_sessions",
        "business_profiles",
    ):
        op.drop_table(table)
