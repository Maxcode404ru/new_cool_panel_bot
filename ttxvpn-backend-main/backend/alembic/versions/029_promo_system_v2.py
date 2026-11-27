from alembic import op
import sqlalchemy as sa

revision = "029"
down_revision = "028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ─── promo_codes ─────────────────────────────────────────────────────────
    op.add_column("promo_codes", sa.Column("promo_type", sa.String(24), nullable=True))
    op.alter_column("promo_codes", "bonus_balance", new_column_name="balance_amount")
    op.alter_column("promo_codes", "bonus_days", new_column_name="subscription_days")
    op.add_column("promo_codes", sa.Column("plan_id", sa.Integer(), sa.ForeignKey("plans.id"), nullable=True))
    op.add_column("promo_codes", sa.Column("plan_duration_days", sa.Integer(), nullable=True))
    op.add_column(
        "promo_codes", sa.Column("discount_plan_id", sa.Integer(), sa.ForeignKey("plans.id"), nullable=True)
    )
    op.add_column("promo_codes", sa.Column("discount_duration_hours", sa.Integer(), nullable=True))

    op.execute(
        """
        UPDATE promo_codes SET promo_type = CASE
            WHEN balance_amount IS NOT NULL THEN 'balance_topup'
            WHEN discount_percent IS NOT NULL THEN 'discount'
            WHEN subscription_days IS NOT NULL THEN 'subscription_days'
            ELSE 'balance_topup'
        END
        """
    )
    op.alter_column("promo_codes", "promo_type", nullable=False)

    op.execute("UPDATE promo_codes SET max_uses = 0 WHERE max_uses IS NULL")
    op.alter_column("promo_codes", "max_uses", nullable=False, server_default="0")

    op.execute("UPDATE promo_codes SET expires_at = now() + interval '10 years' WHERE expires_at IS NULL")
    op.alter_column("promo_codes", "expires_at", nullable=False)

    # ─── users ──────────────────────────────────────────────────────────────
    op.add_column("users", sa.Column("active_discount_percent", sa.Integer(), nullable=True))
    op.add_column(
        "users",
        sa.Column(
            "active_discount_plan_id",
            sa.Integer(),
            sa.ForeignKey("plans.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("users", sa.Column("active_discount_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("active_discount_promo_code", sa.String(64), nullable=True))

    # ─── payments ───────────────────────────────────────────────────────────
    op.add_column("payments", sa.Column("promo_code", sa.String(64), nullable=True))
    op.add_column("payments", sa.Column("promo_type", sa.String(24), nullable=True))
    op.add_column("payments", sa.Column("promo_days", sa.Integer(), nullable=True))
    op.add_column(
        "payments",
        sa.Column("promo_plan_id", sa.Integer(), sa.ForeignKey("plans.id", ondelete="SET NULL"), nullable=True),
    )
    op.add_column("payments", sa.Column("promo_discount_percent", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("payments", "promo_discount_percent")
    op.drop_column("payments", "promo_plan_id")
    op.drop_column("payments", "promo_days")
    op.drop_column("payments", "promo_type")
    op.drop_column("payments", "promo_code")

    op.drop_column("users", "active_discount_promo_code")
    op.drop_column("users", "active_discount_expires_at")
    op.drop_column("users", "active_discount_plan_id")
    op.drop_column("users", "active_discount_percent")

    op.alter_column("promo_codes", "expires_at", nullable=True)
    op.alter_column("promo_codes", "max_uses", nullable=True, server_default=None)
    op.drop_column("promo_codes", "discount_duration_hours")
    op.drop_column("promo_codes", "discount_plan_id")
    op.drop_column("promo_codes", "plan_duration_days")
    op.drop_column("promo_codes", "plan_id")
    op.alter_column("promo_codes", "subscription_days", new_column_name="bonus_days")
    op.alter_column("promo_codes", "balance_amount", new_column_name="bonus_balance")
    op.drop_column("promo_codes", "promo_type")
