"""Group order final revision: per-member restaurants, confirm gate, Joint/Solo, POD."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009_group_order_revision"
down_revision: str | None = "0008_user_address_line"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("group_orders") as batch_op:
        batch_op.add_column(
            sa.Column("delivery_mode", sa.String(length=16), nullable=False, server_default="JOINT")
        )
        batch_op.add_column(
            sa.Column(
                "payment_method",
                sa.String(length=32),
                nullable=False,
                server_default="PAY_ON_DELIVERY",
            )
        )

    with op.batch_alter_table("group_order_members") as batch_op:
        batch_op.add_column(sa.Column("restaurant_id", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("restaurant_name", sa.String(length=200), nullable=True))
        batch_op.add_column(
            sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(sa.Column("placed_order_id", sa.String(length=64), nullable=True))
        batch_op.create_foreign_key(
            "fk_group_order_members_restaurant_id",
            "restaurants",
            ["restaurant_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_foreign_key(
            "fk_group_order_members_placed_order_id",
            "orders",
            ["placed_order_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("group_order_items") as batch_op:
        batch_op.add_column(sa.Column("restaurant_id", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("restaurant_name", sa.String(length=200), nullable=True))
        batch_op.create_foreign_key(
            "fk_group_order_items_restaurant_id",
            "restaurants",
            ["restaurant_id"],
            ["id"],
            ondelete="RESTRICT",
        )

    with op.batch_alter_table("orders") as batch_op:
        batch_op.add_column(
            sa.Column(
                "payment_method",
                sa.String(length=32),
                nullable=False,
                server_default="PAY_ON_DELIVERY",
            )
        )
        batch_op.add_column(sa.Column("delivery_mode", sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column("group_order_id", sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("orders") as batch_op:
        batch_op.drop_column("group_order_id")
        batch_op.drop_column("delivery_mode")
        batch_op.drop_column("payment_method")

    with op.batch_alter_table("group_order_items") as batch_op:
        batch_op.drop_constraint("fk_group_order_items_restaurant_id", type_="foreignkey")
        batch_op.drop_column("restaurant_name")
        batch_op.drop_column("restaurant_id")

    with op.batch_alter_table("group_order_members") as batch_op:
        batch_op.drop_constraint("fk_group_order_members_placed_order_id", type_="foreignkey")
        batch_op.drop_constraint("fk_group_order_members_restaurant_id", type_="foreignkey")
        batch_op.drop_column("placed_order_id")
        batch_op.drop_column("confirmed_at")
        batch_op.drop_column("restaurant_name")
        batch_op.drop_column("restaurant_id")

    with op.batch_alter_table("group_orders") as batch_op:
        batch_op.drop_column("payment_method")
        batch_op.drop_column("delivery_mode")
