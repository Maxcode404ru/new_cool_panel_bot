from alembic import op
import sqlalchemy as sa


revision = "107"
down_revision = "106"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "gift_codes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column(
            "payment_id",
            sa.Integer(),
            sa.ForeignKey("payments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "purchaser_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "plan_id",
            sa.Integer(),
            sa.ForeignKey("plans.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "plan_period_id",
            sa.Integer(),
            sa.ForeignKey("plan_periods.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "device_addon_quantity", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "status", sa.String(length=16), server_default="available", nullable=False
        ),
        sa.Column(
            "activation_payment_id",
            sa.Integer(),
            sa.ForeignKey("payments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "activated_by_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("code", name="uq_gift_codes_code"),
        sa.UniqueConstraint("payment_id", name="uq_gift_codes_payment_id"),
    )
    op.create_index("ix_gift_codes_purchaser_user_id", "gift_codes", ["purchaser_user_id"])
    op.create_index("ix_gift_codes_activated_by_user_id", "gift_codes", ["activated_by_user_id"])
    op.create_index("ix_gift_codes_status", "gift_codes", ["status"])
    op.add_column(
        "payments",
        sa.Column(
            "pending_purchase_is_gift",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
    )
    op.add_column(
        "payments",
        sa.Column(
            "pending_purchase_result_payment_id",
            sa.Integer(),
            sa.ForeignKey("payments.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("payments", "pending_purchase_result_payment_id")
    op.drop_column("payments", "pending_purchase_is_gift")
    op.drop_index("ix_gift_codes_status", table_name="gift_codes")
    op.drop_index("ix_gift_codes_activated_by_user_id", table_name="gift_codes")
    op.drop_index("ix_gift_codes_purchaser_user_id", table_name="gift_codes")
    op.drop_table("gift_codes")
