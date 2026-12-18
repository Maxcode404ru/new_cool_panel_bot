from datetime import date, datetime
from uuid import uuid4

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Integer, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.dialects.postgresql import JSONB

from app.database import Base


class BackupStorage(Base):
    __tablename__ = "backup_storages"
    __table_args__ = (
        CheckConstraint("retention_days >= 0", name="ck_backup_storage_retention"),
        UniqueConstraint("endpoint", "bucket", "prefix", name="uq_backup_storage_location",
                         postgresql_nulls_not_distinct=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    endpoint: Mapped[str | None] = mapped_column(String(512))
    bucket: Mapped[str | None] = mapped_column(String(256))
    prefix: Mapped[str] = mapped_column(String(256), nullable=False, server_default="ttxvpn-backup")
    region: Mapped[str] = mapped_column(String(64), nullable=False, server_default="us-east-1")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    retention_days: Mapped[int] = mapped_column(Integer, nullable=False, server_default="3")
    access_secret_name: Mapped[str | None] = mapped_column(String(128))
    secret_secret_name: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class BackupSettings(Base):
    __tablename__ = "backup_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_backup_settings_singleton"),
        CheckConstraint("local_retention_days >= 0", name="ck_backup_settings_retention"),
        CheckConstraint("compression_level >= 0 AND compression_level <= 9", name="ck_backup_settings_compression"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    namespace: Mapped[str] = mapped_column(String(32), nullable=False, default=lambda: uuid4().hex)
    database_time: Mapped[str] = mapped_column(String(5), nullable=False, server_default="04:00")
    local_retention_days: Mapped[int] = mapped_column(Integer, nullable=False, server_default="3")
    compression_level: Mapped[int] = mapped_column(Integer, nullable=False, server_default="6")
    telegram_notify: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    telegram_send_file: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    telegram_target: Mapped[str | None] = mapped_column(String(128))
    pitr_storage_id: Mapped[int | None] = mapped_column(ForeignKey("backup_storages.id", ondelete="RESTRICT"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class BackupJob(Base):
    __tablename__ = "backup_jobs"
    __table_args__ = (
        CheckConstraint("kind IN ('recovery', 'logs')", name="ck_backup_job_kind"),
        CheckConstraint("status IN ('queued', 'running', 'completed', 'failed')", name="ck_backup_job_status"),
        UniqueConstraint("kind", "scheduled_for", name="uq_backup_job_schedule"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="queued")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    filename: Mapped[str | None] = mapped_column(String(128))
    error_code: Mapped[str | None] = mapped_column(String(64))
    delivery_results: Mapped[dict | None] = mapped_column(JSONB)
    scheduled_for: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
