"""Add nullable address_line column to user_addresses."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008_user_address_line"
down_revision: str | None = "0007_favorites"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_addresses",
        sa.Column("address_line", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("user_addresses", "address_line")
