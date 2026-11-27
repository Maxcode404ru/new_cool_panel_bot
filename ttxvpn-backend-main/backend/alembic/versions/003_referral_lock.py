from alembic import op
import sqlalchemy as sa

revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("first_topup_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("users", "first_topup_at")
