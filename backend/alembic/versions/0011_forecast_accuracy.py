"""Forecast accuracy: store predictions so they can be scored against outcomes.

`forecast_checks` is the scorecard. A row is written when an estimate makes a
claim this product can independently check -- today, that a named input's
price will move by a percentage -- and it is filled in later from
`material_prices`, which is append-only and carries a source URL and a
collection timestamp on every row.

Why a separate table rather than columns on `event_impacts`: an impact is
replaced wholesale when an event is re-analysed, and a prediction already
made must survive that. Scoring only the forecasts nobody revisited would
quietly select for the ones that were never questioned.

`supply_link_id` is ON DELETE SET NULL for the same reason. The link row is
deleted and rewritten on every re-analysis; the check outlives it, keeping
`subject` as the verbatim name so a resolved row stays readable.

The unique key is therefore (impact_id, product_id, metric) -- the claim --
rather than the link that expressed it. Keyed on the link, a re-analysis
would file a second pending check for a claim already being tracked, and the
hit rate would later count one prediction twice.

The baseline and observed columns are NUMERIC like the prices they are copied
from, and the error columns are DOUBLE PRECISION because they are derived
percentages rather than currency.

Revision ID: 0011
Revises: 0010
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0011_forecast_accuracy"
down_revision: str | None = "0010_business_impact"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "forecast_checks",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("business_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("impact_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("supply_link_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("product_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("metric", sa.String(length=32), nullable=False),
        sa.Column("subject", sa.String(length=200), nullable=False),
        # --- the prediction ---
        sa.Column("predicted_pct", sa.Float(), nullable=False),
        sa.Column(
            "predicted_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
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
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        # --- what it was measured from (collected) ---
        sa.Column("baseline_price", sa.Numeric(precision=16, scale=4), nullable=True),
        sa.Column("baseline_observed_at", sa.DateTime(timezone=True), nullable=True),
        # --- what happened (collected, filled in on resolution) ---
        sa.Column("observed_price", sa.Numeric(precision=16, scale=4), nullable=True),
        sa.Column("observed_pct", sa.Float(), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=True),
        # --- the score ---
        sa.Column("absolute_error", sa.Float(), nullable=True),
        sa.Column("direction_correct", sa.Boolean(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "resolved",
                "unverifiable",
                native_enum=False,
                length=16,
                validate_strings=True,
                create_constraint=True,
                name="forecastcheckstatus",
            ),
            nullable=False,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(length=300), nullable=True),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["impact_id"], ["event_impacts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["supply_link_id"], ["supply_links.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["product_id"], ["material_products.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("impact_id", "product_id", "metric", name="uq_forecast_checks_claim"),
    )
    op.create_index(
        "ix_forecast_checks_business_status", "forecast_checks", ["business_id", "status"]
    )
    # The resolver's query: pending rows that have come due.
    op.create_index("ix_forecast_checks_due", "forecast_checks", ["status", "due_at"])
    op.create_index(
        "ix_forecast_checks_business_resolved", "forecast_checks", ["business_id", "resolved_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_forecast_checks_business_resolved", table_name="forecast_checks")
    op.drop_index("ix_forecast_checks_due", table_name="forecast_checks")
    op.drop_index("ix_forecast_checks_business_status", table_name="forecast_checks")
    op.drop_table("forecast_checks")
