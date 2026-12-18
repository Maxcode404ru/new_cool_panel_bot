from datetime import datetime

from sqlalchemy import ARRAY, Boolean, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

MIGRATION_SESSION_STATUSES = (
    "analyzing", "ready", "running", "stop_requested", "stopped",
    "reconciling", "completed", "completed_with_errors", "failed",
)
MIGRATION_SESSION_STAGES = (
    "upload", "analyze", "configure", "execute_users",
    "execute_referrals", "reconcile", "done",
)
MIGRATION_ITEM_STATUSES = (
    "pending", "running", "successful", "merged", "skipped", "excluded", "conflict", "failed",
)

ACTIVE_LOCK_STATUSES = ("running", "stop_requested", "reconciling")


class MigrationSession(Base):
    __tablename__ = "bedolaga_migration_sessions"
    __table_args__ = (
        Index(
            "uq_one_running_bedolaga_session", "source", unique=True,
            postgresql_where=text("status IN ('running', 'stop_requested', 'reconciling')"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(32), default="bedolaga", nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="analyzing", nullable=False)
    stage: Mapped[str] = mapped_column(String(24), default="upload", nullable=False)
    migration_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    config: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    analysis_snapshot: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    reconciliation_failures: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)

    total_selected: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    successful: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    merged: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conflicts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MigrationItem(Base):
    __tablename__ = "bedolaga_migration_items"
    __table_args__ = (UniqueConstraint("session_id", "source_user_id", name="uq_migration_item_session_source_user"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("bedolaga_migration_sessions.id", ondelete="CASCADE"), index=True, nullable=False)
    source_user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    source_subscription_id: Mapped[int | None] = mapped_column(Integer)
    target_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    target_remnawave_numeric_id: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    stage: Mapped[str] = mapped_column(String(24), default="execute_users", nullable=False)
    existing_user_action: Mapped[str | None] = mapped_column(String(8))
    existing_user_match: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    warning_codes: Mapped[list[str]] = mapped_column(ARRAY(String), default=list, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(500))
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conflict_resolution: Mapped[dict | None] = mapped_column(JSONB)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
