from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


PLAN_SYNC_JOB_STATUSES = ("pending", "running", "completed", "completed_with_errors", "failed")


class PlanSyncJob(Base):
    __tablename__ = "plan_sync_jobs"
    __table_args__ = (
        Index(
            "uq_plan_sync_jobs_open_plan", "plan_id", unique=True,
            postgresql_where=text("status IN ('pending', 'running')"),
        ),
        Index("ix_plan_sync_jobs_due", "status", "next_attempt_at", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"), nullable=False)
    target_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    cursor_user_id: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", server_default="pending", nullable=False)
    attempted_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    succeeded_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    errors: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
