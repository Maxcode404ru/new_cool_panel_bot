from alembic import op
import sqlalchemy as sa


revision = "065"
down_revision = "064"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_payment_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "webhook_base_url",
            sa.String(length=512),
            nullable=False,
            server_default="https://payment.example.com",
        ),
        sa.Column("check_interval_minutes", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("check_max_hours", sa.Integer(), nullable=False, server_default="24"),
        sa.Column("check_cooldown_seconds", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("recreate_cooldown_seconds", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("balance_topup_max_amount", sa.Integer(), nullable=False, server_default="1000000"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column(
            "updated_by_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.execute(
        sa.text(
            "INSERT INTO admin_payment_settings "
            "(id, webhook_base_url, check_interval_minutes, check_max_hours, "
            "check_cooldown_seconds, recreate_cooldown_seconds, balance_topup_max_amount) "
            "VALUES (1, 'https://payment.example.com', 10, 24, 60, 60, 1000000)"
        )
    )

    op.create_table(
        "admin_referral_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("cashback_percent", sa.Numeric(5, 2), nullable=False, server_default="10.00"),
        sa.Column("bonus_min_topup", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("referrer_bonus", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("referred_bonus", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column(
            "updated_by_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.execute(
        sa.text(
            "INSERT INTO admin_referral_settings "
            "(id, cashback_percent, bonus_min_topup, referrer_bonus, referred_bonus) "
            "VALUES (1, 10.00, 100, 30, 30)"
        )
    )

    op.add_column(
        "users",
        sa.Column("referral_cashback_percent_override", sa.Numeric(5, 2), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("referral_bonus_min_topup_override", sa.Integer(), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("referral_referrer_bonus_override", sa.Integer(), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("referral_referred_bonus_override", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "referral_referred_bonus_override")
    op.drop_column("users", "referral_referrer_bonus_override")
    op.drop_column("users", "referral_bonus_min_topup_override")
    op.drop_column("users", "referral_cashback_percent_override")
    op.drop_table("admin_referral_settings")
    op.drop_table("admin_payment_settings")
