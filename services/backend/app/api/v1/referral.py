from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, InternalAuth
from app.models import User
from app.services import user_service
from app.services.referral_settings import get_effective_referral_settings

router = APIRouter(prefix="/referral", tags=["referral"])


class ReferralInfo(BaseModel):
    referral_code: str
    referral_count: int
    referred_by: str | None = None
    cashback_percent: float
    bonus_min_topup: int
    referrer_bonus: int
    referred_bonus: int


@router.get("/{telegram_id}", response_model=ReferralInfo, dependencies=[InternalAuth])
async def get_referral_info(telegram_id: int, db: AsyncSession = DB):
    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    count_result = await db.execute(
        select(func.count()).where(User.referred_by_id == user.id)
    )
    referral_count = count_result.scalar() or 0

    referred_by_code: str | None = None
    if user.referred_by_id:
        ref_result = await db.execute(select(User).where(User.id == user.referred_by_id))
        referrer = ref_result.scalar_one_or_none()
        if referrer:
            referred_by_code = referrer.referral_code

    referral_settings = await get_effective_referral_settings(db, user)

    return ReferralInfo(
        referral_code=user.referral_code,
        referral_count=referral_count,
        referred_by=referred_by_code,
        cashback_percent=float(referral_settings.cashback_percent),
        bonus_min_topup=referral_settings.bonus_min_topup,
        referrer_bonus=referral_settings.referrer_bonus,
        referred_bonus=referral_settings.referred_bonus,
    )
