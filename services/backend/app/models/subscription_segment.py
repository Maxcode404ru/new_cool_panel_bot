"""Persistent ordered subscription time and its possible gift sources."""

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SubscriptionSegment(Base):
    __tablename__ = "subscription_segments"
    __table_args__ = (
        CheckConstraint("remaining_seconds > 0", name="ck_subscription_segment_positive"),
        CheckConstraint("origin IN ('personal', 'gift')", name="ck_subscription_segment_origin"),
        UniqueConstraint("user_id", "position", name="uq_subscription_segment_position"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(BigInteger, nullable=False)
    remaining_seconds: Mapped[int] = mapped_column(BigInteger, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class SubscriptionSegmentGift(Base):
    __tablename__ = "subscription_segment_gifts"
    __table_args__ = (Index("ix_subscription_segment_gifts_gift_id", "gift_id"),)

    segment_id: Mapped[int] = mapped_column(ForeignKey("subscription_segments.id", ondelete="CASCADE"), primary_key=True)
    gift_id: Mapped[int] = mapped_column(ForeignKey("gift_codes.id", ondelete="RESTRICT"), primary_key=True)


class GiftRefundHold(Base):
    """The provider payment whose refund can pause a redeemed gift."""

    __tablename__ = "gift_refund_holds"
    __table_args__ = (Index("ix_gift_refund_holds_payment_id", "payment_id"),)

    gift_id: Mapped[int] = mapped_column(ForeignKey("gift_codes.id", ondelete="RESTRICT"), primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id", ondelete="RESTRICT"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
