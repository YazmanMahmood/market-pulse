"""Watch topics and alert rules: what the owner asked for, in their own words.

Until now everything the platform looked for came from one of two places the
owner cannot edit -- the industry catalog, or the configuration a model
generated from the onboarding conversation. A business with one customer
whose tenders are half its revenue had nowhere to say so, and `alerts` rows
were written by the monitoring agent against a single per-channel threshold
with no way to express "only when it is about diesel in Sindh".

Three tables:

**`watch_topics`** stores both the typed label and the folded `term` the
matcher scans for. Storing both looks redundant and is not: the uniqueness
constraint is on `term`, so changing the normalisation rules later cannot
silently merge two watches an owner deliberately kept apart, and the label
is what gets shown back to them. `origin` repeats the rule
`social_watches` already follows -- a generated row is replaced on the next
configuration rebuild, an owner's row is not.

**`alert_rules`** holds list filters as JSONB, each with the reading that an
empty list does not filter. That is the only interpretation under which a
freshly created rule does something useful rather than nothing, and it is
why `max_per_day` is NOT NULL with a default: a rule with no filters is
"everything at or above `min_impact`", which is a reasonable thing to want
and an unreasonable thing to leave uncapped.

**`alert_deliveries`** records why an alert exists, one row per alert, keyed
uniquely on `alert_id`. It is not columns on `alerts` because three
independent producers write that table -- the monitoring agent, the social
reader and the rule engine -- and only the third has a rule behind it.
Nullable columns on the shared table would invite the other two to fill them
with something plausible. `rule_name` is copied verbatim and `rule_id` is ON
DELETE SET NULL, so an alert stays readable after its rule is renamed or
deleted; the same reasoning as `forecast_checks.subject` in 0011.

Revision ID: 0014
Revises: 0013
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0014_watch_topics_and_alert_rules"
down_revision: str | None = "0013_source_tier"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "watch_topics",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "competitor",
                "supplier",
                "customer",
                "entity",
                "keyword",
                "topic",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="watchkind",
            ),
            nullable=False,
        ),
        sa.Column("label", sa.String(length=160), nullable=False),
        sa.Column("term", sa.String(length=160), nullable=False),
        sa.Column("notify", sa.Boolean(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column(
            "origin",
            sa.Enum(
                "owner",
                "generated",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="watchorigin",
            ),
            nullable=False,
        ),
        sa.Column("last_matched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("match_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "kind", "term", name="uq_watch_topics_term"),
    )
    op.create_index("ix_watch_topics_business", "watch_topics", ["business_id", "active"])

    op.create_table(
        "alert_rules",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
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
        sa.Column("event_taxonomy_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("categories", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("region_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("input_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("requires_watch_topic", sa.Boolean(), nullable=False),
        sa.Column("max_per_day", sa.Integer(), nullable=False),
        sa.Column("last_fired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fired_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", "name", name="uq_alert_rules_name"),
    )
    op.create_index("ix_alert_rules_business", "alert_rules", ["business_id", "enabled"])

    op.create_table(
        "alert_deliveries",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("alert_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("rule_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("rule_name", sa.String(length=120), nullable=False),
        sa.Column("reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["alert_id"], ["alerts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["rule_id"], ["alert_rules.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("alert_id"),
    )
    op.create_index("ix_alert_deliveries_rule", "alert_deliveries", ["rule_id"])


def downgrade() -> None:
    op.drop_index("ix_alert_deliveries_rule", table_name="alert_deliveries")
    op.drop_table("alert_deliveries")
    op.drop_index("ix_alert_rules_business", table_name="alert_rules")
    op.drop_table("alert_rules")
    op.drop_index("ix_watch_topics_business", table_name="watch_topics")
    op.drop_table("watch_topics")
