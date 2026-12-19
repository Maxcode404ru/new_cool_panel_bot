from alembic import op
import sqlalchemy as sa


revision = "108"
down_revision = "107"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "payments",
        sa.Column("provider_webhook_delivery_id", sa.String(length=128), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("payments", "provider_webhook_delivery_id")
