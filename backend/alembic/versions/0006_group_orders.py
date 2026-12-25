"""Add 0006_group_orders tables for shared-link collaborative group ordering."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006_group_orders"
down_revision: str | None = "0005_agent_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "group_orders",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column(
            "host_user_id",
            sa.String(length=64),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("invite_token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("city", sa.String(length=64), nullable=False),
        sa.Column(
            "restaurant_id",
            sa.String(length=32),
            sa.ForeignKey("restaurants.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("restaurant_name", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="OPEN"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "order_id",
            sa.String(length=64),
            sa.ForeignKey("orders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_group_orders_host_user_id", "group_orders", ["host_user_id"])
    op.create_index("ix_group_orders_status", "group_orders", ["status"])

    op.create_table(
        "group_order_members",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column(
            "group_id",
            sa.String(length=64),
            sa.ForeignKey("group_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(length=64),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("display_label", sa.String(length=80), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("group_id", "user_id", name="uq_group_member_user"),
    )
    op.create_index("ix_group_order_members_group_id", "group_order_members", ["group_id"])
    op.create_index("ix_group_order_members_user_id", "group_order_members", ["user_id"])

    op.create_table(
        "group_order_items",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column(
            "group_id",
            sa.String(length=64),
            sa.ForeignKey("group_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "member_id",
            sa.String(length=64),
            sa.ForeignKey("group_order_members.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(length=64),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dish_id",
            sa.String(length=32),
            sa.ForeignKey("dishes.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("dish_name", sa.String(length=200), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price_paise", sa.Integer(), nullable=False),
        sa.Column("line_total_paise", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity >= 1", name="ck_group_item_qty_positive"),
    )
    op.create_index("ix_group_order_items_group_id", "group_order_items", ["group_id"])


def downgrade() -> None:
    op.drop_index("ix_group_order_items_group_id", table_name="group_order_items")
    op.drop_table("group_order_items")
    op.drop_index("ix_group_order_members_user_id", table_name="group_order_members")
    op.drop_index("ix_group_order_members_group_id", table_name="group_order_members")
    op.drop_table("group_order_members")
    op.drop_index("ix_group_orders_status", table_name="group_orders")
    op.drop_index("ix_group_orders_host_user_id", table_name="group_orders")
    op.drop_table("group_orders")
