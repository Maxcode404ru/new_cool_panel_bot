from alembic import op
import sqlalchemy as sa

revision = "007"
down_revision = "006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("plans", sa.Column("short_name", sa.String(64), nullable=True))
    op.add_column("payments", sa.Column("payment_method", sa.String(32), nullable=True))


def downgrade() -> None:
    op.drop_column("plans", "short_name")
    op.drop_column("payments", "payment_method")
