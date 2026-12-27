"""Persist personal checkout pricing on confirmations and orders."""

import sqlalchemy as sa

from alembic import op

revision = "0011_checkout_pricing"
down_revision = "0010_group_item_unique"
branch_labels = None
depends_on = None

_COMPONENTS = ("delivery_fee_paise", "platform_fee_paise", "tax_paise", "delivery_fee_estimated")


def upgrade() -> None:
    for table in ("order_confirmations", "orders"):
        for name in _COMPONENTS:
            column_type = sa.Boolean() if name == "delivery_fee_estimated" else sa.Integer()
            op.add_column(table, sa.Column(name, column_type, nullable=True))


def downgrade() -> None:
    for table in ("orders", "order_confirmations"):
        for name in reversed(_COMPONENTS):
            op.drop_column(table, name)
