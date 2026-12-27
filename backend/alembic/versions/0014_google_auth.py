"""Add Google account linking and profile onboarding flag."""

import sqlalchemy as sa

from alembic import op

revision = "0014_google_auth"
down_revision = "0013_simulated_transactions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("google_sub", sa.String(255), nullable=True))
        batch.create_index("ix_users_google_sub", ["google_sub"], unique=True)
    with op.batch_alter_table("user_profiles") as batch:
        batch.add_column(
            sa.Column(
                "onboarding_completed",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("user_profiles") as batch:
        batch.drop_column("onboarding_completed")
    with op.batch_alter_table("users") as batch:
        batch.drop_index("ix_users_google_sub")
        batch.drop_column("google_sub")
