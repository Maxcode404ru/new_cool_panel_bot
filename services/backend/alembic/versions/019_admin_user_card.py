import sqlalchemy as sa
from alembic import op

revision = "019"
down_revision = "018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("traffic_limit_override_bytes", sa.BigInteger(), nullable=True))
    op.add_column(
        "users",
        sa.Column("traffic_limit_override_permanent", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column("users", sa.Column("device_limit_override", sa.Integer(), nullable=True))
    op.add_column(
        "users",
        sa.Column("device_limit_override_permanent", sa.Boolean(), nullable=False, server_default="false"),
    )

    op.alter_column("payments", "user_id", nullable=True)
    op.drop_constraint("payments_user_id_fkey", "payments", type_="foreignkey")
    op.create_foreign_key(
        "payments_user_id_fkey", "payments", "users", ["user_id"], ["id"], ondelete="SET NULL"
    )

    op.alter_column("referral_earnings", "referrer_id", nullable=True)
    op.alter_column("referral_earnings", "referred_id", nullable=True)
    op.drop_constraint("referral_earnings_referrer_id_fkey", "referral_earnings", type_="foreignkey")
    op.create_foreign_key(
        "referral_earnings_referrer_id_fkey", "referral_earnings", "users",
        ["referrer_id"], ["id"], ondelete="SET NULL",
    )
    op.drop_constraint("referral_earnings_referred_id_fkey", "referral_earnings", type_="foreignkey")
    op.create_foreign_key(
        "referral_earnings_referred_id_fkey", "referral_earnings", "users",
        ["referred_id"], ["id"], ondelete="SET NULL",
    )

    op.drop_constraint("device_aliases_user_id_fkey", "device_aliases", type_="foreignkey")
    op.create_foreign_key(
        "device_aliases_user_id_fkey", "device_aliases", "users", ["user_id"], ["id"], ondelete="CASCADE"
    )
    op.drop_constraint("external_logins_user_id_fkey", "external_logins", type_="foreignkey")
    op.create_foreign_key(
        "external_logins_user_id_fkey", "external_logins", "users", ["user_id"], ["id"], ondelete="CASCADE"
    )
    op.drop_constraint("promo_code_uses_user_id_fkey", "promo_code_uses", type_="foreignkey")
    op.create_foreign_key(
        "promo_code_uses_user_id_fkey", "promo_code_uses", "users", ["user_id"], ["id"], ondelete="CASCADE"
    )

    op.drop_constraint("users_referred_by_id_fkey", "users", type_="foreignkey")
    op.create_foreign_key(
        "users_referred_by_id_fkey", "users", "users", ["referred_by_id"], ["id"], ondelete="SET NULL"
    )


def downgrade() -> None:
    op.drop_constraint("users_referred_by_id_fkey", "users", type_="foreignkey")
    op.create_foreign_key("users_referred_by_id_fkey", "users", "users", ["referred_by_id"], ["id"])

    op.drop_constraint("promo_code_uses_user_id_fkey", "promo_code_uses", type_="foreignkey")
    op.create_foreign_key("promo_code_uses_user_id_fkey", "promo_code_uses", "users", ["user_id"], ["id"])
    op.drop_constraint("external_logins_user_id_fkey", "external_logins", type_="foreignkey")
    op.create_foreign_key("external_logins_user_id_fkey", "external_logins", "users", ["user_id"], ["id"])
    op.drop_constraint("device_aliases_user_id_fkey", "device_aliases", type_="foreignkey")
    op.create_foreign_key("device_aliases_user_id_fkey", "device_aliases", "users", ["user_id"], ["id"])

    op.drop_constraint("referral_earnings_referred_id_fkey", "referral_earnings", type_="foreignkey")
    op.create_foreign_key(
        "referral_earnings_referred_id_fkey", "referral_earnings", "users", ["referred_id"], ["id"]
    )
    op.drop_constraint("referral_earnings_referrer_id_fkey", "referral_earnings", type_="foreignkey")
    op.create_foreign_key(
        "referral_earnings_referrer_id_fkey", "referral_earnings", "users", ["referrer_id"], ["id"]
    )
    op.alter_column("referral_earnings", "referred_id", nullable=False)
    op.alter_column("referral_earnings", "referrer_id", nullable=False)

    op.drop_constraint("payments_user_id_fkey", "payments", type_="foreignkey")
    op.create_foreign_key("payments_user_id_fkey", "payments", "users", ["user_id"], ["id"])
    op.alter_column("payments", "user_id", nullable=False)

    op.drop_column("users", "device_limit_override_permanent")
    op.drop_column("users", "device_limit_override")
    op.drop_column("users", "traffic_limit_override_permanent")
    op.drop_column("users", "traffic_limit_override_bytes")
    op.drop_column("users", "last_activity_at")
