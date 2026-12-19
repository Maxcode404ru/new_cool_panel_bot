from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, func, literal_column
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class TelegramCommunityDiscountSettings(Base):
    __tablename__ = "telegram_community_discount_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    chat_id: Mapped[str | None] = mapped_column(String(64))
    chat_title_override: Mapped[str | None] = mapped_column(String(128))
    resolved_chat_title: Mapped[str | None] = mapped_column(String(128))
    join_url_override: Mapped[str | None] = mapped_column(String(512))
    resolved_join_url: Mapped[str | None] = mapped_column(String(512))
    discount_percent: Mapped[int] = mapped_column(Integer, default=10, server_default="10", nullable=False)
    plan_ids: Mapped[list[int]] = mapped_column(
        ARRAY(Integer), default=list, server_default="{}", nullable=False
    )
    benefits: Mapped[dict] = mapped_column(
        JSONB,
        default=lambda: {"discount_enabled": True, "free_subscription": None},
        server_default=literal_column("'{\"discount_enabled\":true,\"free_subscription\":null}'::jsonb"),
        nullable=False,
    )
    bot_admin_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class TelegramCommunityMembership(Base):
    __tablename__ = "telegram_community_memberships"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, nullable=False
    )
    chat_id: Mapped[str] = mapped_column(String(64), primary_key=True, nullable=False)
    is_member: Mapped[bool] = mapped_column(Boolean, nullable=False)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_update_id: Mapped[int | None] = mapped_column(BigInteger)


class TelegramCommunityFreeSubscriptionClaim(Base):
    __tablename__ = "telegram_community_free_subscription_claims"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, nullable=False
    )
    plan_id: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_days: Mapped[int] = mapped_column(Integer, nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
