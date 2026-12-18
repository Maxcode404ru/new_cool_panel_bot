from alembic import op
import sqlalchemy as sa

revision = "037"
down_revision = "036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "bedolaga_migration_items", "error_code",
        existing_type=sa.String(length=64), type_=sa.String(length=500), existing_nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "bedolaga_migration_items", "error_code",
        existing_type=sa.String(length=500), type_=sa.String(length=64), existing_nullable=True,
    )
