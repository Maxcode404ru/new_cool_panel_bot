from alembic import op
import sqlalchemy as sa


revision = "092"
down_revision = "091"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "subscription_abuse_alerts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("ip_count", sa.Integer(), nullable=False),
        sa.Column("device_limit", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="open", nullable=False),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("action", sa.String(length=32), nullable=True),
        sa.Column("action_by_telegram_id", sa.BigInteger(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_subscription_abuse_alerts_status", "subscription_abuse_alerts", ["status", "detected_at"])
    op.create_index("ix_subscription_abuse_alerts_user_id", "subscription_abuse_alerts", ["user_id"])
    op.create_index(
        "uq_subscription_abuse_alerts_open_user",
        "subscription_abuse_alerts",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )


def downgrade() -> None:
    op.drop_index("uq_subscription_abuse_alerts_open_user", table_name="subscription_abuse_alerts")
    op.drop_index("ix_subscription_abuse_alerts_user_id", table_name="subscription_abuse_alerts")
    op.drop_index("ix_subscription_abuse_alerts_status", table_name="subscription_abuse_alerts")
    op.drop_table("subscription_abuse_alerts")
