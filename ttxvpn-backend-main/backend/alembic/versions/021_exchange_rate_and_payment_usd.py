import sqlalchemy as sa
from alembic import op

revision = "021"
down_revision = "020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "exchange_rates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("usd_rub_rate", sa.Numeric(10, 4), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.add_column(
        "payments",
        sa.Column("settles_in_rub", sa.Boolean(), nullable=False, server_default="true"),
    )
    op.add_column("payments", sa.Column("usd_amount", sa.Numeric(12, 2), nullable=True))
    op.add_column(
        "payments", sa.Column("usd_rub_rate_at_payment", sa.Numeric(10, 4), nullable=True)
    )
    op.execute("UPDATE payments SET settles_in_rub = false WHERE provider = 'heleket'")


def downgrade() -> None:
    op.drop_column("payments", "usd_rub_rate_at_payment")
    op.drop_column("payments", "usd_amount")
    op.drop_column("payments", "settles_in_rub")
    op.drop_table("exchange_rates")
