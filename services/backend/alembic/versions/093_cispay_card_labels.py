from alembic import op


revision = "093"
down_revision = "092"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE payment_methods SET display_name_ru = 'Банковская карта (cisPay)' "
        "WHERE provider = 'cispay' AND method_key = 'mir_card' "
        "AND display_name_ru = 'Карта MIR (cisPay)'"
    )
    op.execute(
        "UPDATE payment_methods SET display_name_en = 'Bank card (cisPay)' "
        "WHERE provider = 'cispay' AND method_key = 'mir_card' "
        "AND display_name_en = 'MIR card (cisPay)'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE payment_methods SET display_name_ru = 'Карта MIR (cisPay)' "
        "WHERE provider = 'cispay' AND method_key = 'mir_card' "
        "AND display_name_ru = 'Банковская карта (cisPay)'"
    )
    op.execute(
        "UPDATE payment_methods SET display_name_en = 'MIR card (cisPay)' "
        "WHERE provider = 'cispay' AND method_key = 'mir_card' "
        "AND display_name_en = 'Bank card (cisPay)'"
    )
