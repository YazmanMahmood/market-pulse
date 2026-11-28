"""Structured financial-impact estimates from the LLM analyst.

`insights.financial_impact_note` already held the analyst's prose. This adds
the structured form beside it: direction, magnitude band, and the assumptions
the estimate rests on.

It is a separate column rather than extra keys inside `evidence` because the
two mean different things. `evidence` is what was *collected* -- a publisher,
a headline, a URL. This is what was *inferred*, and the product's rule is
that the two never share a container and never render alike. Rows produced by
the rules analyser leave it null.

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003_llm_analyst"
down_revision: str | None = "0002_intelligence"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "insights",
        sa.Column("financial_impact", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    # The feed filters to analysed rows constantly ("show me what the analyst
    # has looked at"), and producer is low-cardinality, so this stays small.
    op.create_index("ix_insights_producer", "insights", ["producer"])


def downgrade() -> None:
    op.drop_index("ix_insights_producer", table_name="insights")
    op.drop_column("insights", "financial_impact")
