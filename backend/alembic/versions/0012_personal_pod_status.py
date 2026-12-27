"""Track collection status for new personal Pay on Delivery orders."""

import sqlalchemy as sa

from alembic import op

revision = "0012_personal_pod_status"
down_revision = "0011_checkout_pricing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Leave historical orders unclassified because cash collection was not recorded.
    op.add_column("orders", sa.Column("payment_status", sa.String(32), nullable=True))


def downgrade() -> None:
    op.drop_column("orders", "payment_status")
