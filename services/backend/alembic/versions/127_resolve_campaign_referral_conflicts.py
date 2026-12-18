import secrets

from alembic import op
import sqlalchemy as sa


revision = "127"
down_revision = "126"
branch_labels = None
depends_on = None

_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_LENGTH = 8


def _new_code(used: set[str], campaign_labels: set[str]) -> str:
    while True:
        candidate = "".join(secrets.choice(_ALPHABET) for _ in range(_LENGTH))
        lowered = candidate.lower()
        if lowered not in used and lowered not in campaign_labels:
            used.add(lowered)
            return candidate


def upgrade() -> None:
    bind = op.get_bind()
    campaign_labels = {
        row[0].lower()
        for row in bind.execute(sa.text("SELECT label FROM campaigns")).fetchall()
        if row[0]
    }
    if not campaign_labels:
        return

    used = set(campaign_labels)
    for (code,) in bind.execute(sa.text("SELECT code FROM referral_codes")).fetchall():
        if code:
            used.add(code.lower())
    for (code,) in bind.execute(sa.text("SELECT referral_code FROM users WHERE referral_code IS NOT NULL")).fetchall():
        if code:
            used.add(code.lower())

    users = bind.execute(
        sa.text("SELECT id, referral_code FROM users ORDER BY id")
    ).fetchall()
    for user_id, current_code in users:
        rows = bind.execute(
            sa.text("SELECT id, code, kind FROM referral_codes WHERE user_id = :user_id ORDER BY id"),
            {"user_id": user_id},
        ).fetchall()
        conflicting = [row for row in rows if row.code and row.code.lower() in campaign_labels]
        current_conflict = bool(current_code and current_code.lower() in campaign_labels)
        if not conflicting and not current_conflict:
            continue

        auto_row = next((row for row in rows if row.kind == "auto"), None)
        if auto_row is None:
            auto_code = _new_code(used, campaign_labels)
            bind.execute(
                sa.text(
                    "INSERT INTO referral_codes (user_id, code, kind) "
                    "VALUES (:user_id, :code, 'auto')"
                ),
                {"user_id": user_id, "code": auto_code},
            )
            auto_id = None
        elif auto_row.code.lower() in campaign_labels:
            auto_code = _new_code(used, campaign_labels)
            bind.execute(
                sa.text("UPDATE referral_codes SET code = :code WHERE id = :id"),
                {"code": auto_code, "id": auto_row.id},
            )
            auto_id = auto_row.id
        else:
            auto_code = auto_row.code
            auto_id = auto_row.id

        for row in conflicting:
            if auto_id is not None and row.id == auto_id:
                continue
            bind.execute(sa.text("DELETE FROM referral_codes WHERE id = :id"), {"id": row.id})

        if current_conflict:
            bind.execute(
                sa.text("UPDATE users SET referral_code = :code WHERE id = :id"),
                {"code": auto_code, "id": user_id},
            )


def downgrade() -> None:
    # Resolving duplicate links is intentional data migration. The removed
    # conflicting custom codes are not restored; preserve a backup before downgrade.
    pass
