from alembic import op
import sqlalchemy as sa


revision = "103"
down_revision = "102"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_bot_runtime_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("stars_min_amount", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("heartbeat_interval_seconds", sa.Integer(), nullable=False, server_default="30"),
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
            "INSERT INTO admin_bot_runtime_settings (id, stars_min_amount, heartbeat_interval_seconds) "
            "VALUES (1, 1, 30)"
        )
    )


def downgrade() -> None:
    op.drop_table("admin_bot_runtime_settings")
