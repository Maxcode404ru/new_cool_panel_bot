from alembic import op
import sqlalchemy as sa

revision = "014"
down_revision = "013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("plan_period_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_payments_plan_period_id", "payments", "plan_periods", ["plan_period_id"], ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_payments_plan_period_id", "payments", type_="foreignkey")
    op.drop_column("payments", "plan_period_id")
