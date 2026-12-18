"""Persist the customer identifier sent to Platega."""

from alembic import op
import sqlalchemy as sa

revision = "117"
down_revision = "116"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("platega_customer_key", sa.String(256)))
    op.add_column("users", sa.Column("platega_customer_id", sa.String(64)))
    op.add_column("payments", sa.Column("platega_customer_key", sa.String(256)))
    op.add_column("payments", sa.Column("platega_customer_id", sa.String(64)))


def downgrade() -> None:
    op.drop_column("payments", "platega_customer_id")
    op.drop_column("payments", "platega_customer_key")
    op.drop_column("users", "platega_customer_id")
    op.drop_column("users", "platega_customer_key")
