from alembic import op


revision = "101"
down_revision = "100"
branch_labels = None
depends_on = None


def _rename(old: str, new: str) -> None:
    op.execute(
        f"UPDATE payment_provider_settings SET provider = '{new}', "
        f"webhook_path = CASE WHEN webhook_path = '/api/{old}' THEN '/api/{new}' ELSE webhook_path END "
        f"WHERE provider = '{old}' "
        f"AND NOT EXISTS (SELECT 1 FROM payment_provider_settings WHERE provider = '{new}')"
    )
    op.execute(f"UPDATE payment_methods SET provider = '{new}' WHERE provider = '{old}'")
    op.execute(f"UPDATE payments SET provider = '{new}' WHERE provider = '{old}'")
    for suffix in ("public_key", "api_key", "webhook_secret", "cash_key"):
        op.execute(
            f"UPDATE application_secrets SET name = '{new}_{suffix}' "
            f"WHERE name = '{old}_{suffix}' "
            f"AND NOT EXISTS (SELECT 1 FROM application_secrets WHERE name = '{new}_{suffix}')"
        )


def upgrade() -> None:
    _rename("datagio", "moxin")


def downgrade() -> None:
    _rename("moxin", "datagio")
