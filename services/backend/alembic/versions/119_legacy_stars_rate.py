"""Freeze the rate used by the legacy bot for already-issued Stars invoices."""

from alembic import op
import sqlalchemy as sa

revision = "119"
down_revision = "118"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "legacy_stars_rate",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("rate_to_rub", sa.Numeric(10, 4), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_legacy_stars_rate_singleton"),
        sa.CheckConstraint("rate_to_rub > 0", name="ck_legacy_stars_rate_positive"),
    )
    # The legacy bot falls back to 1.0 when the catalog has no Stars rate.
    op.execute(sa.text("""
        INSERT INTO legacy_stars_rate (id, rate_to_rub)
        VALUES (1, COALESCE((SELECT rate_to_rub FROM payment_methods
                             WHERE provider = 'stars' AND method_key = 'stars'), 1.0))
    """))


def downgrade() -> None:
    op.drop_table("legacy_stars_rate")
