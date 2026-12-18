from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AdminNotificationSettings(Base):
    __tablename__ = "admin_notification_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    notification_chat: Mapped[str | None] = mapped_column(String(128))
    error_chat: Mapped[str | None] = mapped_column(String(128))
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Moscow")
    events: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    ticket_main_chat: Mapped[str | None] = mapped_column(String(128))
    ticket_category_chats: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    ticket_followup_delay_minutes: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    ticket_sla_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    ticket_sla_hours: Mapped[int] = mapped_column(Integer, default=24, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AdminUpdateRepository(Base):
    __tablename__ = "admin_update_repositories"

    service: Mapped[str] = mapped_column(String(16), primary_key=True)
    repository: Mapped[str] = mapped_column(String(256), nullable=False)
    branch: Mapped[str] = mapped_column(String(256), nullable=False, default="main")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    check_interval_hours: Mapped[int] = mapped_column(Integer, default=24, nullable=False)
    current_version: Mapped[str | None] = mapped_column(String(64))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_release_tag: Mapped[str | None] = mapped_column(String(128))
    last_release_url: Mapped[str | None] = mapped_column(String(512))
    latest_release_tag: Mapped[str | None] = mapped_column(String(128))
    latest_release_url: Mapped[str | None] = mapped_column(String(512))
    update_available: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    update_command: Mapped[str | None] = mapped_column(String(512))
    last_error: Mapped[str | None] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AdminMaintenanceSettings(Base):
    __tablename__ = "admin_maintenance_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    mode: Mapped[str] = mapped_column(String(16), default="off", nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    message_ru: Mapped[str] = mapped_column(Text, default="", nullable=False)
    message_en: Mapped[str] = mapped_column(Text, default="", nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AdminInformationVisibility(Base):
    __tablename__ = "admin_information_visibility"

    id: Mapped[int] = mapped_column(primary_key=True)
    news: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    faq: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    documents: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AdminRateLimitSettings(Base):
    __tablename__ = "admin_rate_limit_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    global_window_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    global_requests: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    global_burst: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AdminRateLimitRule(Base):
    __tablename__ = "admin_rate_limit_rules"

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    identity: Mapped[str] = mapped_column(String(16), nullable=False)
    window_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    requests: Mapped[int] = mapped_column(Integer, nullable=False)
    burst: Mapped[int] = mapped_column(Integer, nullable=False)
    client_types: Mapped[str] = mapped_column(String(16), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AdminTurnstileSettings(Base):
    __tablename__ = "admin_turnstile_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    mode: Mapped[str] = mapped_column(String(16), default="disabled", nullable=False)
    scope: Mapped[str] = mapped_column(String(24), default="user_interface", nullable=False)
    cooldown_minutes: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    telegram_mini_app_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    site_key: Mapped[str | None] = mapped_column(String(512))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AdminPaymentSettings(Base):
    __tablename__ = "admin_payment_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    webhook_base_url: Mapped[str] = mapped_column(
        String(512), default="https://payment.example.com", nullable=False
    )
    check_interval_minutes: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    check_max_hours: Mapped[int] = mapped_column(Integer, default=24, nullable=False)
    check_cooldown_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    recreate_cooldown_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    balance_topup_max_amount: Mapped[int] = mapped_column(Integer, default=1_000_000, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AdminBotRuntimeSettings(Base):
    __tablename__ = "admin_bot_runtime_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    stars_min_amount: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    heartbeat_interval_seconds: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AdminReferralSettings(Base):
    __tablename__ = "admin_referral_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    cashback_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("10.00"), nullable=False)
    bonus_min_topup: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    referrer_bonus: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    referred_bonus: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
