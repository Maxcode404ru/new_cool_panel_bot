from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


PAYMENT_SYSTEM_PROVIDERS = (
    "heleket",
    "platega",
    "moxin",
    "2328pay",
    "cispay",
    "anore",
    "rollypay",
    "telegram_stars",
)


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        Index("ix_payments_status_provider", "status", "provider"),
        Index(
            "ix_payments_referral_reconciliation",
            "status", "referral_reward_processed_at", "id",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    uuid: Mapped[UUID] = mapped_column(
        Uuid, unique=True, nullable=False, default=uuid4, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id"))
    plan_period_id: Mapped[int | None] = mapped_column(ForeignKey("plan_periods.id", ondelete="SET NULL"))
    gift_duration_days: Mapped[int | None] = mapped_column(Integer)
    autopay_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("autopay_attempts.id", ondelete="SET NULL"), unique=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(32), default="RUB")
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(256))
    provider_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    provider_rub_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    provider_shop_id: Mapped[int | None] = mapped_column(Integer)
    provider_order_id: Mapped[str | None] = mapped_column(String(64))
    platega_customer_key: Mapped[str | None] = mapped_column(String(256))
    platega_customer_id: Mapped[str | None] = mapped_column(String(64))
    stars_request_key: Mapped[UUID | None] = mapped_column(Uuid, unique=True)
    stars_request_hash: Mapped[str | None] = mapped_column(String(64))
    invoice_dispatch_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    payment_type: Mapped[str] = mapped_column(String(16), nullable=False)
    payment_url: Mapped[str | None] = mapped_column(String(512))
    display_amount: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    display_currency: Mapped[str | None] = mapped_column(String(16))
    qr_data: Mapped[str | None] = mapped_column(Text)

    promo_code: Mapped[str | None] = mapped_column(String(64))
    promo_type: Mapped[str | None] = mapped_column(String(24))
    promo_days: Mapped[int | None] = mapped_column(Integer)
    promo_plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"))
    promo_discount_percent: Mapped[int | None] = mapped_column(Integer)

    payment_method: Mapped[str | None] = mapped_column(String(32))

    pending_purchase_plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"))
    pending_purchase_period_id: Mapped[int | None] = mapped_column(
        ForeignKey("plan_periods.id", ondelete="SET NULL")
    )
    pending_purchase_promo_code: Mapped[str | None] = mapped_column(String(64))
    pending_purchase_is_gift: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    pending_purchase_result_payment_id: Mapped[int | None] = mapped_column(
        ForeignKey("payments.id", ondelete="SET NULL")
    )
    pending_purchase_consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    device_addon_quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pending_purchase_device_addon_quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    device_addon_target: Mapped[int | None] = mapped_column(Integer)

    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    referral_reward_processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmation_method: Mapped[str | None] = mapped_column(String(32))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    check_count: Mapped[int] = mapped_column(Integer, default=0)
    status_check_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_confirmed_status: Mapped[str | None] = mapped_column(String(32))
    provider_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    terminal_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_dispute_status: Mapped[str | None] = mapped_column(String(32))
    provider_dispute_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_webhook_delivery_id: Mapped[str | None] = mapped_column(String(128))

    settles_in_rub: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    usd_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    usd_rub_rate_at_payment: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped["User | None"] = relationship("User", back_populates="payments")  # noqa: F821
    plan: Mapped["Plan | None"] = relationship("Plan", back_populates="payments", foreign_keys=[plan_id])  # noqa: F821
    plan_period: Mapped["PlanPeriod | None"] = relationship(  # noqa: F821
        "PlanPeriod", foreign_keys=[plan_period_id]
    )
    promo_plan: Mapped["Plan | None"] = relationship("Plan", foreign_keys=[promo_plan_id])  # noqa: F821
