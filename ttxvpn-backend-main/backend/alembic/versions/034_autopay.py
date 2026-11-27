from alembic import op
import sqlalchemy as sa

revision = "034"
down_revision = "033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("current_plan_period_id", sa.Integer(), sa.ForeignKey("plan_periods.id", ondelete="SET NULL")))
    op.add_column("users", sa.Column("autopay_enabled", sa.Boolean(), nullable=False, server_default="true"))

    op.create_table(
        "autopay_attempts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cycle_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempt_no", sa.SmallInteger(), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("target_expires_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("payment_id", sa.Integer(), sa.ForeignKey("payments.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "cycle_expires_at", "attempt_no", name="uq_autopay_attempt_cycle_slot"),
    )
    op.create_index("ix_autopay_attempts_user_id", "autopay_attempts", ["user_id"])

    op.add_column(
        "payments",
        sa.Column("autopay_attempt_id", sa.Integer(), sa.ForeignKey("autopay_attempts.id", ondelete="SET NULL"), unique=True),
    )


def downgrade() -> None:
    op.drop_column("payments", "autopay_attempt_id")
    op.drop_table("autopay_attempts")
    op.drop_column("users", "autopay_enabled")
    op.drop_column("users", "current_plan_period_id")
