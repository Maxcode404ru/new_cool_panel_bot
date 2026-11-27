from alembic import op


revision = "082"
down_revision = "081"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE users SET bot_blocked_at = NULL "
        "WHERE telegram_id IS NULL AND bot_blocked_at IS NOT NULL"
    )


def downgrade() -> None:
    pass
