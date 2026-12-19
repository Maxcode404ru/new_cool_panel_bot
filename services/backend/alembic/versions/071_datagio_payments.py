from alembic import op
import sqlalchemy as sa


revision = "071"
down_revision = "070"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payment_provider_settings", sa.Column("shop_id", sa.Integer(), nullable=True))
    op.add_column("payments", sa.Column("provider_amount", sa.Numeric(12, 2), nullable=True))
    op.add_column("payments", sa.Column("provider_shop_id", sa.Integer(), nullable=True))
    op.add_column("payments", sa.Column("provider_order_id", sa.String(64), nullable=True))
    op.execute("""
        INSERT INTO payment_provider_settings (
            provider, webhook_path, description_subscription_ru, description_subscription_en,
            description_topup_ru, description_topup_en
        ) VALUES (
            'datagio', '/api/datagio', 'Оплата подписки аккаунта: {db_number}',
            'Account subscription payment: {db_number}', 'Пополнения баланса аккаунта: {db_number}',
            'Account balance top-up: {db_number}'
        ) ON CONFLICT (provider) DO NOTHING
    """)


def downgrade() -> None:
    op.drop_column("payments", "provider_order_id")
    op.drop_column("payments", "provider_shop_id")
    op.drop_column("payments", "provider_amount")
    op.drop_column("payment_provider_settings", "shop_id")
