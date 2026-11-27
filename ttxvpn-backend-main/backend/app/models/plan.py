from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, DateTime, Index, Integer, LargeBinary, Numeric, String, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Plan(Base):
    __tablename__ = "plans"
    __table_args__ = (Index("uq_plans_name", "name", unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    short_name: Mapped[str | None] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(String(512))
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    duration_days: Mapped[int] = mapped_column(Integer, nullable=False)

    plan_type: Mapped[str] = mapped_column(String(16), nullable=False, default="periodic")
    name_ru: Mapped[str] = mapped_column(String(128), nullable=False)
    name_en: Mapped[str] = mapped_column(String(128), nullable=False)
    description_ru: Mapped[str | None] = mapped_column(String(512))
    description_en: Mapped[str | None] = mapped_column(String(512))

    traffic_limit_bytes: Mapped[int | None] = mapped_column(BigInteger)
    device_limit_default: Mapped[int] = mapped_column(Integer, default=3)

    # ─── periodic-only ───────────────────────────────────────────────────────
    device_limit_max: Mapped[int | None] = mapped_column(Integer)
    device_addon_price_per_30_days: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    traffic_addon_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    traffic_addon_price_per_gb: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    traffic_reset_mode: Mapped[str | None] = mapped_column(String(32))

    # ─── daily-only ──────────────────────────────────────────────────────────
    daily_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))

    # ─── trial-only ──────────────────────────────────────────────────────────
    trial_days: Mapped[int | None] = mapped_column(Integer)
    trial_carry_over_enabled: Mapped[bool | None] = mapped_column(Boolean)

    squad_ids: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    config_revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    icon_source_url: Mapped[str | None] = mapped_column(String(2048))
    icon_data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    icon_content_type: Mapped[str | None] = mapped_column(String(32))
    icon_revision: Mapped[int | None] = mapped_column(BigInteger)
    privilege_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    periods: Mapped[list["PlanPeriod"]] = relationship(
        "PlanPeriod", back_populates="plan", cascade="all, delete-orphan"
    )
    location_categories: Mapped[list["PlanLocationCategory"]] = relationship(
        cascade="all, delete-orphan", order_by="PlanLocationCategory.position"
    )
    locations: Mapped[list["PlanLocation"]] = relationship(cascade="all, delete-orphan")
    payments: Mapped[list["Payment"]] = relationship(
        "Payment", back_populates="plan", foreign_keys="Payment.plan_id"
    )  # noqa: F821
