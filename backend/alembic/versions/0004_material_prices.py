"""Construction material and machinery prices, with history.

Append-only observations keyed to a product identity, so a price series can
be reconstructed and a movement (increased / decreased / unchanged) computed
against the previous observation of the *same* brand, specification, unit and
city rather than against a different product that happens to share a name.

`uq_material_prices_observation` is what keeps a daily poll from growing the
table: re-reading an unchanged page produces the same content hash and the
insert is skipped.

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0004_material_prices"
down_revision: str | None = "0003_llm_analyst"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "material_products",
        sa.Column("category", sa.String(48), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("brand", sa.String(120), nullable=True),
        sa.Column("specification", sa.String(200), nullable=True),
        sa.Column("unit", sa.String(64), nullable=False),
        sa.Column("city", sa.String(64), nullable=False),
        sa.Column("identity_key", sa.String(512), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("identity_key"),
    )
    op.create_index("ix_material_products_category", "material_products", ["category"])
    op.create_index("ix_material_products_city", "material_products", ["city"])
    op.create_index("ix_material_products_brand", "material_products", ["brand"])

    op.create_table(
        "material_prices",
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("price", sa.Numeric(16, 4), nullable=False),
        sa.Column("price_low", sa.Numeric(16, 4), nullable=True),
        sa.Column("price_high", sa.Numeric(16, 4), nullable=True),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column(
            "price_type",
            sa.Enum(
                "manufacturer_list",
                "market_rate",
                "aggregated_range",
                "government_schedule",
                "supplier_quote",
                "rental_rate",
                name="pricetype",
                native_enum=False,
                validate_strings=True,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "verification",
            sa.Enum(
                "primary",
                "aggregator",
                "unverified",
                name="priceverification",
                native_enum=False,
                validate_strings=True,
                create_constraint=True,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("supplier", sa.String(200), nullable=True),
        sa.Column("source_name", sa.String(200), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("upstream_attribution", sa.String(300), nullable=True),
        sa.Column("published_on", sa.Date(), nullable=True),
        sa.Column("published_text", sa.String(64), nullable=True),
        sa.Column(
            "collected_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("previous_price", sa.Numeric(16, 4), nullable=True),
        sa.Column("previous_observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("price_difference", sa.Numeric(16, 4), nullable=True),
        sa.Column("percent_change", sa.Numeric(10, 4), nullable=True),
        sa.Column(
            "movement",
            sa.Enum(
                "increased",
                "decreased",
                "unchanged",
                "new_record",
                name="pricemovement",
                native_enum=False,
                validate_strings=True,
                create_constraint=True,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column(
            "origin",
            sa.Enum(
                "live",
                "sample",
                native_enum=False,
                validate_strings=True,
                create_constraint=True,
                length=16,
                name="dataorigin",
            ),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["product_id"], ["material_products.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("product_id", "content_hash", name="uq_material_prices_observation"),
    )
    op.create_index(
        "ix_material_prices_product_time", "material_prices", ["product_id", "collected_at"]
    )
    op.create_index("ix_material_prices_movement", "material_prices", ["movement"])
    op.create_index("ix_material_prices_collected", "material_prices", ["collected_at"])


def downgrade() -> None:
    op.drop_index("ix_material_prices_collected", table_name="material_prices")
    op.drop_index("ix_material_prices_movement", table_name="material_prices")
    op.drop_index("ix_material_prices_product_time", table_name="material_prices")
    op.drop_table("material_prices")
    op.drop_index("ix_material_products_brand", table_name="material_products")
    op.drop_index("ix_material_products_city", table_name="material_products")
    op.drop_index("ix_material_products_category", table_name="material_products")
    op.drop_table("material_products")
