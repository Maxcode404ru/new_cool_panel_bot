from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Query, status
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import DB, CabinetAuth
from app.models import ReferralCode, ReferralEarning, User
from app.services import user_service
from app.services.referral_settings import get_effective_referral_settings
from app.api.v1.me_common import _PAGE_SIZES, _get_session_user
from app.services.user.referrals import referral_display_name

router = APIRouter(prefix="/me", tags=["cabinet"])


class CabinetReferralSummary(BaseModel):
    referral_code: str
    referral_code_kind: str
    referrals_count: int
    cashback_total: Decimal
    referrals_active_count: int
    cashback_percent: str
    earnings_today: str
    earnings_month: str
    earnings_all_time: str
    min_topup_for_bonus: str
    referrer_bonus_amount: str
    referred_bonus_amount: str


class CabinetReferralInvitedItem(BaseModel):
    name: str
    registered_at: datetime
    status: str


class CabinetReferralInvitedResponse(BaseModel):
    items: list[CabinetReferralInvitedItem]
    total: int
    page: int
    page_size: int


class CabinetReferralOperationItem(BaseModel):
    referred_user_name: str
    amount: Decimal
    is_bonus: bool
    created_at: datetime


class CabinetReferralOperationsResponse(BaseModel):
    items: list[CabinetReferralOperationItem]
    total: int
    page: int
    page_size: int


class CabinetReferralBindRequest(BaseModel):
    code: str


class CabinetReferralBindResponse(BaseModel):
    success: bool
    reason: str


class CabinetReferralCodeUpdateRequest(BaseModel):
    code: str


class CabinetReferralCodeUpdateResponse(BaseModel):
    success: bool
    reason: str
    referral_code: str


@router.get("/referral", response_model=CabinetReferralSummary)
async def get_me_referral(session: dict = CabinetAuth, db: AsyncSession = DB):
    user = await _get_session_user(db, session)
    referral_settings = await get_effective_referral_settings(db, user)

    count_result = await db.execute(
        select(func.count()).where(User.referred_by_id == user.id)
    )
    referrals_count = count_result.scalar() or 0

    active_count_result = await db.execute(
        select(func.count(func.distinct(ReferralEarning.referred_id))).where(
            ReferralEarning.referrer_id == user.id, ReferralEarning.is_bonus.is_(True)
        )
    )
    referrals_active_count = active_count_result.scalar() or 0

    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = now - timedelta(days=30)
    earnings_result = await db.execute(
        select(
            func.coalesce(
                func.sum(case((ReferralEarning.created_at >= today_start, ReferralEarning.amount))), 0
            ).label("today"),
            func.coalesce(
                func.sum(case((ReferralEarning.created_at >= month_start, ReferralEarning.amount))), 0
            ).label("month"),
        ).where(ReferralEarning.referrer_id == user.id)
    )
    earnings_row = earnings_result.one()
    cents = Decimal("0.01")

    kind_result = await db.execute(
        select(ReferralCode.kind).where(ReferralCode.code == user.referral_code)
    )
    referral_code_kind = kind_result.scalar_one()

    return CabinetReferralSummary(
        referral_code=user.referral_code,
        referral_code_kind=referral_code_kind,
        referrals_count=referrals_count,
        cashback_total=user.referral_cashback_total,
        referrals_active_count=referrals_active_count,
        cashback_percent=str(referral_settings.cashback_percent),
        earnings_today=str(Decimal(earnings_row.today).quantize(cents)),
        earnings_month=str(Decimal(earnings_row.month).quantize(cents)),
        earnings_all_time=str(user.referral_cashback_total),
        min_topup_for_bonus=str(referral_settings.bonus_min_topup),
        referrer_bonus_amount=str(referral_settings.referrer_bonus),
        referred_bonus_amount=str(referral_settings.referred_bonus),
    )


@router.get("/referral/invited", response_model=CabinetReferralInvitedResponse)
async def get_me_referral_invited(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20),
    session: dict = CabinetAuth,
    db: AsyncSession = DB,
):
    user = await _get_session_user(db, session)
    if page_size not in _PAGE_SIZES:
        page_size = 20

    bonus_referred_ids_result = await db.execute(
        select(ReferralEarning.referred_id).where(
            ReferralEarning.referrer_id == user.id, ReferralEarning.is_bonus.is_(True)
        )
    )
    bonus_referred_ids = {row[0] for row in bonus_referred_ids_result.all()}

    total_result = await db.execute(
        select(func.count()).where(User.referred_by_id == user.id)
    )
    total = total_result.scalar() or 0

    items_result = await db.execute(
        select(User)
        .where(User.referred_by_id == user.id)
        .order_by(User.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    referred_users = items_result.scalars().all()
    identities = await user_service.get_preferred_openid_identities(db, [u.id for u in referred_users])

    items = [
        CabinetReferralInvitedItem(
            name=referral_display_name(u, identities.get(u.id)),
            registered_at=u.created_at,
            status="active" if u.id in bonus_referred_ids else "registered",
        )
        for u in referred_users
    ]

    return CabinetReferralInvitedResponse(items=items, total=total, page=page, page_size=page_size)


@router.get("/referral/operations", response_model=CabinetReferralOperationsResponse)
async def get_me_referral_operations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20),
    session: dict = CabinetAuth,
    db: AsyncSession = DB,
):
    user = await _get_session_user(db, session)
    if page_size not in _PAGE_SIZES:
        page_size = 20

    total_result = await db.execute(
        select(func.count()).where(ReferralEarning.referrer_id == user.id)
    )
    total = total_result.scalar() or 0

    items_result = await db.execute(
        select(ReferralEarning)
        .options(selectinload(ReferralEarning.referred))
        .where(ReferralEarning.referrer_id == user.id)
        .order_by(ReferralEarning.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    earnings = items_result.scalars().all()
    identities = await user_service.get_preferred_openid_identities(
        db, [e.referred.id for e in earnings if e.referred is not None]
    )

    items = [
        CabinetReferralOperationItem(
            referred_user_name=(
                referral_display_name(e.referred, identities.get(e.referred.id))
                if e.referred is not None
                else "Пользователь"
            ),
            amount=e.amount,
            is_bonus=e.is_bonus,
            created_at=e.created_at,
        )
        for e in earnings
    ]

    return CabinetReferralOperationsResponse(items=items, total=total, page=page, page_size=page_size)


@router.post("/referral/bind", response_model=CabinetReferralBindResponse)
async def bind_me_referral(
    body: CabinetReferralBindRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    user = await _get_session_user(db, session)
    success, reason = await user_service.try_bind_referral(db, user, body.code)
    return CabinetReferralBindResponse(success=success, reason=reason)


@router.patch("/referral/code", response_model=CabinetReferralCodeUpdateResponse)
async def update_me_referral_code(
    body: CabinetReferralCodeUpdateRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    user = await _get_session_user(db, session)
    success, reason = await user_service.set_custom_referral_code(db, user, body.code)
    return CabinetReferralCodeUpdateResponse(success=success, reason=reason, referral_code=user.referral_code)
