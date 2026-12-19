from alembic import op
import sqlalchemy as sa


revision = "086"
down_revision = "085"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("provider_dispute_status", sa.String(length=32), nullable=True))
    op.add_column("payments", sa.Column("provider_dispute_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("subscription_frozen_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("subscription_frozen_seconds", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "subscription_frozen_seconds")
    op.drop_column("users", "subscription_frozen_at")
    op.drop_column("payments", "provider_dispute_at")
    op.drop_column("payments", "provider_dispute_status")
