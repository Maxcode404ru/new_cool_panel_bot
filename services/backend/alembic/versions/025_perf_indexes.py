from alembic import op

revision = "025"
down_revision = "024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_payments_status_provider", "payments", ["status", "provider"])
    op.create_index("ix_users_referred_by_id", "users", ["referred_by_id"])


def downgrade() -> None:
    op.drop_index("ix_users_referred_by_id", table_name="users")
    op.drop_index("ix_payments_status_provider", table_name="payments")
