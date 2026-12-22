"""M2.2 order lifecycle columns: due times, cancellation, delivery timestamps, version.

Revision ID: 0004_order_lifecycle
Revises: 0003_checkout_and_orders
Create Date: 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_order_lifecycle"
down_revision: str | None = "0003_checkout_and_orders"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "orders",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "orders",
        sa.Column("next_transition_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "orders",
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "orders",
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "orders",
        sa.Column("cancellation_reason", sa.String(length=255), nullable=True),
    )
    op.create_index("ix_orders_next_transition_at", "orders", ["next_transition_at"])


def downgrade() -> None:
    op.drop_index("ix_orders_next_transition_at", table_name="orders")
    op.drop_column("orders", "cancellation_reason")
    op.drop_column("orders", "delivered_at")
    op.drop_column("orders", "cancelled_at")
    op.drop_column("orders", "next_transition_at")
    op.drop_column("orders", "version")
