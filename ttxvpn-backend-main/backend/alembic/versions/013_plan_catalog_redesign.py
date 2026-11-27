from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "013"
down_revision = "012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("plans", "device_limit", new_column_name="device_limit_default")

    op.add_column("plans", sa.Column("plan_type", sa.String(16), nullable=False, server_default="periodic"))
    op.add_column("plans", sa.Column("name_ru", sa.String(128), nullable=True))
    op.add_column("plans", sa.Column("name_en", sa.String(128), nullable=True))
    op.add_column("plans", sa.Column("description_ru", sa.String(512), nullable=True))
    op.add_column("plans", sa.Column("description_en", sa.String(512), nullable=True))
    op.add_column("plans", sa.Column("device_limit_max", sa.Integer(), nullable=True))
    op.add_column("plans", sa.Column("device_addon_price_per_30_days", sa.Numeric(12, 2), nullable=True))
    op.add_column(
        "plans",
        sa.Column("traffic_addon_enabled", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column("plans", sa.Column("traffic_addon_price_per_gb", sa.Numeric(12, 2), nullable=True))
    op.add_column("plans", sa.Column("traffic_reset_mode", sa.String(32), nullable=True))
    op.add_column("plans", sa.Column("daily_price", sa.Numeric(12, 2), nullable=True))
    op.add_column("plans", sa.Column("trial_days", sa.Integer(), nullable=True))
    op.add_column("plans", sa.Column("trial_carry_over_enabled", sa.Boolean(), nullable=True))
    op.add_column(
        "plans",
        sa.Column(
            "squad_ids",
            postgresql.ARRAY(sa.String()),
            nullable=False,
            server_default="{}",
        ),
    )

    op.execute("UPDATE plans SET name_ru = name, name_en = name")
    op.alter_column("plans", "name_ru", nullable=False)
    op.alter_column("plans", "name_en", nullable=False)

    op.create_table(
        "plan_periods",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("plan_id", sa.Integer(), sa.ForeignKey("plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("duration_days", sa.Integer(), nullable=False),
        sa.Column("price", sa.Numeric(12, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_plan_periods_plan_id", "plan_periods", ["plan_id"])

    op.execute(
        "INSERT INTO plan_periods (plan_id, duration_days, price) "
        "SELECT id, duration_days, price FROM plans"
    )


def downgrade() -> None:
    op.drop_index("ix_plan_periods_plan_id", table_name="plan_periods")
    op.drop_table("plan_periods")

    op.drop_column("plans", "squad_ids")
    op.drop_column("plans", "trial_carry_over_enabled")
    op.drop_column("plans", "trial_days")
    op.drop_column("plans", "daily_price")
    op.drop_column("plans", "traffic_reset_mode")
    op.drop_column("plans", "traffic_addon_price_per_gb")
    op.drop_column("plans", "traffic_addon_enabled")
    op.drop_column("plans", "device_addon_price_per_30_days")
    op.drop_column("plans", "device_limit_max")
    op.drop_column("plans", "description_en")
    op.drop_column("plans", "description_ru")
    op.drop_column("plans", "name_en")
    op.drop_column("plans", "name_ru")
    op.drop_column("plans", "plan_type")

    op.alter_column("plans", "device_limit_default", new_column_name="device_limit")
