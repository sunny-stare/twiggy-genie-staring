"""Add 0007_favorites saved_dishes table."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007_favorites"
down_revision: str | None = "0006_group_orders"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "saved_dishes",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=64),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dish_id",
            sa.String(length=32),
            sa.ForeignKey("dishes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "dish_id", name="uq_saved_dish_user_dish"),
    )
    op.create_index("ix_saved_dishes_user_id", "saved_dishes", ["user_id"])
    op.create_index("ix_saved_dishes_dish_id", "saved_dishes", ["dish_id"])


def downgrade() -> None:
    op.drop_index("ix_saved_dishes_dish_id", table_name="saved_dishes")
    op.drop_index("ix_saved_dishes_user_id", table_name="saved_dishes")
    op.drop_table("saved_dishes")
