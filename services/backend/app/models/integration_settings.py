from datetime import datetime

from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AdminIntegrationSettings(Base):
    __tablename__ = "admin_integration_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    remnawave_url: Mapped[str | None] = mapped_column(String(512))
    s3_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    s3_url: Mapped[str | None] = mapped_column(String(512))
    s3_bucket: Mapped[str | None] = mapped_column(String(256))
    s3_bucket_dir: Mapped[str] = mapped_column(String(256), default="ttxvpn-backup", nullable=False)
    s3_region: Mapped[str] = mapped_column(String(64), default="us-east-1", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class PaymentProviderSettings(Base):
    __tablename__ = "payment_provider_settings"

    provider: Mapped[str] = mapped_column(String(16), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)
    webhook_path: Mapped[str] = mapped_column(String(256), nullable=False)
    description_subscription_ru: Mapped[str | None] = mapped_column(Text)
    description_subscription_en: Mapped[str | None] = mapped_column(Text)
    description_topup_ru: Mapped[str | None] = mapped_column(Text)
    description_topup_en: Mapped[str | None] = mapped_column(Text)
    shop_id: Mapped[int | None] = mapped_column(Integer)
    payment_timeout_minutes: Mapped[int | None] = mapped_column(Integer)
    stars_to_rub_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
