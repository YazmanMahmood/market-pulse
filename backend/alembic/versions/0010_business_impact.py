"""Business impact and forecasting.

`event_impacts` holds one estimate per (business, event). It is a separate
table from `intelligence_findings` rather than more columns on it because the
two have different truth values: a finding is what was collected, an impact
is what was projected, and a schema that mixes them invites a UI that mixes
them too.

The money columns are NUMERIC rather than DOUBLE PRECISION: they are currency
amounts that get summed across events for a dashboard total, and binary
floating point is the wrong representation for a figure a person reads as a
total. They are nullable, and a NULL is load-bearing -- it means there was no
turnover on file to compute from, which the API reports as
`estimate_basis = 'no_revenue_baseline'` and the UI renders as "Insufficient
data" rather than as zero.

`supply_links` is one row per affected supplier, route or material, because a
single event commonly touches several and the dashboard has to count and rank
them.

Revision ID: 0010
Revises: 0009
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0010_business_impact"
down_revision: str | None = "0009_shared_rate_limits"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "event_impacts",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("finding_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=True),
        # --- direction and size ---
        sa.Column(
            "direction",
            sa.Enum(
                "positive",
                "negative",
                "neutral",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="eventdirection",
            ),
            nullable=False,
        ),
        sa.Column(
            "severity",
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
        sa.Column(
            "horizon",
            sa.Enum(
                "immediate",
                "short_term",
                "medium_term",
                "long_term",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="impacthorizon",
            ),
            nullable=False,
        ),
        sa.Column("duration_note", sa.String(length=300), nullable=True),
        # --- percentages: the model's, validated and bounded ---
        sa.Column("revenue_pct", sa.Float(), nullable=True),
        sa.Column("revenue_pct_low", sa.Float(), nullable=True),
        sa.Column("revenue_pct_high", sa.Float(), nullable=True),
        sa.Column("profit_pct", sa.Float(), nullable=True),
        sa.Column("operating_cost_pct", sa.Float(), nullable=True),
        sa.Column("supply_chain_pct", sa.Float(), nullable=True),
        # --- money: computed by the backend from the owner's own turnover ---
        sa.Column("revenue_amount_pkr", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("revenue_amount_low_pkr", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("revenue_amount_high_pkr", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("cost_amount_pkr", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column(
            "estimate_basis",
            sa.Enum(
                "owner_revenue",
                "no_revenue_baseline",
                "model_only",
                native_enum=False,
                length=24,
                validate_strings=True,
                create_constraint=True,
                name="estimatebasis",
            ),
            nullable=False,
        ),
        sa.Column("baseline_annual_revenue_pkr", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("baseline_note", sa.String(length=300), nullable=True),
        # --- scenarios, supply chain, reasoning ---
        sa.Column("scenarios", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "supply_status",
            sa.Enum(
                "healthy",
                "watch",
                "strained",
                "disrupted",
                "unknown",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="supplychainstatus",
            ),
            nullable=False,
        ),
        sa.Column("delivery_delay_days", sa.Float(), nullable=True),
        sa.Column("supply_note", sa.Text(), nullable=True),
        sa.Column("reasoning", sa.Text(), nullable=False),
        sa.Column("assumptions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("recommended_actions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("data_gaps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column(
            "analysed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("producer", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["businesses.id"],
            name="fk_event_impacts_business_id_businesses",
            ondelete="CASCADE",
        ),
        # CASCADE, not SET NULL: an impact estimate whose event has gone is
        # uncitable, and an uncitable estimate is exactly what this feature
        # refuses to display.
        sa.ForeignKeyConstraint(
            ["finding_id"],
            ["intelligence_findings.id"],
            name="fk_event_impacts_finding_id_intelligence_findings",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["intelligence_runs.id"],
            name="fk_event_impacts_run_id_intelligence_runs",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_event_impacts"),
        # One estimate per event per business: a re-analysis replaces the row
        # rather than adding a second opinion.
        sa.UniqueConstraint("business_id", "finding_id", name="uq_event_impacts_finding"),
    )
    op.create_index(
        "ix_event_impacts_business_analysed", "event_impacts", ["business_id", "analysed_at"]
    )
    op.create_index(
        "ix_event_impacts_business_direction", "event_impacts", ["business_id", "direction"]
    )

    op.create_table(
        "supply_links",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("impact_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("change_pct", sa.Float(), nullable=True),
        sa.Column("availability", sa.String(length=64), nullable=True),
        sa.Column("delay_days", sa.Float(), nullable=True),
        sa.Column("alternative", sa.String(length=300), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("observed_price_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["impact_id"],
            ["event_impacts.id"],
            name="fk_supply_links_impact_id_event_impacts",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["observed_price_id"],
            ["material_prices.id"],
            name="fk_supply_links_observed_price_id_material_prices",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_supply_links"),
    )
    op.create_index("ix_supply_links_impact", "supply_links", ["impact_id"])


def downgrade() -> None:
    op.drop_index("ix_supply_links_impact", table_name="supply_links")
    op.drop_table("supply_links")
    op.drop_index("ix_event_impacts_business_direction", table_name="event_impacts")
    op.drop_index("ix_event_impacts_business_analysed", table_name="event_impacts")
    op.drop_table("event_impacts")
