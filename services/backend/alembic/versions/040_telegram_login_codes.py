from alembic import op
import sqlalchemy as sa

revision = "040"
down_revision = "039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "telegram_login_codes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("poll_token_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_telegram_login_codes_code_hash", "telegram_login_codes", ["code_hash"], unique=True
    )
    op.create_index(
        "ix_telegram_login_codes_poll_token_hash", "telegram_login_codes", ["poll_token_hash"], unique=True
    )


def downgrade() -> None:
    op.drop_index("ix_telegram_login_codes_poll_token_hash", table_name="telegram_login_codes")
    op.drop_index("ix_telegram_login_codes_code_hash", table_name="telegram_login_codes")
    op.drop_table("telegram_login_codes")
