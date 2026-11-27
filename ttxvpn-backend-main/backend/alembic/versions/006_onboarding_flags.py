from alembic import op
import sqlalchemy as sa

revision = "006"
down_revision = "005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("language_selected", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column("users", sa.Column("terms_accepted_at", sa.DateTime(timezone=True)))

    op.execute("UPDATE users SET language_selected = true")


def downgrade() -> None:
    op.drop_column("users", "terms_accepted_at")
    op.drop_column("users", "language_selected")
