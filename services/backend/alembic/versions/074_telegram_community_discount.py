from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "074"
down_revision = "073"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "telegram_community_discount_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("chat_id", sa.String(length=64), nullable=True),
        sa.Column("chat_title_override", sa.String(length=128), nullable=True),
        sa.Column("resolved_chat_title", sa.String(length=128), nullable=True),
        sa.Column("join_url_override", sa.String(length=512), nullable=True),
        sa.Column("resolved_join_url", sa.String(length=512), nullable=True),
        sa.Column("discount_percent", sa.Integer(), server_default="10", nullable=False),
        sa.Column(
            "plan_ids",
            postgresql.ARRAY(sa.Integer()),
            server_default=sa.text("'{}'::integer[]"),
            nullable=False,
        ),
        sa.Column("bot_admin_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.execute("INSERT INTO telegram_community_discount_settings (id) VALUES (1)")

    op.create_table(
        "telegram_community_memberships",
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("chat_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column("is_member", sa.Boolean(), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_update_id", sa.BigInteger(), nullable=True),
    )

    op.add_column("notifications", sa.Column("message", sa.String(length=512), nullable=True))


def downgrade() -> None:
    op.drop_column("notifications", "message")
    op.drop_table("telegram_community_memberships")
    op.drop_table("telegram_community_discount_settings")
