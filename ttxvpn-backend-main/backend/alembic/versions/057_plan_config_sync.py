from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "057"
down_revision = "056"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "plans",
        sa.Column("config_revision", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "users",
        sa.Column("plan_config_revision", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "users",
        sa.Column("planless_migration_pending", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "users",
        sa.Column("traffic_limit_override_source", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("device_limit_override_source", sa.String(length=16), nullable=True),
    )

    op.create_index("ix_plans_name", "plans", ["name"])
    op.create_index("ix_users_current_plan_name", "users", ["current_plan_name"])
    op.create_index(
        "ix_users_plan_sync_cursor", "users", ["current_plan_name", "plan_config_revision", "id"]
    )

    op.create_table(
        "plan_sync_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "plan_id", sa.Integer(), sa.ForeignKey("plans.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("target_revision", sa.Integer(), nullable=False),
        sa.Column("cursor_user_id", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("attempted_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("succeeded_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "errors", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_plan_sync_jobs_open_plan",
        "plan_sync_jobs",
        ["plan_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'running')"),
    )
    op.create_index(
        "ix_plan_sync_jobs_due", "plan_sync_jobs", ["status", "next_attempt_at", "id"]
    )

    op.execute(
        sa.text(
            """
            UPDATE users AS u
            SET device_limit_override_source = 'migration'
            WHERE u.device_limit_override IS NOT NULL
              AND EXISTS (
                SELECT 1
                FROM bedolaga_migration_items AS i
                WHERE i.target_user_id = u.id
                  AND i.status IN ('successful', 'merged')
                  AND (i.snapshot #>> '{source_subscription,device_limit}') ~ '^[0-9]+$'
                  AND u.device_limit_override =
                      (i.snapshot #>> '{source_subscription,device_limit}')::integer
              )
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE users AS u
            SET traffic_limit_override_source = 'migration'
            WHERE u.traffic_limit_override_bytes IS NOT NULL
              AND EXISTS (
                SELECT 1
                FROM bedolaga_migration_items AS i
                WHERE i.target_user_id = u.id
                  AND i.status IN ('successful', 'merged')
                  AND (i.snapshot #>> '{source_subscription,traffic_limit_gb}')
                      ~ '^[0-9]+(\\.[0-9]+)?$'
                  AND u.traffic_limit_override_bytes = (
                      (i.snapshot #>> '{source_subscription,traffic_limit_gb}')::numeric
                      * 1073741824
                  )::bigint
              )
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE users
            SET device_limit_override_source = 'admin'
            WHERE device_limit_override IS NOT NULL
              AND device_limit_override_source IS NULL
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE users
            SET traffic_limit_override_source = 'admin'
            WHERE traffic_limit_override_bytes IS NOT NULL
              AND traffic_limit_override_source IS NULL
            """
        )
    )

    op.execute(
        sa.text(
            """
            UPDATE users AS u
            SET planless_migration_pending = true
            WHERE EXISTS (
                SELECT 1
                FROM bedolaga_migration_items AS i
                JOIN bedolaga_migration_sessions AS s ON s.id = i.session_id
                WHERE i.target_user_id = u.id
                  AND i.status IN ('successful', 'merged')
                  AND (i.snapshot ? 'source_subscription')
                  AND NULLIF(
                      s.config -> 'tariff_mapping' ->
                      COALESCE(i.snapshot #>> '{source_subscription,tariff_id}', 'null') ->>
                      'plan_id',
                      ''
                  ) IS NULL
            )
            """
        )
    )

    op.execute(
        sa.text(
            """
            INSERT INTO plan_sync_jobs (plan_id, target_revision)
            SELECT p.id, p.config_revision
            FROM plans AS p
            WHERE EXISTS (
                SELECT 1
                FROM users AS u
                WHERE u.current_plan_name = p.name
                  AND u.remnawave_numeric_id IS NOT NULL
            )
            """
        )
    )


def downgrade() -> None:
    op.drop_index("ix_plan_sync_jobs_due", table_name="plan_sync_jobs")
    op.drop_index("uq_plan_sync_jobs_open_plan", table_name="plan_sync_jobs")
    op.drop_table("plan_sync_jobs")
    op.drop_index("ix_users_plan_sync_cursor", table_name="users")
    op.drop_index("ix_users_current_plan_name", table_name="users")
    op.drop_index("ix_plans_name", table_name="plans")
    op.drop_column("users", "device_limit_override_source")
    op.drop_column("users", "traffic_limit_override_source")
    op.drop_column("users", "planless_migration_pending")
    op.drop_column("users", "plan_config_revision")
    op.drop_column("plans", "config_revision")
