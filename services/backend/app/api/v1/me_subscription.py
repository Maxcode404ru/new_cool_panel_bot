import asyncio
from datetime import datetime, timezone
from typing import Any
import logging

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID

from app.api.deps import DB, CabinetAuth
from app.services import remnawave, remnawave_profiles, remnawave_subpage, traffic_reset, user_service
from app.services.plan_labels import localized_plan_name, resolve_language
from app.services.renewal_period import resolve_renewal_period
from app.services.user.pricing import plan_purchasable_by_user, plan_visible_to_user
from app.services.remnawave import RemnawaveDeviceNotFound, RemnawaveError
from app.api.v1.me_common import _get_session_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/me", tags=["cabinet"])


class CabinetSquad(BaseModel):
    id: str
    name: str


class CabinetSubscription(BaseModel):
    subscription_status: str
    current_plan_name: str | None
    current_plan_display_name: str | None = None
    current_plan_id: int | None
    current_plan_icon_revision: int | None
    current_plan_period_id: int | None
    subscription_expires_at: datetime | None
    subscription_frozen_at: datetime | None = None
    subscription_frozen_seconds: int | None = None
    gift_hold_status: str | None = None
    traffic_limit_bytes: int | None
    traffic_used_bytes: int
    traffic_reset_mode: str | None = None
    traffic_reset_at: datetime | None = None
    device_limit: int
    device_limit_max: int | None
    device_addon_count: int
    device_addon_pending_count: int | None
    devices_connected: int
    subscription_url: str | None
    squads: list[CabinetSquad]
    renewal_price: str | None
    renewal_duration_days: int | None
    renewal_plan_price: str | None
    renewal_device_addon_price: str | None


class ConnectionGuideResponse(BaseModel):
    page_id: UUID
    page_name: str
    requested_locale: str
    locale: str
    available_locales: list[str]
    subscription_url: str | None
    subscription_username: str | None
    config: dict[str, Any]


class CabinetDevice(BaseModel):
    hwid: str
    alias: str | None
    connected_at: datetime
    model: str | None = None
    updated_at: datetime | None = None


class CabinetDeviceAliasUpdate(BaseModel):
    alias: str = Field(..., min_length=1, max_length=64)


class CabinetSubscriptionLink(BaseModel):
    subscription_url: str


async def _fetch_active_squads(remnawave_id: int, telegram_id: int) -> list[CabinetSquad]:
    try:
        rw_user = await remnawave.get_user_by_id(remnawave_id)
    except RemnawaveError as exc:
        logger.warning("Failed to fetch squads for user %s: %s", telegram_id, exc)
        return []
    return [
        CabinetSquad(id=s["uuid"], name=s["name"])
        for s in rw_user.get("activeInternalSquads", [])
    ]


async def _fetch_connected_device_count(remnawave_id: int, telegram_id: int) -> int:
    try:
        devices = await remnawave.get_user_hwid_devices(remnawave_id)
    except RemnawaveError as exc:
        logger.warning("Failed to fetch device count for user %s: %s", telegram_id, exc)
        return 0
    return len(devices)


@router.get("/subscription", response_model=CabinetSubscription)
async def get_me_subscription(
    lang: str | None = Query(default=None, pattern="^(ru|en)$"),
    session: dict = CabinetAuth,
    db: AsyncSession = DB,
):
    user = await _get_session_user(db, session)

    plan = await user_service.get_current_plan(db, user)
    device_limit, device_limit_max, active_device_addon_count = user_service.compute_device_entitlement(plan, user)

    renewal_price: str | None = None
    renewal_plan_price: str | None = None
    renewal_device_addon_price: str | None = None
    renewal_duration_days: int | None = None
    renewal_period = await resolve_renewal_period(db, user, plan)
    if (
        renewal_period is not None
        and plan is not None
        and plan_visible_to_user(plan, user)
        and plan_purchasable_by_user(plan, user, datetime.now(timezone.utc))
    ):
        quote = await user_service.quote_subscription_purchase(db, user, plan, renewal_period, 0)
        renewal_price = str(quote.total)
        renewal_plan_price = str(quote.plan_price)
        renewal_device_addon_price = str(quote.auto_renew_addon_price)
        renewal_duration_days = renewal_period.duration_days

    from app.services.subscription_segments import gift_hold_status_for_user
    gift_hold_status = await gift_hold_status_for_user(db, user)
    devices_connected = 0
    squads: list[CabinetSquad] = []
    if user.remnawave_numeric_id:
        await db.commit()
        squads, devices_connected = await asyncio.gather(
            _fetch_active_squads(user.remnawave_numeric_id, user.telegram_id),
            _fetch_connected_device_count(user.remnawave_numeric_id, user.telegram_id),
        )

    return CabinetSubscription(
        subscription_status=user.subscription_status,
        current_plan_name=user.current_plan_name,
        current_plan_display_name=(
            localized_plan_name(plan, resolve_language(lang, user)) if plan is not None else None
        ),
        current_plan_id=plan.id if plan is not None else None,
        current_plan_icon_revision=plan.icon_revision if plan is not None else None,
        current_plan_period_id=user.current_plan_period_id if plan is not None else None,
        subscription_expires_at=user.subscription_expires_at,
        subscription_frozen_at=user.subscription_frozen_at,
        subscription_frozen_seconds=user.subscription_frozen_seconds,
        gift_hold_status=gift_hold_status,
        traffic_limit_bytes=user.traffic_limit_bytes,
        traffic_used_bytes=user.traffic_used_bytes,
        traffic_reset_mode=plan.traffic_reset_mode if plan is not None else None,
        traffic_reset_at=traffic_reset.next_traffic_reset_at(user, plan),
        device_limit=device_limit,
        device_limit_max=device_limit_max,
        device_addon_count=active_device_addon_count,
        device_addon_pending_count=user.device_addon_pending_count,
        devices_connected=devices_connected,
        subscription_url=user.subscription_url,
        squads=squads,
        renewal_price=renewal_price,
        renewal_duration_days=renewal_duration_days,
        renewal_plan_price=renewal_plan_price,
        renewal_device_addon_price=renewal_device_addon_price,
    )


@router.get("/subscription/connection-guide", response_model=ConnectionGuideResponse)
async def get_me_connection_guide(
    locale: str | None = Query(default=None, pattern="^(ru|en)$"),
    session: dict = CabinetAuth,
    db: AsyncSession = DB,
):
    user = await _get_session_user(db, session)
    requested_locale = remnawave_subpage.supported_locale(locale, user.language_code)
    page_id = await remnawave_subpage.get_subscription_page_id(db)
    subscription_url = user.subscription_url
    subscription_username = user.remnawave_username
    await db.commit()

    try:
        page = await remnawave.get_subscription_page_config(page_id)
    except remnawave.RemnawaveNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="subscription_page_not_found")
    except remnawave.RemnawaveError as exc:
        logger.warning("Failed to fetch Remnawave subscription page %s: %s", page_id, exc)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Remnawave unavailable")

    config = page["config"]
    configured_locales = config.get("locales")
    available_locales = (
        [value for value in configured_locales if isinstance(value, str)]
        if isinstance(configured_locales, list)
        else []
    )
    resolved_locale = remnawave_subpage.resolve_config_locale(config, requested_locale)
    try:
        page_uuid = UUID(page_id)
    except ValueError:
        logger.error("Invalid Subscription Page UUID stored in backend settings: %r", page_id)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Invalid page configuration")

    return ConnectionGuideResponse(
        page_id=page_uuid,
        page_name=page.get("name") if isinstance(page.get("name"), str) else "Subscription",
        requested_locale=requested_locale,
        locale=resolved_locale,
        available_locales=available_locales,
        subscription_url=subscription_url,
        subscription_username=subscription_username,
        config=config,
    )


@router.get("/devices", response_model=list[CabinetDevice])
async def get_me_devices(session: dict = CabinetAuth, db: AsyncSession = DB):
    user = await _get_session_user(db, session)
    if not user.remnawave_numeric_id:
        return []
    await db.commit()
    try:
        devices = await remnawave.get_user_hwid_devices(user.remnawave_numeric_id)
    except RemnawaveError as exc:
        logger.error("Failed to fetch devices for user %s: %s", user.telegram_id, exc)
        response_status = remnawave.unavailable_http_status(exc)
        headers = {"Retry-After": "5"} if response_status == status.HTTP_503_SERVICE_UNAVAILABLE else None
        raise HTTPException(
            status_code=response_status,
            detail="Remnawave unavailable",
            headers=headers,
        )

    aliases = await user_service.get_device_aliases(db, user.id)
    return [
        CabinetDevice(
            hwid=d["hwid"], alias=aliases.get(d["hwid"]), connected_at=d["createdAt"],
            model=d.get("deviceModel"), updated_at=d.get("updatedAt"),
        )
        for d in devices
    ]


@router.patch("/devices/{hwid}", response_model=CabinetDevice)
async def update_me_device(
    hwid: str, body: CabinetDeviceAliasUpdate, session: dict = CabinetAuth, db: AsyncSession = DB
):
    user = await _get_session_user(db, session)
    if not user.remnawave_numeric_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    await db.commit()
    try:
        devices = await remnawave.get_user_hwid_devices(user.remnawave_numeric_id)
    except RemnawaveError as exc:
        logger.error("Failed to fetch devices for user %s: %s", user.telegram_id, exc)
        response_status = remnawave.unavailable_http_status(exc)
        headers = {"Retry-After": "5"} if response_status == status.HTTP_503_SERVICE_UNAVAILABLE else None
        raise HTTPException(
            status_code=response_status,
            detail="Remnawave unavailable",
            headers=headers,
        )

    device = next((d for d in devices if d["hwid"] == hwid), None)
    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")

    await user_service.upsert_device_alias(db, user.id, hwid, body.alias)
    return CabinetDevice(
        hwid=hwid, alias=body.alias, connected_at=device["createdAt"],
        model=device.get("deviceModel"), updated_at=device.get("updatedAt"),
    )


@router.delete("/devices/{hwid}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_me_device(hwid: str, session: dict = CabinetAuth, db: AsyncSession = DB):
    user = await _get_session_user(db, session)
    if not user.remnawave_numeric_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    await db.commit()
    already_absent = False
    try:
        await remnawave.delete_user_hwid_device(user.remnawave_numeric_id, hwid)
    except RemnawaveDeviceNotFound as exc:
        already_absent = True
        logger.info(
            "Device %s for user %s was already absent in Remnawave: %s",
            hwid, user.telegram_id, exc,
        )
    except RemnawaveError as exc:
        logger.error("Failed to delete device %s for user %s: %s", hwid, user.telegram_id, exc)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Remnawave unavailable")

    await user_service.delete_device_alias(db, user.id, hwid)
    return Response(
        status_code=status.HTTP_204_NO_CONTENT,
        headers={"X-Device-Status": "already_absent" if already_absent else "deleted"},
    )


@router.post("/subscription/regenerate-link", response_model=CabinetSubscriptionLink)
async def regenerate_me_subscription_link(session: dict = CabinetAuth, db: AsyncSession = DB):
    user = await _get_session_user(db, session)
    if not user.remnawave_numeric_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No active subscription")
    user_id = user.id
    numeric_id = user.remnawave_numeric_id
    old_url = user.subscription_url
    await db.commit()
    try:
        rw_user = await remnawave.revoke_subscription(numeric_id)
    except RemnawaveError as exc:
        logger.error("Failed to regenerate subscription link for user %s: %s", user.telegram_id, exc)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Remnawave unavailable")

    from app.services import remnawave_profile_cleanup
    from app.services.subscription_segments import lock_accounting
    from sqlalchemy import select

    from app.models import User

    await lock_accounting(db)
    fresh = await db.scalar(
        select(User).where(User.id == user_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        fresh is None
        or fresh.merged_into_user_id is not None
        or fresh.remnawave_numeric_id != numeric_id
        or not isinstance(rw_user, dict)
        or remnawave_profile_cleanup.valid_profile_id(rw_user.get("id")) != numeric_id
        or await remnawave_profile_cleanup.profile_binding_blocked(
            db, numeric_id, user_id=fresh.id, current_numeric_id=fresh.remnawave_numeric_id
        )
    ):
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="account_changed_retry")
    new_url = rw_user.get("subscriptionUrl") or fresh.subscription_url or old_url
    remnawave_profiles.apply_profile_identity(fresh, rw_user)
    fresh.subscription_url = new_url
    await db.commit()
    return CabinetSubscriptionLink(subscription_url=new_url)
