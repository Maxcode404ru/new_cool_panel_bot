from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "125"
down_revision = "124"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("remnawave_profile_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "remnawave_profile_snapshot")
