from alembic import op


revision = "056"
down_revision = "055"
branch_labels = None
depends_on = None

_TIMESTAMP_COLUMNS = (
    ("autopay_attempts", "created_at"),
    ("autopay_attempts", "updated_at"),
    ("autopay_refunds", "created_at"),
    ("banned_telegram_ids", "created_at"),
    ("banned_telegram_ids", "updated_at"),
    ("bedolaga_migration_items", "created_at"),
    ("bedolaga_migration_items", "updated_at"),
    ("bedolaga_migration_sessions", "created_at"),
    ("broadcasts", "created_at"),
    ("bulk_action_jobs", "created_at"),
    ("campaigns", "created_at"),
    ("documents", "updated_at"),
    ("faqs", "created_at"),
    ("media_assets", "created_at"),
    ("notifications", "created_at"),
    ("payment_method_options", "created_at"),
    ("payment_methods", "created_at"),
    ("payment_methods", "updated_at"),
    ("payments", "created_at"),
    ("payments", "updated_at"),
    ("plans", "created_at"),
    ("privileges", "created_at"),
    ("promo_code_uses", "used_at"),
    ("promo_codes", "created_at"),
    ("referral_codes", "created_at"),
    ("support_ticket_messages", "created_at"),
    ("support_tickets", "created_at"),
    ("support_tickets", "updated_at"),
    ("users", "created_at"),
    ("users", "updated_at"),
)


def upgrade() -> None:
    for table, column in _TIMESTAMP_COLUMNS:
        op.execute(f'UPDATE "{table}" SET "{column}" = now() WHERE "{column}" IS NULL')
        op.execute(f'ALTER TABLE "{table}" ALTER COLUMN "{column}" SET NOT NULL')


def downgrade() -> None:
    for table, column in _TIMESTAMP_COLUMNS:
        op.execute(f'ALTER TABLE "{table}" ALTER COLUMN "{column}" DROP NOT NULL')
