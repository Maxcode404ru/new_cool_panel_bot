from alembic import op
import sqlalchemy as sa


revision = "067"
down_revision = "066"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "payments",
        "currency",
        existing_type=sa.String(10),
        type_=sa.String(32),
        existing_nullable=False,
    )


def downgrade() -> None:
    longest = op.get_bind().scalar(sa.text("SELECT max(length(currency)) FROM payments"))
    if longest is None or longest <= 10:
        op.alter_column(
            "payments",
            "currency",
            existing_type=sa.String(32),
            type_=sa.String(10),
            existing_nullable=False,
        )
