from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

class RemnawaveProfileCleanupJob(Base):
    __tablename__ = "remnawave_profile_cleanup_jobs"
    __table_args__ = (
        CheckConstraint("remnawave_profile_id > 0", name="ck_remnawave_cleanup_positive_profile_id"),
        CheckConstraint(
            "status IN ('pending', 'dispatching', 'completed', 'blocked')",
            name="ck_remnawave_cleanup_status",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_remnawave_cleanup_attempt_count"),
        UniqueConstraint("remnawave_profile_id", name="uq_remnawave_cleanup_profile_id"),
        Index("ix_remnawave_cleanup_status_due", "status", "next_attempt_at", "id"),
        Index("ix_remnawave_cleanup_source_user", "source_user_id"),
        Index("ix_remnawave_cleanup_canonical_user", "canonical_user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    remnawave_profile_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    canonical_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    profile_username: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(
        String(32), default="account_merge", server_default="account_merge", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(16), default="pending", server_default="pending", nullable=False
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    claim_token: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(64))
    resolution: Mapped[str | None] = mapped_column(String(32))
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
