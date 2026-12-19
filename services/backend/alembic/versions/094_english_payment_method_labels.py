"""Normalize payment-method labels to canonical English names.

Only rows that still carry a known default label are changed.  Administrator
customized names are preserved, because public API responses expose a separate
canonical ``display_name`` derived from the provider/method pair.
"""

import sqlalchemy as sa
from alembic import op


revision = "094"
down_revision = "093"
branch_labels = None
depends_on = None


_UPDATES = (
    (
        "2328pay",
        "crypto",
        "CRYPTO",
        ("Криптовалюта (2328 Pay)", "Криптовалюта"),
        ("Crypto (2328 Pay)", "Cryptocurrency", "Crypto"),
    ),
    (
        "cispay",
        "sbp",
        "SBP",
        ("СБП (cisPay)", "СБП"),
        ("SBP (cisPay)", "SBP"),
    ),
    (
        "cispay",
        "mir_card",
        "CARD",
        (
            "Карта MIR (cisPay)",
            "Банковская карта (cisPay)",
            "Карта MIR",
            "Банковская карта",
        ),
        ("MIR card (cisPay)", "Bank card (cisPay)", "MIR card", "Bank card"),
    ),
    (
        "cispay",
        "crypto",
        "CRYPTO",
        ("Криптовалюта USDT (cisPay)", "Криптовалюта (cisPay)", "Криптовалюта"),
        ("USDT crypto (cisPay)", "Crypto (cisPay)", "Cryptocurrency", "Crypto"),
    ),
    (
        "datagio",
        "sbp",
        "SBP",
        ("СБП (Moxin)", "СБП (Datagio)", "СБП"),
        ("SBP (Moxin)", "SBP (Datagio)", "SBP"),
    ),
    (
        "datagio",
        "crypto",
        "CRYPTO",
        ("Криптовалюта (Moxin)", "Криптовалюта (Datagio)", "Криптовалюта"),
        ("Crypto (Moxin)", "Crypto (Datagio)", "Cryptocurrency", "Crypto"),
    ),
    (
        "platega",
        "sbp",
        "SBP",
        ("СБП QR-код", "СБП"),
        ("SBP QR", "SBP"),
    ),
    (
        "platega",
        "ru_card",
        "CARD MIR",
        ("Карты РФ", "Карта MIR", "Карта МИР"),
        ("RU Cards", "MIR card"),
    ),
    (
        "platega",
        "erip",
        "ERIP",
        ("ЕРИП",),
        ("ERIP",),
    ),
    (
        "platega",
        "world_card",
        "CARD",
        ("Карта мира", "Мировая карта"),
        ("World Card", "Visa/MasterCard card"),
    ),
    (
        "platega",
        "crypto",
        "CRYPTO",
        ("Криптовалюта (Platega)", "Криптовалюта"),
        ("Crypto (Platega)", "Cryptocurrency", "Crypto"),
    ),
    (
        "heleket",
        "crypto",
        "CRYPTO",
        ("Криптовалюта", "Криптовалюта (Heleket)"),
        ("Cryptocurrency", "Crypto", "Crypto (Heleket)"),
    ),
    (
        "stars",
        "stars",
        "STARS",
        ("Telegram Stars", "Telegram звёзды", "Звёзды Telegram", "Звёзды"),
        ("Telegram Stars", "Stars"),
    ),
)

# Labels restored by downgrade.  They are the most recent standard defaults
# before migration 094, so mixed older variants collapse deterministically.
_DOWNGRADE_DEFAULTS = {
    ("2328pay", "crypto"): ("Криптовалюта (2328 Pay)", "Crypto (2328 Pay)"),
    ("cispay", "sbp"): ("СБП (cisPay)", "SBP (cisPay)"),
    ("cispay", "mir_card"): ("Банковская карта (cisPay)", "Bank card (cisPay)"),
    ("cispay", "crypto"): ("Криптовалюта USDT (cisPay)", "USDT crypto (cisPay)"),
    ("datagio", "sbp"): ("СБП (Moxin)", "SBP (Moxin)"),
    ("datagio", "crypto"): ("Криптовалюта (Moxin)", "Crypto (Moxin)"),
    ("platega", "sbp"): ("СБП QR-код", "SBP QR"),
    ("platega", "ru_card"): ("Карты РФ", "RU Cards"),
    ("platega", "erip"): ("ЕРИП", "ERIP"),
    ("platega", "world_card"): ("Карта мира", "World Card"),
    ("platega", "crypto"): ("Криптовалюта (Platega)", "Crypto (Platega)"),
    ("heleket", "crypto"): ("Криптовалюта", "Cryptocurrency"),
    ("stars", "stars"): ("Telegram Stars", "Telegram Stars"),
}


def _apply(provider: str, method_key: str, new_name: str, old_ru, old_en) -> None:
    statement = sa.text(
        "UPDATE payment_methods "
        "SET display_name_ru = :new_name, display_name_en = :new_name "
        "WHERE provider = :provider AND method_key = :method_key "
        "AND display_name_ru IN :old_ru AND display_name_en IN :old_en"
    ).bindparams(
        sa.bindparam("new_name", value=new_name),
        sa.bindparam("provider", value=provider),
        sa.bindparam("method_key", value=method_key),
        sa.bindparam("old_ru", value=list(old_ru), expanding=True),
        sa.bindparam("old_en", value=list(old_en), expanding=True),
    )
    op.execute(statement)


def _restore(provider: str, method_key: str, canonical: str, old_ru: str, old_en: str) -> None:
    statement = sa.text(
        "UPDATE payment_methods "
        "SET display_name_ru = :old_ru, display_name_en = :old_en "
        "WHERE provider = :provider AND method_key = :method_key "
        "AND display_name_ru = :canonical AND display_name_en = :canonical"
    ).bindparams(
        sa.bindparam("old_ru", value=old_ru),
        sa.bindparam("old_en", value=old_en),
        sa.bindparam("provider", value=provider),
        sa.bindparam("method_key", value=method_key),
        sa.bindparam("canonical", value=canonical),
    )
    op.execute(statement)


def upgrade() -> None:
    for provider, method_key, new_name, old_ru, old_en in _UPDATES:
        _apply(provider, method_key, new_name, old_ru, old_en)


def downgrade() -> None:
    for provider, method_key, new_name, _old_ru, _old_en in _UPDATES:
        old_ru, old_en = _DOWNGRADE_DEFAULTS[(provider, method_key)]
        _restore(provider, method_key, new_name, old_ru, old_en)
