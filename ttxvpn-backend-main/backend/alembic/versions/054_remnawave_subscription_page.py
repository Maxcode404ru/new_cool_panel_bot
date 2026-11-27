from alembic import op
import sqlalchemy as sa


revision = "054"
down_revision = "053"
branch_labels = None
depends_on = None

_DEFAULT_PAGE_ID = "00000000-0000-0000-0000-000000000000"


def upgrade() -> None:
    op.create_table(
        "remnawave_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("subscription_page_id", sa.String(length=36), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column(
            "updated_by_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.execute(
        sa.text(
            "INSERT INTO remnawave_settings (id, subscription_page_id) "
            "VALUES (1, :page_id)"
        ).bindparams(page_id=_DEFAULT_PAGE_ID)
    )


def downgrade() -> None:
    op.drop_table("remnawave_settings")
