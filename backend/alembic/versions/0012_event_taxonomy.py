"""Business-event taxonomy: the second classification axis.

`events.event_type` already records what happened, but in the *industry's*
vocabulary: the same price move is `input_price_change` under construction,
`commodity_price_change` under agriculture and `fuel_price_change` under
fuel. Those keys are useful inside an industry and useless across the
archive, so nothing could answer "show me every supply disruption" or fire an
alert on one.

`event_taxonomy_key` is that axis. It comes from `config/event_taxonomy.yaml`
and is filled either by the hand-written mapping each category event-type now
declares, or by a scanner over the taxonomy's own phrases when an article
matched an industry but none of its event vocabulary.

Three decisions worth recording:

* **Nullable, with no default.** An article the classifier cannot place is
  left null rather than filed under a catch-all. A catch-all bucket would be
  the largest one within a week and would read as a classification.
* **`event_taxonomy_evidence` is JSONB, not text.** It holds the route that
  decided (`industry_map` or `phrases`) and the phrases that matched, which
  is what makes the classification checkable from the row. Same contract as
  `matched_keywords` beside it.
* **The key is copied onto `insights` rather than joined.** `insights.event_id`
  is nullable and is set to NULL when an event is deleted, and a consolidated
  insight absorbs several events while keeping one `event_id`. Filtering
  through the join would therefore lose rows that are correctly classified.
  The denormalised copy is also what the search facets count, on every query.

No backfill. The classifier runs over stored articles on the next tagging
pass, and an insight built before this migration keeps a null key until the
events behind it are re-tagged. Writing a backfill here would mean embedding
a copy of the phrase table in a migration, which would then drift from the
YAML the moment either changed.

Revision ID: 0012
Revises: 0011
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0012_event_taxonomy"
down_revision: str | None = "0011_forecast_accuracy"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("events", sa.Column("event_taxonomy_key", sa.String(length=64), nullable=True))
    # NOT NULL on a populated table needs a default for the existing rows,
    # and the model declares none -- so it is dropped again immediately,
    # leaving the column the schema-drift test expects.
    op.add_column(
        "events",
        sa.Column(
            "event_taxonomy_evidence",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.alter_column("events", "event_taxonomy_evidence", server_default=None)
    op.create_index("ix_events_taxonomy_key", "events", ["event_taxonomy_key"], unique=False)

    op.add_column("insights", sa.Column("event_taxonomy_key", sa.String(length=64), nullable=True))
    op.create_index(
        "ix_insights_taxonomy_published",
        "insights",
        ["event_taxonomy_key", "published_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_insights_taxonomy_published", table_name="insights")
    op.drop_column("insights", "event_taxonomy_key")
    op.drop_index("ix_events_taxonomy_key", table_name="events")
    op.drop_column("events", "event_taxonomy_evidence")
    op.drop_column("events", "event_taxonomy_key")
