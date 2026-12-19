from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "033"
down_revision = "032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bedolaga_migration_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(32), nullable=False, server_default="bedolaga"),
        sa.Column("file_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="analyzing"),
        sa.Column("stage", sa.String(24), nullable=False, server_default="upload"),
        sa.Column("migration_started_at", sa.DateTime(timezone=True)),
        sa.Column("config", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("analysis_snapshot", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("reconciliation_failures", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("total_selected", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("successful", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("merged", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("conflicts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("stopped_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_bedolaga_migration_sessions_file_sha256", "bedolaga_migration_sessions", ["file_sha256"])
    op.execute(
        "CREATE UNIQUE INDEX uq_one_running_bedolaga_session ON bedolaga_migration_sessions ((source)) "
        "WHERE status IN ('running', 'stop_requested', 'reconciling')"
    )

    op.create_table(
        "bedolaga_migration_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("bedolaga_migration_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_user_id", sa.Integer(), nullable=False),
        sa.Column("source_subscription_id", sa.Integer()),
        sa.Column("target_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("target_remnawave_numeric_id", sa.Integer()),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("stage", sa.String(24), nullable=False, server_default="execute_users"),
        sa.Column("existing_user_action", sa.String(8)),
        sa.Column("snapshot", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("warning_codes", postgresql.ARRAY(sa.String()), nullable=False, server_default="{}"),
        sa.Column("error_code", sa.String(64)),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("session_id", "source_user_id", name="uq_migration_item_session_source_user"),
    )
    op.create_index("ix_bedolaga_migration_items_session_id", "bedolaga_migration_items", ["session_id"])
    op.create_index("ix_bedolaga_migration_items_source_user_id", "bedolaga_migration_items", ["source_user_id"])


def downgrade() -> None:
    op.drop_table("bedolaga_migration_items")
    op.execute("DROP INDEX IF EXISTS uq_one_running_bedolaga_session")
    op.drop_table("bedolaga_migration_sessions")
