from alembic import op


revision = "083"
down_revision = "082"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE payment_methods SET display_name_ru = 'СБП (Moxin)' "
        "WHERE provider = 'datagio' AND method_key = 'sbp' "
        "AND display_name_ru = 'СБП (Datagio)'"
    )
    op.execute(
        "UPDATE payment_methods SET display_name_en = 'SBP (Moxin)' "
        "WHERE provider = 'datagio' AND method_key = 'sbp' "
        "AND display_name_en = 'SBP (Datagio)'"
    )
    op.execute(
        "UPDATE payment_methods SET display_name_ru = 'Криптовалюта (Moxin)' "
        "WHERE provider = 'datagio' AND method_key = 'crypto' "
        "AND display_name_ru = 'Криптовалюта (Datagio)'"
    )
    op.execute(
        "UPDATE payment_methods SET display_name_en = 'Crypto (Moxin)' "
        "WHERE provider = 'datagio' AND method_key = 'crypto' "
        "AND display_name_en = 'Crypto (Datagio)'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE payment_methods SET display_name_ru = 'СБП (Datagio)' "
        "WHERE provider = 'datagio' AND method_key = 'sbp' "
        "AND display_name_ru = 'СБП (Moxin)'"
    )
    op.execute(
        "UPDATE payment_methods SET display_name_en = 'SBP (Datagio)' "
        "WHERE provider = 'datagio' AND method_key = 'sbp' "
        "AND display_name_en = 'SBP (Moxin)'"
    )
    op.execute(
        "UPDATE payment_methods SET display_name_ru = 'Криптовалюта (Datagio)' "
        "WHERE provider = 'datagio' AND method_key = 'crypto' "
        "AND display_name_ru = 'Криптовалюта (Moxin)'"
    )
    op.execute(
        "UPDATE payment_methods SET display_name_en = 'Crypto (Datagio)' "
        "WHERE provider = 'datagio' AND method_key = 'crypto' "
        "AND display_name_en = 'Crypto (Moxin)'"
    )
