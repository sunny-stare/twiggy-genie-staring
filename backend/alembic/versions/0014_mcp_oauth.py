"""Persist MCP OAuth client registrations and grants."""

import sqlalchemy as sa

from alembic import op

revision = "0014_mcp_oauth"
down_revision = "0013_simulated_transactions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mcp_oauth_clients",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("registration", sa.JSON(), nullable=False),
    )
    op.create_table(
        "mcp_oauth_grants",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("client_id", sa.String(64), nullable=False),
        sa.Column("user_id", sa.String(64), nullable=True),
        sa.Column("expires_at", sa.Integer(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["client_id"], ["mcp_oauth_clients.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_mcp_oauth_grants_expires_at", "mcp_oauth_grants", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_mcp_oauth_grants_expires_at", table_name="mcp_oauth_grants")
    op.drop_table("mcp_oauth_grants")
    op.drop_table("mcp_oauth_clients")
