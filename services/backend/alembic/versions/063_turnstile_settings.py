from alembic import op
import sqlalchemy as sa


revision = "063"
down_revision = "062"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_turnstile_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("mode", sa.String(length=16), nullable=False, server_default="disabled"),
        sa.Column("scope", sa.String(length=24), nullable=False, server_default="user_interface"),
        sa.Column("cooldown_minutes", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("site_key", sa.String(length=512), nullable=True),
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
            "INSERT INTO admin_turnstile_settings "
            "(id, mode, scope, cooldown_minutes) "
            "VALUES (1, 'disabled', 'user_interface', 10)"
        )
    )


def downgrade() -> None:
    op.drop_table("admin_turnstile_settings")
