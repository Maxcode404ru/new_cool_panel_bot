from alembic import op
import sqlalchemy as sa


revision = "066"
down_revision = "065"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "DELETE FROM payments "
            "WHERE provider IN ('heleket', 'platega') "
            "AND status = 'failed' "
            "AND payment_url IS NULL "
            "AND confirmation_method = 'creation_error'"
        )
    )


def downgrade() -> None:
    pass
