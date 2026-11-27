"""Switch all card methods to MIR-only and remove unsupported Platega methods.

cisPay's generic ``card`` row becomes ``card_mir`` and its saved payments are
renamed with it.  Platega ``card`` (international Visa/Mastercard) and ``erip``
rows are deleted because those methods are no longer offered.  The card-brand
hint column from revision 096 is dropped: every remaining card method is MIR.

Downgrade restores the cisPay key, labels and the hint column, but cannot
restore the deleted Platega method configuration.  Take a verified backup before
a production downgrade.
"""

import sqlalchemy as sa
from alembic import op


revision = "097"
down_revision = "096"
branch_labels = None
depends_on = None


def _check_cispay_conflicts() -> None:
    bind = op.get_bind()
    conflicts = bind.execute(
        sa.text(
            "SELECT old.id AS old_id, target.id AS target_id "
            "FROM payment_methods old "
            "JOIN payment_methods target "
            "  ON target.provider = 'cispay' AND target.method_key = 'card_mir' "
            "WHERE old.provider = 'cispay' AND old.method_key = 'card'"
        )
    ).all()
    if conflicts:
        details = ", ".join(f"{row.old_id}->{row.target_id}" for row in conflicts)
        raise RuntimeError(
            "Cannot rename cisPay card to card_mir because card_mir already "
            f"exists: {details}. Resolve duplicates before upgrading."
        )


def _rename_cispay_methods(new_key: str, old_key: str, old_name: str, new_name: str) -> None:
    op.execute(
        sa.text(
            "UPDATE payment_methods SET method_key = :new_key, "
            "display_name_ru = CASE WHEN display_name_ru = :old_name "
            "THEN :new_name ELSE display_name_ru END, "
            "display_name_en = CASE WHEN display_name_en = :old_name "
            "THEN :new_name ELSE display_name_en END "
            "WHERE provider = 'cispay' AND method_key = :old_key"
        ).bindparams(
            new_key=new_key,
            old_key=old_key,
            old_name=old_name,
            new_name=new_name,
        )
    )


def _rename_cispay_payments(new_key: str, old_keys: tuple[str, ...]) -> None:
    old_keys_sql = ", ".join(f"'{key}'" for key in old_keys)
    op.execute(
        sa.text(
            "UPDATE payments SET payment_method = :new_key "
            f"WHERE provider = 'cispay' AND payment_method IN ({old_keys_sql})"
        ).bindparams(new_key=new_key)
    )


def upgrade() -> None:
    _check_cispay_conflicts()
    _rename_cispay_methods("card_mir", "card", "CARD", "CARD MIR")
    _rename_cispay_payments("card_mir", ("card", "mir_card"))
    op.execute(
        sa.text(
            "DELETE FROM payment_methods "
            "WHERE provider = 'platega' AND method_key IN ('card', 'erip')"
        )
    )
    op.drop_column("payment_methods", "card_brand_scope")


def downgrade() -> None:
    op.add_column(
        "payment_methods",
        sa.Column("card_brand_scope", sa.String(length=16), nullable=True),
    )
    op.execute(
        sa.text(
            "UPDATE payment_methods SET card_brand_scope = CASE "
            "WHEN provider = 'cispay' AND method_key = 'card_mir' THEN 'provider' "
            "WHEN provider = 'platega' AND method_key = 'card_mir' THEN 'mir' "
            "END "
            "WHERE (provider = 'cispay' AND method_key = 'card_mir') "
            "   OR (provider = 'platega' AND method_key = 'card_mir')"
        )
    )
    _rename_cispay_methods("card", "card_mir", "CARD MIR", "CARD")
    _rename_cispay_payments("card", ("card_mir",))
