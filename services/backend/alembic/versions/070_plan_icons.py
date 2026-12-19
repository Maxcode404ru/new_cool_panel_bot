from alembic import op
import sqlalchemy as sa


revision = "070"
down_revision = "069"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("plans", sa.Column("icon_source_url", sa.String(2048), nullable=True))
    op.add_column("plans", sa.Column("icon_data", sa.LargeBinary(), nullable=True))
    op.add_column("plans", sa.Column("icon_content_type", sa.String(32), nullable=True))
    op.add_column("plans", sa.Column("icon_revision", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("plans", "icon_revision")
    op.drop_column("plans", "icon_content_type")
    op.drop_column("plans", "icon_data")
    op.drop_column("plans", "icon_source_url")
