import os

from alembic import op
import sqlalchemy as sa

revision = "042"
down_revision = "041"
branch_labels = None
depends_on = None


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    return float(raw) if raw and raw.strip() else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return int(raw) if raw and raw.strip() else default


def upgrade() -> None:
    op.add_column("payment_methods", sa.Column("rate_to_rub", sa.Numeric(10, 4), nullable=True))

    conn = op.get_bind()
    conn.execute(
        sa.text(
            "UPDATE payment_methods SET rate_to_rub = :rate, min_amount_rub = :min_amount "
            "WHERE provider = 'stars' AND method_key = 'stars'"
        ),
        {
            "rate": _env_float("STARS_TO_RUB_RATE", 1.0),
            "min_amount": _env_int("STARS_TOPUP_MIN_AMOUNT", 100),
        },
    )


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text("UPDATE payment_methods SET min_amount_rub = 0 WHERE provider = 'stars' AND method_key = 'stars'")
    )
    op.drop_column("payment_methods", "rate_to_rub")
