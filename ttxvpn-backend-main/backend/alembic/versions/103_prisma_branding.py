from alembic import op
import sqlalchemy as sa


revision = "103"
down_revision = "102"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("project_branding", "name", server_default=sa.text("'Prisma VPN'"))
    op.execute(
        sa.text(
            "UPDATE project_branding SET name = 'Prisma VPN' "
            "WHERE name IN ('VPN PROJECT', 'TWENTUR VPN')"
        )
    )


def downgrade() -> None:
    op.alter_column("project_branding", "name", server_default=sa.text("'VPN PROJECT'"))
