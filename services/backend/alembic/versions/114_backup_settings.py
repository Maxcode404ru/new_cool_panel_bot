"""Add backup policies without changing the existing PITR configuration."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from uuid import uuid4

revision = "114"
down_revision = "113"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "backup_storages",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(128), nullable=False, unique=True),
        sa.Column("endpoint", sa.String(512)),
        sa.Column("bucket", sa.String(256)),
        sa.Column("prefix", sa.String(256), nullable=False, server_default="ttxvpn-backup"),
        sa.Column("region", sa.String(64), nullable=False, server_default="us-east-1"),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("retention_days", sa.Integer, nullable=False, server_default="3"),
        sa.Column("access_secret_name", sa.String(128)),
        sa.Column("secret_secret_name", sa.String(128)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("retention_days >= 0", name="ck_backup_storage_retention"),
        sa.UniqueConstraint("endpoint", "bucket", "prefix", name="uq_backup_storage_location",
                            postgresql_nulls_not_distinct=True),
    )
    op.create_table(
        "backup_settings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("namespace", sa.String(32), nullable=False),
        sa.Column("database_time", sa.String(5), nullable=False, server_default="04:00"),
        sa.Column("local_retention_days", sa.Integer, nullable=False, server_default="3"),
        sa.Column("compression_level", sa.Integer, nullable=False, server_default="6"),
        sa.Column("telegram_notify", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("telegram_send_file", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("telegram_target", sa.String(128)),
        sa.Column("pitr_storage_id", sa.Integer, sa.ForeignKey("backup_storages.id", ondelete="RESTRICT")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("id = 1", name="ck_backup_settings_singleton"),
        sa.CheckConstraint("local_retention_days >= 0", name="ck_backup_settings_retention"),
        sa.CheckConstraint("compression_level >= 0 AND compression_level <= 9", name="ck_backup_settings_compression"),
    )
    op.create_table(
        "backup_jobs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("attempt_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("filename", sa.String(128)),
        sa.Column("error_code", sa.String(64)),
        sa.Column("delivery_results", JSONB),
        sa.Column("scheduled_for", sa.Date),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("kind IN ('recovery', 'logs')", name="ck_backup_job_kind"),
        sa.CheckConstraint("status IN ('queued', 'running', 'completed', 'failed')", name="ck_backup_job_status"),
        sa.UniqueConstraint("kind", "scheduled_for", name="uq_backup_job_schedule"),
    )
    op.execute("""
        INSERT INTO backup_storages
            (name, endpoint, bucket, prefix, region, enabled, retention_days, access_secret_name, secret_secret_name)
        SELECT 'Existing S3', rtrim(s3_url, '/'), s3_bucket, trim(both '/' from s3_bucket_dir), s3_region, s3_enabled, 0,
               's3_backup_access', 's3_backup_secret'
        FROM admin_integration_settings
        WHERE id = 1 AND (s3_enabled OR s3_url IS NOT NULL OR s3_bucket IS NOT NULL)
    """)
    op.execute(sa.text("""
        INSERT INTO backup_settings (id, namespace, pitr_storage_id)
        VALUES (1, :namespace, (SELECT id FROM backup_storages WHERE name = 'Existing S3' AND enabled))
    """).bindparams(namespace=uuid4().hex))


def downgrade() -> None:
    op.drop_table("backup_jobs")
    op.drop_table("backup_settings")
    op.drop_table("backup_storages")
