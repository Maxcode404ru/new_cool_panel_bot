from alembic import op
import sqlalchemy as sa

revision = "043"
down_revision = "042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("ban_reason", sa.String(255), nullable=True))
    op.add_column("users", sa.Column("ban_until", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "banned_telegram_ids",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("telegram_id", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.String(255), nullable=True),
        sa.Column("banned_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("banned_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("telegram_id", name="uq_banned_telegram_ids_telegram_id"),
    )
    op.create_index("ix_banned_telegram_ids_telegram_id", "banned_telegram_ids", ["telegram_id"])

    conn = op.get_bind()
    conn.execute(
        sa.text(
            "INSERT INTO banned_telegram_ids (telegram_id, reason, created_at, updated_at) "
            "SELECT telegram_id, 'migrated_from_is_banned', now(), now() "
            "FROM users WHERE is_banned = true AND telegram_id IS NOT NULL"
        )
    )


def downgrade() -> None:
    op.drop_index("ix_banned_telegram_ids_telegram_id", table_name="banned_telegram_ids")
    op.drop_table("banned_telegram_ids")
    op.drop_column("users", "ban_until")
    op.drop_column("users", "ban_reason")
