from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, CabinetAuth
from app.models import Privilege
from app.services import autopay, traffic_reset, user_service
from app.services.plan_labels import current_plan_display_name, resolve_language
from app.services.renewal_period import current_plan
from app.api.v1.me_common import _get_session_user

router = APIRouter(prefix="/me", tags=["cabinet"])


class CabinetProfile(BaseModel):
    telegram_id: int | None
    username: str | None
    first_name: str | None
    last_name: str | None
    photo_url: str | None = None
    email: str | None
    email_source: str | None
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
    current_plan_name: str | None
    current_plan_display_name: str | None = None
    privilege_id: int
    privilege_name: str
    notifications_muted: bool
    autopay_enabled: bool
    registered_at: datetime


class CabinetSettingsUpdate(BaseModel):
    notifications_muted: bool | None = None
    autopay_enabled: bool | None = None


@router.get("", response_model=CabinetProfile)
async def get_me(
    lang: str | None = Query(default=None, pattern="^(ru|en)$"),
    session: dict = CabinetAuth,
    db: AsyncSession = DB,
):
    user = await _get_session_user(db, session)
    email, email_source = await user_service.get_preferred_email(db, user)
    privilege = await db.get(Privilege, user.privilege_id)
    plan_display_name = await current_plan_display_name(db, user, resolve_language(lang, user))
    plan = await current_plan(db, user)
    from app.services.subscription_segments import gift_hold_status_for_user
    gift_hold_status = await gift_hold_status_for_user(db, user)
    return CabinetProfile(
        telegram_id=user.telegram_id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        photo_url=user.photo_url,
        email=email,
        email_source=email_source,
        subscription_status=user.subscription_status,
        subscription_expires_at=user.subscription_expires_at,
        subscription_frozen_at=user.subscription_frozen_at,
        subscription_frozen_seconds=user.subscription_frozen_seconds,
        gift_hold_status=gift_hold_status,
        traffic_limit_bytes=user.traffic_limit_bytes,
        traffic_used_bytes=user.traffic_used_bytes,
        traffic_reset_mode=plan.traffic_reset_mode if plan is not None else None,
        traffic_reset_at=traffic_reset.next_traffic_reset_at(user, plan),
        balance=user.balance,
        current_plan_name=user.current_plan_name,
        current_plan_display_name=plan_display_name,
        privilege_id=user.privilege_id,
        privilege_name=privilege.name if privilege else "BASE",
        notifications_muted=user.notifications_muted,
        autopay_enabled=user.autopay_enabled,
        registered_at=user.created_at,
    )


@router.patch("/settings", response_model=CabinetSettingsUpdate)
async def update_me_settings(
    body: CabinetSettingsUpdate, session: dict = CabinetAuth, db: AsyncSession = DB
):
    user = await _get_session_user(db, session)
    if body.notifications_muted is not None:
        user.notifications_muted = body.notifications_muted
    if body.autopay_enabled is not None:
        user.autopay_enabled = body.autopay_enabled
    await db.commit()
    if body.autopay_enabled is False:
        await autopay.cancel_pending_attempts(db, user.id)
    return CabinetSettingsUpdate(notifications_muted=user.notifications_muted, autopay_enabled=user.autopay_enabled)


class CabinetPrivilegeOut(BaseModel):
    id: int
    name: str


@router.get("/privileges/{privilege_id}", response_model=CabinetPrivilegeOut)
async def get_me_privilege(privilege_id: int, session: dict = CabinetAuth, db: AsyncSession = DB):
    privilege = await db.get(Privilege, privilege_id)
    if privilege is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Privilege not found")
    return CabinetPrivilegeOut(id=privilege.id, name=privilege.name)
