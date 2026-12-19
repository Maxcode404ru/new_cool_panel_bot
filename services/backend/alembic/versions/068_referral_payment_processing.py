from alembic import op
import sqlalchemy as sa


revision = "068"
down_revision = "067"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "payments",
        sa.Column("referral_reward_processed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_payments_referral_reconciliation",
        "payments",
        ["status", "referral_reward_processed_at", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_payments_referral_reconciliation", table_name="payments")
    op.drop_column("payments", "referral_reward_processed_at")
