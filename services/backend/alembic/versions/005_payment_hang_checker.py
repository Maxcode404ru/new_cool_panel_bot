from alembic import op
import sqlalchemy as sa

revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("completed_at", sa.DateTime(timezone=True)))
    op.add_column("payments", sa.Column("confirmation_method", sa.String(32)))
    op.add_column("payments", sa.Column("last_checked_at", sa.DateTime(timezone=True)))
    op.add_column(
        "payments",
        sa.Column("check_count", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("payments", "check_count")
    op.drop_column("payments", "last_checked_at")
    op.drop_column("payments", "confirmation_method")
    op.drop_column("payments", "completed_at")
