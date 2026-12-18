from alembic import op
import sqlalchemy as sa

revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("current_plan_name", sa.String(128)))
    op.add_column(
        "users",
        sa.Column("notifications_muted", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("users", "notifications_muted")
    op.drop_column("users", "current_plan_name")
