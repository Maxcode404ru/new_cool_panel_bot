from alembic import op
import sqlalchemy as sa

revision = "045"
down_revision = "044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("device_addon_pending_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "device_addon_pending_count")
