from alembic import op
import sqlalchemy as sa


revision = "076"
down_revision = "075"
branch_labels = None
depends_on = None

_UUID_TABLES = ("payments", "referral_earnings", "admin_balance_adjustments")


def upgrade() -> None:
    for table in _UUID_TABLES:
        op.add_column(
            table,
            sa.Column("uuid", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        )
        op.create_unique_constraint(f"{table}_uuid_key", table, ["uuid"])
    op.add_column("referral_earnings", sa.Column("kind", sa.String(length=16), nullable=True))
    op.create_index("ix_referral_earnings_referred_id", "referral_earnings", ["referred_id"])


def downgrade() -> None:
    op.drop_index("ix_referral_earnings_referred_id", table_name="referral_earnings")
    op.drop_column("referral_earnings", "kind")
    for table in reversed(_UUID_TABLES):
        op.drop_constraint(f"{table}_uuid_key", table, type_="unique")
        op.drop_column(table, "uuid")
