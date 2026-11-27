import sqlalchemy as sa
from alembic import op

revision = "022"
down_revision = "021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("privilege_tier", sa.String(16), nullable=False, server_default="BASE"))


def downgrade() -> None:
    op.drop_column("users", "privilege_tier")
