"""Rename legacy payment method keys to the canonical English keys.

``mir_card`` becomes ``card`` (cisPay), ``ru_card`` becomes ``card_mir`` and
``world_card`` becomes ``card`` (Platega).  Provider protocol values are not
stored here; integrations map the canonical key to their own value.
"""

import sqlalchemy as sa
from alembic import op


revision = "095"
down_revision = "094"
branch_labels = None
depends_on = None


_RENAMES = (
    ("cispay", "mir_card", "card"),
    ("platega", "ru_card", "card_mir"),
    ("platega", "world_card", "card"),
)


def _check_method_conflicts() -> None:
    bind = op.get_bind()
    conflicts = bind.execute(
        sa.text(
            "SELECT old.provider, old.method_key AS old_key, target.method_key AS target_key "
            "FROM payment_methods old "
            "JOIN payment_methods target "
            "  ON target.provider = old.provider "
            " AND target.method_key = CASE "
            "   WHEN old.provider = 'cispay' AND old.method_key = 'mir_card' THEN 'card' "
            "   WHEN old.provider = 'platega' AND old.method_key = 'ru_card' THEN 'card_mir' "
            "   WHEN old.provider = 'platega' AND old.method_key = 'world_card' THEN 'card' "
            " END "
            "WHERE (old.provider = 'cispay' AND old.method_key = 'mir_card') "
            "   OR (old.provider = 'platega' AND old.method_key IN ('ru_card', 'world_card'))"
        )
    ).all()
    if conflicts:
        details = ", ".join(
            f"{row.provider}/{row.old_key}->{row.target_key}" for row in conflicts
        )
        raise RuntimeError(
            "Cannot rename payment method keys because target rows already exist: "
            f"{details}. Resolve duplicates before upgrading."
        )


def _update_methods(provider: str, old_key: str, new_key: str) -> None:
    op.execute(
        sa.text(
            "UPDATE payment_methods SET method_key = :new_key "
            "WHERE provider = :provider AND method_key = :old_key"
        ).bindparams(provider=provider, old_key=old_key, new_key=new_key)
    )


def _update_payments(provider: str, old_key: str, new_key: str) -> None:
    op.execute(
        sa.text(
            "UPDATE payments SET payment_method = :new_key "
            "WHERE provider = :provider AND payment_method = :old_key"
        ).bindparams(provider=provider, old_key=old_key, new_key=new_key)
    )


def upgrade() -> None:
    _check_method_conflicts()
    for provider, old_key, new_key in _RENAMES:
        _update_methods(provider, old_key, new_key)
        _update_payments(provider, old_key, new_key)


def downgrade() -> None:
    for provider, old_key, new_key in reversed(_RENAMES):
        op.execute(
            sa.text(
                "UPDATE payment_methods SET method_key = :old_key "
                "WHERE provider = :provider AND method_key = :new_key"
            ).bindparams(provider=provider, old_key=old_key, new_key=new_key)
        )
        op.execute(
            sa.text(
                "UPDATE payments SET payment_method = :old_key "
                "WHERE provider = :provider AND payment_method = :new_key"
            ).bindparams(provider=provider, old_key=old_key, new_key=new_key)
        )
