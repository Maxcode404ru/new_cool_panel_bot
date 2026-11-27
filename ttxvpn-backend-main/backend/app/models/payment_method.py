from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class PaymentMethod(Base):
    __tablename__ = "payment_methods"
    __table_args__ = (UniqueConstraint("provider", "method_key", name="uq_payment_method_provider_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    method_key: Mapped[str] = mapped_column(String(32), nullable=False)
    display_name_ru: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name_en: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    scope: Mapped[str] = mapped_column(String(8), default="both", nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    min_amount_rub: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    markup_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"), nullable=False)
    rate_to_rub: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    options: Mapped[list["PaymentMethodOption"]] = relationship(
        "PaymentMethodOption", back_populates="payment_method",
        cascade="all, delete-orphan", order_by="PaymentMethodOption.id",
    )


class PaymentMethodOption(Base):
    __tablename__ = "payment_method_options"
    __table_args__ = (UniqueConstraint("payment_method_id", "option_key", name="uq_payment_method_option_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_method_id: Mapped[int] = mapped_column(
        ForeignKey("payment_methods.id", ondelete="CASCADE"), index=True, nullable=False
    )
    option_key: Mapped[str] = mapped_column(String(32), nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    min_amount_rub: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    markup_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    payment_method: Mapped["PaymentMethod"] = relationship("PaymentMethod", back_populates="options")
