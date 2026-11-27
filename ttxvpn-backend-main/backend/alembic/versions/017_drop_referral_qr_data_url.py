from alembic import op

revision = "017"
down_revision = "016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("users", "referral_qr_data_url")


def downgrade() -> None:
    import sqlalchemy as sa
    op.add_column("users", sa.Column("referral_qr_data_url", sa.String(), nullable=True))
