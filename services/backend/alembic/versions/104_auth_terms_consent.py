from alembic import op
import sqlalchemy as sa


revision = "104"
down_revision = "103"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "external_auth_states",
        sa.Column("terms_accepted", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "telegram_login_codes",
        sa.Column("terms_accepted", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("telegram_login_codes", "terms_accepted")
    op.drop_column("external_auth_states", "terms_accepted")
