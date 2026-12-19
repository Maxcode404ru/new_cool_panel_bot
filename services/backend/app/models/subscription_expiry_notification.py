from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SubscriptionExpiryNotification(Base):
    __tablename__ = "subscription_expiry_notifications"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "threshold_days",
            "expires_on",
            name="uq_subscription_expiry_notification",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    threshold_days: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_on: Mapped[date] = mapped_column(Date, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
