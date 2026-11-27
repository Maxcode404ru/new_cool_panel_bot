from alembic import op
import sqlalchemy as sa


revision = "079"
down_revision = "078"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("device_addon_target", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("payments", "device_addon_target")
