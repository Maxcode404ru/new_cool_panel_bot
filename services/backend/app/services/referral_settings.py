from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminReferralSettings, User


DEFAULT_REFERRAL_CASHBACK_PERCENT = Decimal("10.00")
DEFAULT_REFERRAL_BONUS_MIN_TOPUP = 100
DEFAULT_REFERRAL_REFERRER_BONUS = 30
DEFAULT_REFERRAL_REFERRED_BONUS = 30


@dataclass(frozen=True)
class ReferralSettingsSnapshot:
    cashback_percent: Decimal
    bonus_min_topup: int
    referrer_bonus: int
    referred_bonus: int
    updated_at: datetime | None = None

    def for_user(self, user: User | None) -> "ReferralSettingsSnapshot":
        if user is None:
            return self
        return replace(
            self,
            cashback_percent=(
                user.referral_cashback_percent_override
                if user.referral_cashback_percent_override is not None
                else self.cashback_percent
            ),
            bonus_min_topup=(
                user.referral_bonus_min_topup_override
                if user.referral_bonus_min_topup_override is not None
                else self.bonus_min_topup
            ),
            referrer_bonus=(
                user.referral_referrer_bonus_override
                if user.referral_referrer_bonus_override is not None
                else self.referrer_bonus
            ),
            referred_bonus=(
                user.referral_referred_bonus_override
                if user.referral_referred_bonus_override is not None
                else self.referred_bonus
            ),
        )


def default_referral_settings() -> ReferralSettingsSnapshot:
    return ReferralSettingsSnapshot(
        cashback_percent=DEFAULT_REFERRAL_CASHBACK_PERCENT,
        bonus_min_topup=DEFAULT_REFERRAL_BONUS_MIN_TOPUP,
        referrer_bonus=DEFAULT_REFERRAL_REFERRER_BONUS,
        referred_bonus=DEFAULT_REFERRAL_REFERRED_BONUS,
    )


def _legacy_referral_settings() -> ReferralSettingsSnapshot:
    from app.config import settings

    return ReferralSettingsSnapshot(
        cashback_percent=Decimal(str(getattr(settings, "referral_cashback_percent", DEFAULT_REFERRAL_CASHBACK_PERCENT))),
        bonus_min_topup=int(getattr(settings, "referral_bonus_min_topup", DEFAULT_REFERRAL_BONUS_MIN_TOPUP)),
        referrer_bonus=int(getattr(settings, "referral_referrer_bonus", DEFAULT_REFERRAL_REFERRER_BONUS)),
        referred_bonus=int(getattr(settings, "referral_referred_bonus", DEFAULT_REFERRAL_REFERRED_BONUS)),
    )


def _from_row(row: AdminReferralSettings) -> ReferralSettingsSnapshot:
    return ReferralSettingsSnapshot(
        cashback_percent=row.cashback_percent,
        bonus_min_topup=row.bonus_min_topup,
        referrer_bonus=row.referrer_bonus,
        referred_bonus=row.referred_bonus,
        updated_at=row.updated_at,
    )


async def get_referral_settings(db: AsyncSession) -> ReferralSettingsSnapshot:
    row = await db.get(AdminReferralSettings, 1, populate_existing=True)
    return _from_row(row) if row is not None else _legacy_referral_settings()


async def get_effective_referral_settings(
    db: AsyncSession, user: User | None = None
) -> ReferralSettingsSnapshot:
    return (await get_referral_settings(db)).for_user(user)
