from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Privilege(Base):
    __tablename__ = "privileges"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    auto_assign_min_topup: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    plan_discounts: Mapped[list["PrivilegePlanDiscount"]] = relationship(
        "PrivilegePlanDiscount", back_populates="privilege", cascade="all, delete-orphan"
    )


class PrivilegePlanDiscount(Base):
    __tablename__ = "privilege_plan_discounts"
    __table_args__ = (UniqueConstraint("privilege_id", "plan_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    privilege_id: Mapped[int] = mapped_column(ForeignKey("privileges.id", ondelete="CASCADE"), nullable=False)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"), nullable=False)
    discount_percent: Mapped[int] = mapped_column(Integer, nullable=False)
    period_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list)

    privilege: Mapped["Privilege"] = relationship("Privilege", back_populates="plan_discounts")
    plan: Mapped["Plan"] = relationship("Plan")  # noqa: F821
