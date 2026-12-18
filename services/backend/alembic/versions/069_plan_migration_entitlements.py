from alembic import op
import sqlalchemy as sa


revision = "069"
down_revision = "068"
branch_labels = None
depends_on = None


_USERS_TO_RESYNC = """
    SELECT 1
    FROM users AS u
    WHERE u.current_plan_name = p.name
      AND u.plan_config_revision = 0
      AND u.remnawave_numeric_id IS NOT NULL
"""


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE users AS u
            SET device_addon_count = CASE
                    WHEN c.extra > 0 THEN c.live_addon + c.extra
                    ELSE u.device_addon_count
                END,
                device_addon_expires_at = CASE
                    WHEN c.extra > 0 THEN u.subscription_expires_at
                    ELSE u.device_addon_expires_at
                END,
                device_limit_override = NULL,
                device_limit_override_permanent = false,
                device_limit_override_source = NULL,
                plan_config_revision = 0
            FROM (
                SELECT DISTINCT ON (u2.id)
                    u2.id,
                    CASE
                        WHEN u2.device_addon_expires_at > now() THEN u2.device_addon_count
                        ELSE 0
                    END AS live_addon,
                    GREATEST(u2.device_limit_override - COALESCE(p.device_limit_default, 0), 0) AS extra
                FROM users AS u2
                JOIN plans AS p ON p.name = u2.current_plan_name
                WHERE u2.device_limit_override_source = 'migration'
                  AND u2.device_limit_override IS NOT NULL
                  AND u2.planless_migration_pending IS false
                ORDER BY u2.id, p.id
            ) AS c
            WHERE u.id = c.id
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE users AS u
            SET traffic_limit_override_bytes = NULL,
                traffic_limit_override_permanent = false,
                traffic_limit_override_source = NULL,
                plan_config_revision = 0
            WHERE u.traffic_limit_override_source = 'migration'
              AND u.planless_migration_pending IS false
              AND EXISTS (SELECT 1 FROM plans AS p WHERE p.name = u.current_plan_name)
            """
        )
    )
    op.execute(
        sa.text(
            f"""
            UPDATE plan_sync_jobs AS j
            SET target_revision = p.config_revision,
                cursor_user_id = 0,
                retry_count = 0,
                next_attempt_at = now()
            FROM plans AS p
            WHERE j.plan_id = p.id
              AND j.status IN ('pending', 'running')
              AND EXISTS ({_USERS_TO_RESYNC})
            """
        )
    )
    op.execute(
        sa.text(
            f"""
            INSERT INTO plan_sync_jobs (plan_id, target_revision)
            SELECT p.id, p.config_revision
            FROM plans AS p
            WHERE EXISTS ({_USERS_TO_RESYNC})
              AND NOT EXISTS (
                  SELECT 1
                  FROM plan_sync_jobs AS j
                  WHERE j.plan_id = p.id
                    AND j.status IN ('pending', 'running')
              )
            """
        )
    )


def downgrade() -> None:
    pass
