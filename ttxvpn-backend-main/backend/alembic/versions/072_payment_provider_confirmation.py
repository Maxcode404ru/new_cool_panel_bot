from alembic import op
import sqlalchemy as sa


revision = "072"
down_revision = "071"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("provider_confirmed_status", sa.String(32), nullable=True))
    op.add_column("payments", sa.Column("provider_confirmed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("payments", "provider_confirmed_at")
    op.drop_column("payments", "provider_confirmed_status")
