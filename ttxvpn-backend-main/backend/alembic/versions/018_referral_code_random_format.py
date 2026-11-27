import secrets

import sqlalchemy as sa
from alembic import op

revision = "018"
down_revision = "017"
branch_labels = None
depends_on = None

_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_LENGTH = 8


def _generate_code() -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(_LENGTH))


def upgrade() -> None:
    bind = op.get_bind()
    user_ids = [row[0] for row in bind.execute(sa.text("SELECT id FROM users ORDER BY id")).fetchall()]

    used_codes: set[str] = set()
    for user_id in user_ids:
        code = _generate_code()
        while code in used_codes:
            code = _generate_code()
        used_codes.add(code)
        bind.execute(
            sa.text("UPDATE users SET referral_code = :code WHERE id = :id"),
            {"code": code, "id": user_id},
        )


def downgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, telegram_id FROM users")).fetchall()
    for user_id, telegram_id in rows:
        bind.execute(
            sa.text("UPDATE users SET referral_code = :code WHERE id = :id"),
            {"code": f"ref{telegram_id}", "id": user_id},
        )
