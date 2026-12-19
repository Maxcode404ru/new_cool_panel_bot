import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, InternalAuth
from app.api.v1.admin_subscription_abuse import AdminAbuseAlertItem, _item
from app.api.v1.users_common import bot_user_read
from app.models import User
from app.schemas.user import UserCreate, UserLanguageUpdate, UserRead, UserSettingsUpdate, UserUpdate
from app.services import remnawave, subscription_abuse, telegram_auth, user_service

router = APIRouter(prefix="/users", tags=["users"])
logger = logging.getLogger(__name__)


class BanRequest(BaseModel):
    reason: str | None = None
    until: datetime | None = None


class AbuseActionRequest(BaseModel):
    actor_telegram_id: int
    action: str
    duration_days: int | None = None


class BotDevice(BaseModel):
    hwid: str
    alias: str | None
    connected_at: datetime
    model: str | None = None
    updated_at: datetime | None = None


class BotDeviceOverview(BaseModel):
    device_limit: int
    device_limit_max: int | None
    device_addon_count: int
    device_addon_pending_count: int | None
    devices: list[BotDevice]


@router.post("", response_model=UserRead, status_code=status.HTTP_200_OK, dependencies=[InternalAuth])
async def register_or_get_user(body: UserCreate, db: AsyncSession = DB):
    user, _ = await user_service.get_or_create_user(db, body)
    return await bot_user_read(db, user)


@router.get("/{telegram_id}", response_model=UserRead, dependencies=[InternalAuth])
async def get_user(telegram_id: int, db: AsyncSession = DB):
    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return await bot_user_read(db, user)


@router.get("/{telegram_id}/devices", response_model=BotDeviceOverview, dependencies=[InternalAuth])
async def get_user_devices(telegram_id: int, db: AsyncSession = DB):
    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.remnawave_numeric_id is None:
        return BotDeviceOverview(
            device_limit=0,
            device_limit_max=None,
            device_addon_count=0,
            device_addon_pending_count=None,
            devices=[],
        )

    plan = await user_service.get_current_plan(db, user)
    device_limit, device_limit_max, active_device_addon_count = user_service.compute_device_entitlement(
        plan, user
    )

    await db.commit()
    try:
        devices = await remnawave.get_user_hwid_devices(user.remnawave_numeric_id)
    except remnawave.RemnawaveError as exc:
        logger.error("Failed to fetch devices for user %s: %s", user.telegram_id, exc)
        response_status = remnawave.unavailable_http_status(exc)
        headers = {"Retry-After": "5"} if response_status == status.HTTP_503_SERVICE_UNAVAILABLE else None
        raise HTTPException(
            status_code=response_status,
            detail="Remnawave unavailable",
            headers=headers,
        )

    aliases = await user_service.get_device_aliases(db, user.id)
    return BotDeviceOverview(
        device_limit=device_limit,
        device_limit_max=device_limit_max,
        device_addon_count=active_device_addon_count,
        device_addon_pending_count=user.device_addon_pending_count,
        devices=[
            BotDevice(
                hwid=device["hwid"],
                alias=aliases.get(device["hwid"]),
                connected_at=device["createdAt"],
                model=device.get("deviceModel"),
                updated_at=device.get("updatedAt"),
            )
            for device in devices
        ],
    )


@router.patch("/{telegram_id}", response_model=UserRead, dependencies=[InternalAuth])
async def update_user(telegram_id: int, body: UserUpdate, db: AsyncSession = DB):
    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if body.username is not None:
        user.username = body.username
        user.remnawave_description_synced = False
    if body.first_name is not None:
        user.first_name = body.first_name
    if body.last_name is not None:
        user.last_name = body.last_name
    await db.commit()
    await db.refresh(user)
    return await bot_user_read(db, user)


@router.patch("/{telegram_id}/language", response_model=UserRead, dependencies=[InternalAuth])
async def set_language(telegram_id: int, body: UserLanguageUpdate, db: AsyncSession = DB):
    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    user.language_code = body.language_code
    user.language_selected = True
    await db.commit()
    await db.refresh(user)
    return await bot_user_read(db, user)


@router.post("/{telegram_id}/accept-terms", response_model=UserRead, dependencies=[InternalAuth])
async def accept_terms(telegram_id: int, db: AsyncSession = DB):
    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.terms_accepted_at is None:
        user.terms_accepted_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(user)
    return await bot_user_read(db, user)


@router.post("/{telegram_id}/sync", response_model=UserRead, dependencies=[InternalAuth])
async def sync_user(telegram_id: int, db: AsyncSession = DB):
    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    user = await user_service.sync_user_from_remnawave(db, user)
    return await bot_user_read(db, user)


@router.patch("/{telegram_id}/settings", response_model=UserRead, dependencies=[InternalAuth])
async def update_settings(telegram_id: int, body: UserSettingsUpdate, db: AsyncSession = DB):
    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    user.notifications_muted = body.notifications_muted
    await db.commit()
    await db.refresh(user)
    return await bot_user_read(db, user)


@router.post("/{telegram_id}/bot-unblocked", response_model=UserRead, dependencies=[InternalAuth])
async def mark_bot_unblocked(telegram_id: int, db: AsyncSession = DB):
    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    user.last_activity_at = datetime.now(timezone.utc)
    if user.bot_blocked_at is not None:
        user.bot_blocked_at = None
    await db.commit()
    await db.refresh(user)
    return await bot_user_read(db, user)


@router.post("/abuse/{alert_id}/action", response_model=AdminAbuseAlertItem, dependencies=[InternalAuth])
async def act_on_abuse_alert(alert_id: int, body: AbuseActionRequest, db: AsyncSession = DB):
    if not telegram_auth.is_admin_telegram_id(body.actor_telegram_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin_access_required")
    if body.action not in {"ban", "ban_period", "reissue", "dismiss"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="unsupported_abuse_action")
    if body.action == "ban_period" and (body.duration_days is None or not 1 <= body.duration_days <= 3650):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_ban_duration")
    try:
        alert = await subscription_abuse.apply_alert_action(
            db,
            alert_id,
            body.action,
            duration_days=body.duration_days,
            actor_telegram_id=body.actor_telegram_id,
            actor_is_owner=True,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except user_service.CannotBanOwner as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="cannot_ban_owner") from exc
    except user_service.CannotModifyEmployee as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin_permission_required") from exc
    except ValueError as exc:
        code = str(exc)
        http_status = status.HTTP_409_CONFLICT if code == "abuse_alert_not_open" else status.HTTP_422_UNPROCESSABLE_CONTENT
        raise HTTPException(status_code=http_status, detail=code) from exc
    except remnawave.RemnawaveNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="remnawave_profile_missing") from exc
    except remnawave.RemnawaveError as exc:
        raise HTTPException(
            status_code=remnawave.unavailable_http_status(exc), detail="remnawave_unavailable"
        ) from exc
    user = await db.get(User, alert.user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="target_user_not_found")
    return _item(alert, user)


@router.post("/{telegram_id}/ban", response_model=UserRead, dependencies=[InternalAuth])
async def ban_user(telegram_id: int, body: BanRequest | None = None, db: AsyncSession = DB):
    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    try:
        return await bot_user_read(db, await user_service.ban_user(
            db, user, reason=body.reason if body else None, until=body.until if body else None,
        ))
    except user_service.CannotBanOwner:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="cannot_ban_owner")
    except user_service.CannotModifyEmployee:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin_permission_required")


@router.post("/{telegram_id}/unban", response_model=UserRead, dependencies=[InternalAuth])
async def unban_user(telegram_id: int, db: AsyncSession = DB):
    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    try:
        return await bot_user_read(db, await user_service.unban_user(db, user))
    except user_service.CannotBanOwner:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="cannot_ban_owner")
    except user_service.CannotModifyEmployee:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin_permission_required")
