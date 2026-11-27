from alembic import op
import sqlalchemy as sa


revision = "088"
down_revision = "087"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("plans", "white_lists_enabled")


def downgrade() -> None:
    op.add_column(
        "plans",
        sa.Column("white_lists_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
