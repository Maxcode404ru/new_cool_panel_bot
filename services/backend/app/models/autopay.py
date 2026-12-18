from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, SmallInteger, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

AUTOPAY_ATTEMPT_STATUSES = (
    "pending", "charging", "charged_pending_provision", "succeeded",
    "failed_insufficient_balance", "failed_error", "failed_provisioning_refunded",
    "cancelled", "autopay_reconciliation_required",
)


class AutopayAttempt(Base):
    __tablename__ = "autopay_attempts"
    __table_args__ = (
        UniqueConstraint("user_id", "cycle_expires_at", "attempt_no", name="uq_autopay_attempt_cycle_slot"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    cycle_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempt_no: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    target_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"))
    addon_snapshot_recorded: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    addon_baseline_count: Mapped[int | None] = mapped_column(Integer)
    addon_baseline_pending_count: Mapped[int | None] = mapped_column(Integer)
    addon_baseline_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    panel_dispatch_started: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AutopayRefund(Base):
    __tablename__ = "autopay_refunds"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    autopay_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("autopay_attempts.id", ondelete="SET NULL"), unique=True,
    )
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    initiated_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
