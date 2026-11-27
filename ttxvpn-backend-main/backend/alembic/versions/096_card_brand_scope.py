"""Add a card-brand hint to payment methods.

Platega separates MIR (``card_mir``) from international Visa/Mastercard
(``card``).  cisPay exposes one generic ``CARD`` method, so its default scope
is ``provider``: the hosted payment page shows the brands enabled for the
shop.  Administrators can narrow it to ``mir``, ``international`` or ``all``.
"""

import sqlalchemy as sa
from alembic import op


revision = "096"
down_revision = "095"
branch_labels = None
depends_on = None


_DEFAULTS = (
    ("cispay", "card", "provider"),
    ("platega", "card_mir", "mir"),
    ("platega", "card", "international"),
)


def upgrade() -> None:
    op.add_column(
        "payment_methods",
        sa.Column("card_brand_scope", sa.String(length=16), nullable=True),
    )
    for provider, method_key, scope in _DEFAULTS:
        op.execute(
            sa.text(
                "UPDATE payment_methods SET card_brand_scope = :scope "
                "WHERE provider = :provider AND method_key = :method_key"
            ).bindparams(provider=provider, method_key=method_key, scope=scope)
        )


def downgrade() -> None:
    op.drop_column("payment_methods", "card_brand_scope")
