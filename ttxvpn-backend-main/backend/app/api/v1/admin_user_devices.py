from datetime import datetime, timezone

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth
from app.api.v1.admin_user_common import (
    _load_admin_user_for_update,
    _load_admin_user_or_404,
    _remnawave_errors,
)
from app.models import RemnawaveUserDevice
from app.services import remnawave, user_service

router = APIRouter(prefix="/admin", tags=["admin", "admin-users"])


class AdminDevicesResetResponse(BaseModel):
    ok: bool = True
    removed: int


class AdminUserConnection(BaseModel):
    first_connected_at: datetime | None
    last_connected_at: datetime | None


@router.get(
    "/users/{user_id}/connection", response_model=AdminUserConnection, dependencies=[AdminAuth]
)
async def get_admin_user_connection(user_id: int, db: AsyncSession = DB):
    user = await _load_admin_user_or_404(db, user_id)
    if not user.remnawave_numeric_id:
        return AdminUserConnection(first_connected_at=None, last_connected_at=None)
    await db.commit()
    with _remnawave_errors():
        rw_user = await remnawave.get_user_by_id(user.remnawave_numeric_id)
    traffic = rw_user.get("userTraffic") or {}
    return AdminUserConnection(
        first_connected_at=remnawave.parse_datetime(traffic.get("firstConnectedAt")),
        last_connected_at=remnawave.parse_datetime(traffic.get("onlineAt")),
    )


class AdminUserDevice(BaseModel):
    hwid: str
    alias: str | None
    original_name: str | None
    added_at: datetime
    last_request_at: datetime


@router.get("/users/{user_id}/devices", response_model=list[AdminUserDevice], dependencies=[AdminAuth])
async def list_admin_user_devices(user_id: int, db: AsyncSession = DB):
    user = await _load_admin_user_or_404(db, user_id)
    if user.remnawave_numeric_id is None:
        return []

    devices_result = await db.execute(
        select(RemnawaveUserDevice).where(RemnawaveUserDevice.remnawave_user_id == user.remnawave_numeric_id)
    )
    devices = devices_result.scalars().all()
    aliases = await user_service.get_device_aliases(db, user.id)

    items = []
    for d in devices:
        platform_bits = " ".join(filter(None, [d.platform, d.os_version]))
        original = " · ".join(filter(None, [d.device_model, platform_bits or None]))
        items.append(
            AdminUserDevice(
                hwid=d.hwid,
                alias=aliases.get(d.hwid),
                original_name=original or None,
                added_at=d.created_at,
                last_request_at=d.updated_at,
            )
        )
    return items


@router.post("/users/{user_id}/devices/reset", response_model=AdminDevicesResetResponse, dependencies=[AdminAuth])
async def reset_admin_user_devices(user_id: int, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    if not user.remnawave_numeric_id:
        return AdminDevicesResetResponse(removed=0)
    await db.commit()
    with _remnawave_errors():
        removed = await remnawave.delete_all_user_hwid_devices(user.remnawave_numeric_id)
    return AdminDevicesResetResponse(removed=removed)


class AdminSubscriptionRequestItem(BaseModel):
    requested_at: datetime
    ip: str | None
    user_agent: str | None


class AdminSubscriptionRequestsResponse(BaseModel):
    items: list[AdminSubscriptionRequestItem]
    total: int
    page: int
    page_size: int


@router.get(
    "/users/{user_id}/subscription/requests",
    response_model=AdminSubscriptionRequestsResponse,
    dependencies=[AdminAuth],
)
async def list_admin_user_subscription_requests(
    user_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=24),
    db: AsyncSession = DB,
):
    user = await _load_admin_user_or_404(db, user_id)
    if not user.remnawave_numeric_id:
        return AdminSubscriptionRequestsResponse(items=[], total=0, page=page, page_size=page_size)

    await db.commit()
    with _remnawave_errors():
        data = await remnawave.get_user_subscription_request_history(user.remnawave_numeric_id)

    records = data.get("records", [])
    start = (page - 1) * page_size
    page_items = records[start : start + page_size]
    return AdminSubscriptionRequestsResponse(
        items=[
            AdminSubscriptionRequestItem(
                requested_at=remnawave.parse_datetime(r.get("requestAt")) or datetime.now(timezone.utc),
                ip=r.get("requestIp"),
                user_agent=r.get("userAgent"),
            )
            for r in page_items
        ],
        total=data.get("total", len(records)),
        page=page,
        page_size=page_size,
    )
