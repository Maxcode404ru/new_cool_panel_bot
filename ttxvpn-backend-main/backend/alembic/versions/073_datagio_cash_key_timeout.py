from alembic import op
import sqlalchemy as sa


revision = "073"
down_revision = "072"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payment_provider_settings", sa.Column("payment_timeout_minutes", sa.Integer(), nullable=True))
    op.add_column("payments", sa.Column("provider_expires_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("payments", "provider_expires_at")
    op.drop_column("payment_provider_settings", "payment_timeout_minutes")
