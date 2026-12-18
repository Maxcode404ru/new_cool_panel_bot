from alembic import op
import sqlalchemy as sa


revision = "055"
down_revision = "054"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("remnawave_description", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column(
            "remnawave_description_synced",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "remnawave_description_synced")
    op.drop_column("users", "remnawave_description")
