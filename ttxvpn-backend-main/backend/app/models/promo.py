from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class PromoCode(Base):
    __tablename__ = "promo_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)

    promo_type: Mapped[str] = mapped_column(String(24), nullable=False)

    # ─── balance_topup ──────────────────────────────────────────────────────
    balance_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))

    # ─── subscription_days ──────────────────────────────────────────────────
    subscription_days: Mapped[int | None] = mapped_column(Integer)

    # ─── full_plan ───────────────────────────────────────────────────────────
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id"))
    plan_duration_days: Mapped[int | None] = mapped_column(Integer)

    # ─── discount ────────────────────────────────────────────────────────────
    discount_percent: Mapped[int | None] = mapped_column(Integer)
    discount_plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id"))
    discount_duration_hours: Mapped[int | None] = mapped_column(Integer)

    max_uses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    uses_count: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    plan: Mapped["Plan | None"] = relationship("Plan", foreign_keys=[plan_id])  # noqa: F821
    discount_plan: Mapped["Plan | None"] = relationship("Plan", foreign_keys=[discount_plan_id])  # noqa: F821
    uses: Mapped[list["PromoCodeUse"]] = relationship("PromoCodeUse", back_populates="promo_code")


class PromoCodeUse(Base):
    __tablename__ = "promo_code_uses"
    __table_args__ = (UniqueConstraint("promo_code_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    promo_code_id: Mapped[int] = mapped_column(ForeignKey("promo_codes.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    promo_code: Mapped["PromoCode"] = relationship("PromoCode", back_populates="uses")
    user: Mapped["User"] = relationship("User", back_populates="promo_uses")  # noqa: F821
