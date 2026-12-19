from alembic import op
import sqlalchemy as sa


revision = "106"
down_revision = "105"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "project_branding", sa.Column("support_url", sa.String(length=256), nullable=True)
    )
    op.add_column(
        "project_branding", sa.Column("news_channel_url", sa.String(length=256), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("project_branding", "news_channel_url")
    op.drop_column("project_branding", "support_url")
