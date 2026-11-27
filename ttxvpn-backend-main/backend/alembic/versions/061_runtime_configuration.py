from alembic import op
import sqlalchemy as sa


revision = "061"
down_revision = "060"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "application_secrets",
        sa.Column("name", sa.String(length=128), primary_key=True),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("ciphertext", sa.Text(), nullable=True),
        sa.Column("key_version", sa.String(length=32), nullable=False, server_default="v1"),
        sa.Column("configured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )

    op.create_table(
        "admin_integration_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("remnawave_url", sa.String(length=512), nullable=True),
        sa.Column("s3_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("s3_url", sa.String(length=512), nullable=True),
        sa.Column("s3_bucket", sa.String(length=256), nullable=True),
        sa.Column("s3_bucket_dir", sa.String(length=256), nullable=False, server_default="ttxvpn-backup"),
        sa.Column("s3_region", sa.String(length=64), nullable=False, server_default="us-east-1"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )

    op.create_table(
        "payment_provider_settings",
        sa.Column("provider", sa.String(length=16), primary_key=True),
        sa.Column("webhook_path", sa.String(length=256), nullable=False),
        sa.Column("description_subscription_ru", sa.Text(), nullable=True),
        sa.Column("description_subscription_en", sa.Text(), nullable=True),
        sa.Column("description_topup_ru", sa.Text(), nullable=True),
        sa.Column("description_topup_en", sa.Text(), nullable=True),
        sa.Column("stars_to_rub_rate", sa.Numeric(10, 4), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )

    conn = op.get_bind()
    conn.execute(
        sa.text(
            "INSERT INTO admin_integration_settings "
            "(id, s3_enabled, s3_bucket_dir, s3_region) "
            "VALUES (1, false, 'ttxvpn-backup', 'us-east-1')"
        )
    )
    conn.execute(
        sa.text(
            "INSERT INTO payment_provider_settings "
            "(provider, webhook_path, description_subscription_ru, "
            "description_subscription_en, description_topup_ru, description_topup_en, "
            "stars_to_rub_rate) VALUES "
            "('heleket', '/api/heleket', NULL, NULL, NULL, NULL, NULL), "
            "('platega', '/api/platega', "
            "'Оплата подписки аккаунта: {db_number}', "
            "'Account subscription payment: {db_number}', "
            "'Пополнения баланса аккаунта: {db_number}', "
            "'Account balance top-up: {db_number}', NULL), "
            "('stars', '', NULL, NULL, NULL, NULL, 1.0)"
        )
    )


def downgrade() -> None:
    op.drop_table("payment_provider_settings")
    op.drop_table("admin_integration_settings")
    op.drop_table("application_secrets")
