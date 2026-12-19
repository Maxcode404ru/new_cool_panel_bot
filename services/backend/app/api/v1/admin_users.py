import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import String, case, cast, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth, resolve_session_user
from app.api.v1.admin_user_common import (
    AdminUserCard,
    _build_admin_user_card,
    _load_admin_user_for_update,
    _load_admin_user_or_404,
)
from app.models import AdminEmployee, Campaign, ExternalLogin, Privilege, User
from app.schemas.admin import AdminOkResponse
from app.services import remnawave, telegram_auth, user_service
from app.services.referral_settings import get_effective_referral_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin", "admin-users"])


_PAGE_SIZES = (30, 50, 100)


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _contains(column, value: str):
    return column.ilike(f"%{_escape_like(value)}%", escape="\\")


class AdminUsersSummary(BaseModel):
    total: int
    active: int
    with_subscription: int
    new_today: int
    new_week: int
    new_month: int
    banned: int
    bot_blocked: int


class AdminUserListItem(BaseModel):
    id: int
    telegram_id: int | None
    openid_display_name: str | None
    openid_email: str | None
    username: str | None
    first_name: str | None
    last_name: str | None
    is_banned: bool
    bot_blocked: bool
    subscription_status: str


class AdminUserListResponse(BaseModel):
    items: list[AdminUserListItem]
    total: int
    page: int
    page_size: int


@router.get("/users/summary", response_model=AdminUsersSummary, dependencies=[AdminAuth])
async def get_admin_users_summary(db: AsyncSession = DB):
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = now - timedelta(days=7)
    month_start = now - timedelta(days=30)

    result = await db.execute(
        select(
            func.count().label("total"),
            func.count(case((User.is_banned.is_(False), 1))).label("active"),
            func.count(
                case((User.subscription_status.in_(["active", "expired"]), 1))
            ).label("with_subscription"),
            func.count(case((User.created_at >= today_start, 1))).label("new_today"),
            func.count(case((User.created_at >= week_start, 1))).label("new_week"),
            func.count(case((User.created_at >= month_start, 1))).label("new_month"),
            func.count(case((User.is_banned.is_(True), 1))).label("banned"),
            func.count(
                case((User.telegram_id.isnot(None) & User.bot_blocked_at.isnot(None), 1))
            ).label("bot_blocked"),
        )
    )
    row = result.one()
    return AdminUsersSummary(
        total=row.total, active=row.active, with_subscription=row.with_subscription,
        new_today=row.new_today, new_week=row.new_week, new_month=row.new_month,
        banned=row.banned, bot_blocked=row.bot_blocked,
    )


@router.get("/users", response_model=AdminUserListResponse, dependencies=[AdminAuth])
async def list_admin_users(
    query: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30),
    db: AsyncSession = DB,
):
    if page_size not in _PAGE_SIZES:
        page_size = 30

    where_clause = None
    q = (query or "").strip()
    if q:
        username_query = q[1:] if q.startswith("@") else q
        conditions = [
            _contains(cast(User.id, String), q),
            _contains(cast(User.telegram_id, String), q),
            _contains(User.first_name, q),
            _contains(User.last_name, q),
            _contains(User.username, username_query),
            exists(
                select(ExternalLogin.id).where(
                    ExternalLogin.user_id == User.id,
                    or_(_contains(ExternalLogin.email, q), _contains(ExternalLogin.display_name, q)),
                )
            ),
        ]
        where_clause = or_(*conditions)

    count_stmt = select(func.count()).select_from(User)
    items_stmt = select(User).order_by(User.id.desc())
    if where_clause is not None:
        count_stmt = count_stmt.where(where_clause)
        items_stmt = items_stmt.where(where_clause)

    total = (await db.execute(count_stmt)).scalar() or 0
    items_stmt = items_stmt.offset((page - 1) * page_size).limit(page_size)
    users = (await db.execute(items_stmt)).scalars().all()
    openid_by_user = await user_service.get_preferred_openid_identities(db, [user.id for user in users])

    return AdminUserListResponse(
        items=[
            AdminUserListItem(
                id=u.id, telegram_id=u.telegram_id, username=u.username,
                openid_display_name=openid_by_user.get(u.id, (None, None))[0],
                openid_email=openid_by_user.get(u.id, (None, None))[1],
                first_name=u.first_name, last_name=u.last_name,
                is_banned=u.is_banned,
                bot_blocked=u.telegram_id is not None and u.bot_blocked_at is not None,
                subscription_status=u.subscription_status,
            )
            for u in users
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/users/{user_id}", response_model=AdminUserCard, dependencies=[AdminAuth])
async def get_admin_user_card(user_id: int, db: AsyncSession = DB):
    user = await _load_admin_user_or_404(db, user_id)
    return await _build_admin_user_card(db, user)


class AdminUserReferralOverrides(BaseModel):
    cashback_percent: float | None
    bonus_min_topup: int | None
    referrer_bonus: int | None
    referred_bonus: int | None


class AdminUserReferralSettingsOut(BaseModel):
    user_id: int
    overrides: AdminUserReferralOverrides
    effective: AdminUserReferralOverrides
    updated_at: datetime | None


class AdminUserReferralSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    cashback_percent: Decimal | None = Field(
        default=None,
        ge=Decimal("0"),
        le=Decimal("100"),
        max_digits=5,
        decimal_places=2,
    )
    bonus_min_topup: int | None = Field(default=None, ge=0, le=2_147_483_647)
    referrer_bonus: int | None = Field(default=None, ge=0, le=2_147_483_647)
    referred_bonus: int | None = Field(default=None, ge=0, le=2_147_483_647)


def _referral_settings_out(user: User, effective) -> AdminUserReferralSettingsOut:
    return AdminUserReferralSettingsOut(
        user_id=user.id,
        overrides=AdminUserReferralOverrides(
            cashback_percent=(
                float(user.referral_cashback_percent_override)
                if user.referral_cashback_percent_override is not None
                else None
            ),
            bonus_min_topup=user.referral_bonus_min_topup_override,
            referrer_bonus=user.referral_referrer_bonus_override,
            referred_bonus=user.referral_referred_bonus_override,
        ),
        effective=AdminUserReferralOverrides(
            cashback_percent=float(effective.cashback_percent),
            bonus_min_topup=effective.bonus_min_topup,
            referrer_bonus=effective.referrer_bonus,
            referred_bonus=effective.referred_bonus,
        ),
        updated_at=user.updated_at,
    )


@router.get(
    "/users/{user_id}/referral-settings",
    response_model=AdminUserReferralSettingsOut,
    dependencies=[AdminAuth],
)
async def get_admin_user_referral_settings(user_id: int, db: AsyncSession = DB):
    user = await _load_admin_user_or_404(db, user_id)
    return _referral_settings_out(user, await get_effective_referral_settings(db, user))


@router.patch(
    "/users/{user_id}/referral-settings",
    response_model=AdminUserReferralSettingsOut,
)
async def update_admin_user_referral_settings(
    user_id: int,
    body: AdminUserReferralSettingsUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
):
    user = await _load_admin_user_for_update(db, user_id)
    fields = {
        "cashback_percent": "referral_cashback_percent_override",
        "bonus_min_topup": "referral_bonus_min_topup_override",
        "referrer_bonus": "referral_referrer_bonus_override",
        "referred_bonus": "referral_referred_bonus_override",
    }
    for field, attribute in fields.items():
        if field in body.model_fields_set:
            setattr(user, attribute, getattr(body, field))

    await db.commit()
    await db.refresh(user)
    return _referral_settings_out(user, await get_effective_referral_settings(db, user))


class AdminUserBanRequest(BaseModel):
    banned: bool
    reason: str | None = None
    until: datetime | None = None


@router.post("/users/{user_id}/ban", response_model=AdminUserCard)
async def ban_admin_user(user_id: int, body: AdminUserBanRequest, session: dict = AdminAuth, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    acting_admin = await resolve_session_user(db, session)
    acting_is_owner = bool(
        acting_admin is not None
        and acting_admin.telegram_id is not None
        and telegram_auth.is_admin_telegram_id(acting_admin.telegram_id)
    )
    try:
        if body.banned:
            await user_service.ban_user(
                db, user, reason=body.reason, until=body.until,
                banned_by_user_id=session.get("user_id"),
                actor_is_owner=acting_is_owner,
            )
        else:
            await user_service.unban_user(
                db, user, actor_is_owner=acting_is_owner,
            )
    except user_service.CannotBanOwner:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="cannot_ban_owner")
    except user_service.CannotModifyEmployee:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin_permission_required")
    return await _build_admin_user_card(db, user)


@router.delete("/users/{user_id}", response_model=AdminOkResponse)
async def delete_admin_user(user_id: int, session: dict = AdminAuth, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    acting_admin = await resolve_session_user(db, session)

    if acting_admin is not None and user.id == acting_admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete your own account — ask another admin, or /start the bot to re-register after.",
        )
    if user.telegram_id is not None and telegram_auth.is_admin_telegram_id(user.telegram_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="owner_access_immutable")
    acting_is_owner = bool(
        acting_admin is not None
        and acting_admin.telegram_id is not None
        and telegram_auth.is_admin_telegram_id(acting_admin.telegram_id)
    )
    if not acting_is_owner and await db.get(AdminEmployee, user.id) is not None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin_permission_required")

    numeric_id = user.remnawave_numeric_id
    # Release the row/accounting lock before the external panel call.
    await db.commit()
    if numeric_id:
        try:
            await remnawave.delete_user(numeric_id)
        except remnawave.RemnawaveError as exc:
            logger.error("Failed to delete Remnawave profile for user %s: %s", user.telegram_id, exc)
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Remnawave unavailable")

    from app.services.subscription_segments import lock_accounting
    await lock_accounting(db)
    current = await db.scalar(
        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    )
    if current is not None:
        await db.delete(current)
    await db.commit()

    return AdminOkResponse()


@router.post("/users/{user_id}/trial/reset", response_model=AdminUserCard, dependencies=[AdminAuth])
async def reset_admin_user_trial(user_id: int, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    user.trial_used = False
    await db.commit()
    await db.refresh(user)
    return await _build_admin_user_card(db, user)


class AdminSetPrivilegeRequest(BaseModel):
    privilege_id: int


@router.post("/users/{user_id}/privilege", response_model=AdminUserCard, dependencies=[AdminAuth])
async def set_admin_user_privilege(user_id: int, body: AdminSetPrivilegeRequest, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    privilege = await db.get(Privilege, body.privilege_id)
    if not privilege:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Privilege not found")
    await user_service.set_user_privilege(db, user, privilege)
    return await _build_admin_user_card(db, user)


class AdminSetCampaignRequest(BaseModel):
    campaign_id: int | None


@router.post("/users/{user_id}/campaign", response_model=AdminUserCard, dependencies=[AdminAuth])
async def set_admin_user_campaign(user_id: int, body: AdminSetCampaignRequest, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    if body.campaign_id is not None and await db.get(Campaign, body.campaign_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")
    user.campaign_id = body.campaign_id
    await db.commit()
    await db.refresh(user)
    return await _build_admin_user_card(db, user)
