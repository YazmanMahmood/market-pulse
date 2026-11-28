"""Intelligence, billing and analyst tables.

Adds the layer the product is actually read through: classified insights and
their per-business matches, daily recommendations, market indicator series,
alerts and preferences, subscription plans with usage counters, and analyst
conversations.

`insights.origin` separates live intelligence from the clearly-labelled sample
rows used before ingestion exists, so nothing fabricated can be mistaken for
real in a query or in the UI.

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0002_intelligence"
down_revision: str | None = "0001_initial"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "market_indicators",
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("label_ur", sa.String(120), nullable=True),
        sa.Column(
            "kind",
            sa.Enum(
                "fx",
                "fuel",
                "inflation",
                "policy_rate",
                "commodity",
                native_enum=False,
                length=24,
                validate_strings=True,
                create_constraint=True,
                name="indicatorkind",
            ),
            nullable=False,
        ),
        sa.Column("unit", sa.String(32), nullable=False),
        sa.Column("category_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("source_name", sa.String(200), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("is_live", sa.Boolean(), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_market_indicators"),
        sa.UniqueConstraint("key", name="uq_market_indicators_key"),
    )

    op.create_table(
        "indicator_values",
        sa.Column("indicator_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("observed_on", sa.Date(), nullable=False),
        sa.Column("value", sa.Numeric(precision=16, scale=4), nullable=False),
        sa.Column(
            "origin",
            sa.Enum(
                "live",
                "sample",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="dataorigin",
            ),
            nullable=False,
        ),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["indicator_id"],
            ["market_indicators.id"],
            name="fk_indicator_values_indicator_id_market_indicators",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_indicator_values"),
        sa.UniqueConstraint("indicator_id", "observed_on", name="uq_indicator_values_day"),
    )
    op.create_index(
        "ix_indicator_values_series", "indicator_values", ["indicator_id", "observed_on"]
    )

    op.create_table(
        "plans",
        sa.Column(
            "tier",
            sa.Enum(
                "free",
                "growth",
                "business",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="plantier",
            ),
            nullable=False,
        ),
        sa.Column("label", sa.String(64), nullable=False),
        sa.Column("description", sa.String(300), nullable=False),
        sa.Column("price_pkr_monthly", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("max_competitors", sa.Integer(), nullable=True),
        sa.Column("max_analyst_queries_daily", sa.Integer(), nullable=True),
        sa.Column("max_alerts_daily", sa.Integer(), nullable=True),
        sa.Column("history_days", sa.Integer(), nullable=True),
        sa.Column("features", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_plans"),
        sa.UniqueConstraint("tier", name="uq_plans_tier"),
    )

    op.create_table(
        "subscriptions",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "trialing",
                "active",
                "past_due",
                "cancelled",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="subscriptionstatus",
            ),
            nullable=False,
        ),
        sa.Column("current_period_end", sa.Date(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("provider", sa.String(32), nullable=True),
        sa.Column("provider_ref", sa.String(120), nullable=True),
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
            ["plan_id"], ["plans.id"], name="fk_subscriptions_plan_id_plans", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name="fk_subscriptions_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_subscriptions"),
        sa.UniqueConstraint("business_id", name="uq_subscriptions_business_id"),
    )

    op.create_table(
        "usage_counters",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("metric", sa.String(64), nullable=False),
        sa.Column("for_date", sa.Date(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name="fk_usage_counters_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_usage_counters"),
        sa.UniqueConstraint("business_id", "metric", "for_date", name="uq_usage_counters_day"),
    )
    op.create_index("ix_usage_counters_lookup", "usage_counters", ["business_id", "for_date"])

    op.create_table(
        "insights",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "category",
            sa.Enum(
                "opportunity",
                "risk",
                "market_trend",
                "regulatory_update",
                "competitor_update",
                "cost_change",
                "industry_intel",
                native_enum=False,
                length=32,
                validate_strings=True,
                create_constraint=True,
                name="insightcategory",
            ),
            nullable=False,
        ),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("why_it_matters", sa.Text(), nullable=True),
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
        sa.Column("source_name", sa.String(200), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("category_key", sa.String(64), nullable=True),
        sa.Column("region_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("input_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("opportunity_deadline", sa.Date(), nullable=True),
        sa.Column("opportunity_reference", sa.String(120), nullable=True),
        sa.Column("estimated_value_pkr", sa.Numeric(precision=16, scale=2), nullable=True),
        sa.Column("financial_impact_note", sa.Text(), nullable=True),
        sa.Column("recommended_actions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "origin",
            sa.Enum(
                "live",
                "sample",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="dataorigin",
            ),
            nullable=False,
        ),
        sa.Column("producer", sa.String(64), nullable=False),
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
            name="fk_insights_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["event_id"], ["events.id"], name="fk_insights_event_id_events", ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_insights"),
    )
    op.create_index("ix_insights_business", "insights", ["business_id"])
    op.create_index("ix_insights_category_published", "insights", ["category", "published_at"])

    op.create_table(
        "insight_matches",
        sa.Column("insight_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("relevance", sa.Float(), nullable=False),
        sa.Column("reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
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
            name="fk_insight_matches_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["insight_id"],
            ["insights.id"],
            name="fk_insight_matches_insight_id_insights",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_insight_matches"),
        sa.UniqueConstraint("insight_id", "business_id", name="uq_insight_matches_pair"),
    )
    op.create_index(
        "ix_insight_matches_business_relevance", "insight_matches", ["business_id", "relevance"]
    )

    op.create_table(
        "recommendations",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("for_date", sa.Date(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("insight_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "origin",
            sa.Enum(
                "live",
                "sample",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="dataorigin",
            ),
            nullable=False,
        ),
        sa.Column("producer", sa.String(64), nullable=False),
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
            name="fk_recommendations_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_recommendations"),
    )
    op.create_index(
        "ix_recommendations_business_date", "recommendations", ["business_id", "for_date"]
    )

    op.create_table(
        "alert_preferences",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "channel",
            sa.Enum(
                "in_app",
                "email",
                "whatsapp",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="alertchannel",
            ),
            nullable=False,
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "min_impact",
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
        sa.Column("categories", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("destination", sa.String(200), nullable=True),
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
            name="fk_alert_preferences_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_alert_preferences"),
        sa.UniqueConstraint("business_id", "channel", name="uq_alert_preferences_channel"),
    )

    op.create_table(
        "alerts",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("insight_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "channel",
            sa.Enum(
                "in_app",
                "email",
                "whatsapp",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="alertchannel",
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "sent",
                "read",
                "dismissed",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="alertstatus",
            ),
            nullable=False,
        ),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_reason", sa.String(300), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name="fk_alerts_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["insight_id"],
            ["insights.id"],
            name="fk_alerts_insight_id_insights",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_alerts"),
    )
    op.create_index("ix_alerts_business_status", "alerts", ["business_id", "status"])

    op.create_table(
        "conversations",
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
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
            name="fk_conversations_business_id_businesses",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_conversations"),
    )
    op.create_index("ix_conversations_business", "conversations", ["business_id"])

    op.create_table(
        "chat_messages",
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "user",
                "assistant",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="messagerole",
            ),
            nullable=False,
        ),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("citations", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("insufficient_evidence", sa.Boolean(), nullable=False),
        sa.Column("model", sa.String(64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name="fk_chat_messages_conversation_id_conversations",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_chat_messages"),
    )
    op.create_index(
        "ix_chat_messages_conversation", "chat_messages", ["conversation_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_table("chat_messages")
    op.drop_table("conversations")
    op.drop_table("alerts")
    op.drop_table("alert_preferences")
    op.drop_table("recommendations")
    op.drop_table("insight_matches")
    op.drop_table("insights")
    op.drop_table("usage_counters")
    op.drop_table("subscriptions")
    op.drop_table("plans")
    op.drop_table("indicator_values")
    op.drop_table("market_indicators")
