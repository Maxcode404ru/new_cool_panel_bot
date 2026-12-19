from alembic import op
import sqlalchemy as sa


revision = "091"
down_revision = "090"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("traffic_reset_anchor_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("traffic_reset_last_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_users_traffic_reset_anchor",
        "users",
        ["subscription_status", "traffic_reset_anchor_at"],
    )
    op.execute(
        sa.text(
            """
            UPDATE users AS u
            SET traffic_reset_anchor_at = COALESCE(
                (
                    SELECT MIN(p.completed_at)
                    FROM payments AS p
                    WHERE p.user_id = u.id
                      AND p.payment_type = 'subscription'
                      AND p.status = 'completed'
                      AND p.completed_at IS NOT NULL
                ),
                u.created_at
            )
            WHERE u.current_plan_name IS NOT NULL
              AND u.traffic_reset_anchor_at IS NULL
            """
        )
    )


def downgrade() -> None:
    op.drop_index("ix_users_traffic_reset_anchor", table_name="users")
    op.drop_column("users", "traffic_reset_last_at")
    op.drop_column("users", "traffic_reset_anchor_at")
