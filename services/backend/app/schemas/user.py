from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class UserCreate(BaseModel):
    telegram_id: int
    username: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    referral_code_used: str | None = None
    campaign_label: str | None = None


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    telegram_id: int
    username: str | None
    first_name: str | None
    last_name: str | None
    language_code: str
    language_selected: bool
    terms_accepted_at: datetime | None
    is_banned: bool
    ban_reason: str | None
    ban_until: datetime | None
    remnawave_uuid: str | None
    remnawave_numeric_id: int | None
    subscription_url: str | None
    subscription_status: str
    subscription_expires_at: datetime | None
    subscription_frozen_at: datetime | None = None
    subscription_frozen_seconds: int | None = None
    gift_hold_status: str | None = None
    traffic_limit_bytes: int | None
    traffic_used_bytes: int
    traffic_reset_mode: str | None = None
    traffic_reset_at: datetime | None = None
    balance: Decimal
    referral_code: str
    referred_by_id: int | None
    first_topup_at: datetime | None
    current_plan_name: str | None
    current_plan_display_name: str | None = None
    notifications_muted: bool
    privilege_id: int
    created_at: datetime


class UserUpdate(BaseModel):
    username: str | None = None
    first_name: str | None = None
    last_name: str | None = None


class UserLanguageUpdate(BaseModel):
    language_code: str


class UserSettingsUpdate(BaseModel):
    notifications_muted: bool
