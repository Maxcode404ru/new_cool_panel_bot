from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        Index("ix_users_current_plan_name", "current_plan_name"),
        Index("ix_users_plan_sync_cursor", "current_plan_name", "plan_config_revision", "id"),
        Index("ix_users_traffic_reset_anchor", "subscription_status", "traffic_reset_anchor_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, index=True)
    platega_customer_key: Mapped[str | None] = mapped_column(String(256))
    platega_customer_id: Mapped[str | None] = mapped_column(String(64))
    username: Mapped[str | None] = mapped_column(String(64))
    first_name: Mapped[str | None] = mapped_column(String(128))
    last_name: Mapped[str | None] = mapped_column(String(128))
    photo_url: Mapped[str | None] = mapped_column(String(512))
    language_code: Mapped[str] = mapped_column(String(5), default="ru")
    language_selected: Mapped[bool] = mapped_column(Boolean, default=False)
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_banned: Mapped[bool] = mapped_column(Boolean, default=False)
    ban_reason: Mapped[str | None] = mapped_column(String(255))
    ban_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bot_blocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # ─── Remnawave ───────────────────────────────────────────────────────────
    remnawave_uuid: Mapped[str | None] = mapped_column(String(36), unique=True)
    remnawave_username: Mapped[str | None] = mapped_column(String(64), unique=True)
    remnawave_description: Mapped[str | None] = mapped_column(String(512))
    remnawave_description_synced: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    remnawave_restore_pending: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    remnawave_expiry_cleanup_done: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    subscription_url: Mapped[str | None] = mapped_column(String(512))
    remnawave_numeric_id: Mapped[int | None] = mapped_column(unique=True)
    remnawave_short_uuid: Mapped[str | None] = mapped_column(String(64), unique=True)
    remnawave_profile_snapshot: Mapped[dict | None] = mapped_column(JSONB)

    # ─── Subscription ────────────────────────────────────────────────────────
    subscription_status: Mapped[str] = mapped_column(String(16), default="inactive")
    subscription_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    subscription_state_locked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    subscription_frozen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    subscription_segments_accounted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    subscription_frozen_seconds: Mapped[int | None] = mapped_column(BigInteger)
    traffic_limit_bytes: Mapped[int | None] = mapped_column(BigInteger)
    traffic_used_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    traffic_reset_anchor_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    traffic_reset_last_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # ─── Balance ─────────────────────────────────────────────────────────────
    balance: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))

    # ─── Referral ────────────────────────────────────────────────────────────
    referral_code: Mapped[str] = mapped_column(String(32), unique=True)
    referred_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    was_referred: Mapped[bool] = mapped_column(Boolean, default=False)
    referral_cashback_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    referral_cashback_percent_override: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    referral_bonus_min_topup_override: Mapped[int | None] = mapped_column(Integer)
    referral_referrer_bonus_override: Mapped[int | None] = mapped_column(Integer)
    referral_referred_bonus_override: Mapped[int | None] = mapped_column(Integer)

    first_topup_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # ─── Current plan ────────────────────────────────────────────────────────
    current_plan_name: Mapped[str | None] = mapped_column(String(128))
    current_plan_period_id: Mapped[int | None] = mapped_column(ForeignKey("plan_periods.id", ondelete="SET NULL"))
    plan_config_revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    planless_migration_pending: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    autopay_enabled: Mapped[bool] = mapped_column(Boolean, server_default="true", nullable=False)

    # ─── Privilege and campaign ──────────────────────────────────────────────
    privilege_id: Mapped[int] = mapped_column(ForeignKey("privileges.id"), nullable=False, default=1)

    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("campaigns.id", ondelete="SET NULL"))
    registration_method: Mapped[str | None] = mapped_column(String(16))

    # ─── Settings ────────────────────────────────────────────────────────────
    notifications_muted: Mapped[bool] = mapped_column(Boolean, default=False)

    # ─── Trial ───────────────────────────────────────────────────────────────
    trial_used: Mapped[bool] = mapped_column(Boolean, default=False)

    # ─── Activity ────────────────────────────────────────────────────────────
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # ─── Personal overrides ──────────────────────────────────────────────────
    traffic_limit_override_bytes: Mapped[int | None] = mapped_column(BigInteger)
    traffic_limit_override_permanent: Mapped[bool] = mapped_column(Boolean, default=False)
    traffic_limit_override_source: Mapped[str | None] = mapped_column(String(16))
    device_limit_override: Mapped[int | None] = mapped_column(Integer)
    device_limit_override_permanent: Mapped[bool] = mapped_column(Boolean, default=False)
    device_limit_override_source: Mapped[str | None] = mapped_column(String(16))

    # ─── Device add-ons ──────────────────────────────────────────────────────
    device_addon_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    device_addon_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    device_addon_pending_count: Mapped[int | None] = mapped_column(Integer)

    # ─── Pending discount ────────────────────────────────────────────────────
    active_discount_percent: Mapped[int | None] = mapped_column(Integer)
    active_discount_plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"))
    active_discount_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active_discount_promo_code: Mapped[str | None] = mapped_column(String(64))

    # ─── Account merge ───────────────────────────────────────────────────────
    merged_into_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.clock_timestamp()
    )

    referred_by: Mapped["User | None"] = relationship("User", remote_side="User.id", foreign_keys=[referred_by_id])
    payments: Mapped[list["Payment"]] = relationship("Payment", back_populates="user", passive_deletes=True)  # noqa: F821
    promo_uses: Mapped[list["PromoCodeUse"]] = relationship("PromoCodeUse", back_populates="user", passive_deletes=True)  # noqa: F821
