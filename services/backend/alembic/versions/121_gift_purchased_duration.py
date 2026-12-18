"""Keep the purchased gift duration when a catalog period changes."""

from alembic import op
import sqlalchemy as sa

revision = "121"
down_revision = "120"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("gift_codes", sa.Column("purchased_duration_days", sa.Integer(), nullable=True))
    op.add_column("payments", sa.Column("gift_duration_days", sa.Integer(), nullable=True))
    op.execute("""
        UPDATE gift_codes AS gift
        SET purchased_duration_days = period.duration_days
        FROM plan_periods AS period
        WHERE gift.plan_period_id = period.id
          AND gift.plan_id = period.plan_id
    """)


def downgrade() -> None:
    op.drop_column("payments", "gift_duration_days")
    op.drop_column("gift_codes", "purchased_duration_days")
