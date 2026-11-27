from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "036"
down_revision = "035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "bedolaga_migration_items",
        sa.Column("conflict_resolution", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("bedolaga_migration_items", "conflict_resolution")
