import sqlalchemy as sa
from alembic import op

revision = "020"
down_revision = "019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("was_referred", sa.Boolean(), nullable=False, server_default="false"))
    op.execute("UPDATE users SET was_referred = true WHERE referred_by_id IS NOT NULL")


def downgrade() -> None:
    op.drop_column("users", "was_referred")
