"""Durable intent for subscription delivery to Remnawave."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SubscriptionProvisioning(Base):
    __tablename__ = "subscription_provisioning"
    __table_args__ = (
        Index("ix_subscription_provisioning_status_id", "status", "id"),
        Index("uq_subscription_provisioning_open_user", "user_id", unique=True,
              postgresql_where=text("status IN ('prepared', 'dispatching', 'reconciliation_required')")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"), unique=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    baseline: Mapped[dict] = mapped_column(JSONB, nullable=False)
    entitlement: Mapped[dict] = mapped_column(JSONB, nullable=False)
    request_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    dispatch_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SubscriptionBalanceDebit(Base):
    """Immutable link between a balance debit and its subscription payment."""

    __tablename__ = "subscription_balance_debits"
    __table_args__ = (CheckConstraint("amount >= 0 AND balance_after = balance_before - amount",
                                      name="ck_subscription_balance_debit"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"), unique=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    balance_before: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
