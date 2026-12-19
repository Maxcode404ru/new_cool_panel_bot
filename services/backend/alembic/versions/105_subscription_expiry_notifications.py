from alembic import op
import sqlalchemy as sa


revision = "105"
down_revision = "104"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "subscription_expiry_notifications",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("threshold_days", sa.Integer(), nullable=False),
        sa.Column("expires_on", sa.Date(), nullable=False),
        sa.Column(
            "sent_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "threshold_days",
            "expires_on",
            name="uq_subscription_expiry_notification",
        ),
    )
    op.create_index(
        "ix_subscription_expiry_notifications_user_id",
        "subscription_expiry_notifications",
        ["user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_subscription_expiry_notifications_user_id",
        table_name="subscription_expiry_notifications",
    )
    op.drop_table("subscription_expiry_notifications")
