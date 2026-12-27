"""Dedupe group_order_items and add unique constraint on (member_id, dish_id)."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010_group_item_unique"
down_revision: str | None = "0009_group_order_revision"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, member_id, dish_id, quantity, unit_price_paise "
            "FROM group_order_items ORDER BY created_at ASC, id ASC"
        )
    ).mappings().all()
    kept: dict[tuple[str, str], dict[str, object]] = {}
    to_delete: list[str] = []
    for row in rows:
        key = (str(row["member_id"]), str(row["dish_id"]))
        if key not in kept:
            kept[key] = {
                "id": str(row["id"]),
                "quantity": int(row["quantity"]),
                "unit_price_paise": int(row["unit_price_paise"]),
            }
        else:
            prev = kept[key]
            prev["quantity"] = int(prev["quantity"]) + int(row["quantity"])  # type: ignore[arg-type]
            prev["unit_price_paise"] = int(row["unit_price_paise"])
            to_delete.append(str(row["id"]))

    for dup_id in to_delete:
        bind.execute(sa.text("DELETE FROM group_order_items WHERE id = :id"), {"id": dup_id})
    for entry in kept.values():
        qty = int(entry["quantity"])  # type: ignore[arg-type]
        unit = int(entry["unit_price_paise"])  # type: ignore[arg-type]
        bind.execute(
            sa.text(
                "UPDATE group_order_items "
                "SET quantity = :qty, line_total_paise = :total "
                "WHERE id = :id"
            ),
            {"qty": qty, "total": qty * unit, "id": entry["id"]},
        )

    with op.batch_alter_table("group_order_items") as batch_op:
        batch_op.create_unique_constraint(
            "uq_group_item_member_dish", ["member_id", "dish_id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("group_order_items") as batch_op:
        batch_op.drop_constraint("uq_group_item_member_dish", type_="unique")
