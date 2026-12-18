from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

GIFT_STATUS_AVAILABLE = "available"
GIFT_STATUS_ACTIVATING = "activating"
GIFT_STATUS_ACTIVATED = "activated"
GIFT_STATUS_REVOKED = "revoked"
GIFT_STATUS_REVIEW = "review"


class GiftCode(Base):
    __tablename__ = "gift_codes"
    __table_args__ = (
        UniqueConstraint("code", name="uq_gift_codes_code"),
        UniqueConstraint("payment_id", name="uq_gift_codes_payment_id"),
        Index("ix_gift_codes_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    payment_id: Mapped[int | None] = mapped_column(
        ForeignKey("payments.id", ondelete="SET NULL"), nullable=True
    )
    purchaser_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"))
    plan_period_id: Mapped[int | None] = mapped_column(
        ForeignKey("plan_periods.id", ondelete="SET NULL")
    )
    purchased_duration_days: Mapped[int | None] = mapped_column(Integer)
    device_addon_quantity: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(16), default=GIFT_STATUS_AVAILABLE, server_default=GIFT_STATUS_AVAILABLE, nullable=False
    )
    activation_payment_id: Mapped[int | None] = mapped_column(
        ForeignKey("payments.id", ondelete="SET NULL")
    )
    activated_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
