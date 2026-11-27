from alembic import op
import sqlalchemy as sa

revision = "031"
down_revision = "030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "referral_codes",
        sa.Column("kind", sa.String(length=16), nullable=False, server_default="auto"),
    )
    op.alter_column("referral_codes", "kind", server_default=None)


def downgrade() -> None:
    op.drop_column("referral_codes", "kind")
