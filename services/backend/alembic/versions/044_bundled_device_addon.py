from alembic import op
import sqlalchemy as sa

revision = "044"
down_revision = "043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "payments", sa.Column("device_addon_quantity", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column(
        "payments",
        sa.Column("pending_purchase_device_addon_quantity", sa.Integer(), nullable=False, server_default="0"),
    )
    op.alter_column("payments", "device_addon_quantity", server_default=None)
    op.alter_column("payments", "pending_purchase_device_addon_quantity", server_default=None)


def downgrade() -> None:
    op.drop_column("payments", "pending_purchase_device_addon_quantity")
    op.drop_column("payments", "device_addon_quantity")
