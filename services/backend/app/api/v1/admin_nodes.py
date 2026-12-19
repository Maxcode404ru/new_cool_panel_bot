import asyncio

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth
from app.schemas.admin import AdminOkResponse
from app.models import RemnawaveNode
from app.schemas.plan_location import SquadOrderUpdate
from app.services import remnawave
from app.services.squad_order import (
    InvalidSquadOrder,
    StaleSquadOrder,
    reorder_live_squads,
    sync_live_squads,
)
from app.services.worker_lock import singleton_lock

router = APIRouter(prefix="/admin", tags=["admin", "admin-nodes"])

_manual_sync_tasks: set[asyncio.Task] = set()


class AdminSquad(BaseModel):
    id: str
    name: str
    sort_order: int


def _admin_squads(entries) -> list[AdminSquad]:
    return [
        AdminSquad(id=entry.squad_id, name=entry.name, sort_order=entry.sort_order)
        for entry in entries
    ]


@router.get("/squads", response_model=list[AdminSquad], dependencies=[AdminAuth])
async def list_admin_squads(db: AsyncSession = DB):
    try:
        squads = await remnawave.get_internal_squads()
    except remnawave.RemnawaveError:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Remnawave unavailable")
    entries = await sync_live_squads(db, squads)
    return _admin_squads(entries)


@router.put("/squads/order", response_model=list[AdminSquad], dependencies=[AdminAuth])
async def reorder_admin_squads(body: SquadOrderUpdate, db: AsyncSession = DB):
    try:
        squads = await remnawave.get_internal_squads()
    except remnawave.RemnawaveError:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Remnawave unavailable")
    try:
        entries = await reorder_live_squads(
            db, squads, body.expected_squad_ids, body.squad_ids
        )
    except InvalidSquadOrder as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="invalid_squad_order",
        ) from exc
    except StaleSquadOrder as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="stale_squad_order",
        ) from exc
    return _admin_squads(entries)


class AdminNode(BaseModel):
    uuid: str
    name: str
    address: str
    country_code: str
    is_connected: bool
    is_disabled: bool
    xray_version: str | None
    uptime_seconds: int | None
    users_online: int
    traffic_used_bytes: int | None


def _node_to_admin_node(node: RemnawaveNode) -> AdminNode:
    return AdminNode(
        uuid=node.uuid,
        name=node.name,
        address=node.address,
        country_code=node.country_code,
        is_connected=node.is_connected,
        is_disabled=node.is_disabled,
        xray_version=node.xray_version,
        uptime_seconds=node.uptime_seconds,
        users_online=node.users_online,
        traffic_used_bytes=node.traffic_used_bytes,
    )


@router.get("/nodes", response_model=list[AdminNode], dependencies=[AdminAuth])
async def list_admin_nodes(db: AsyncSession = DB):
    nodes = (await db.execute(select(RemnawaveNode))).scalars().all()
    return [_node_to_admin_node(n) for n in nodes]


class AdminNodeToggleRequest(BaseModel):
    disabled: bool


async def _update_node_cache_from_remnawave(db: AsyncSession, payload: dict) -> RemnawaveNode | None:
    node = await db.get(RemnawaveNode, payload["uuid"])
    if node is None:
        return None
    versions = payload.get("versions") or {}
    node.name = payload["name"]
    node.address = payload["address"]
    node.country_code = payload["countryCode"]
    node.is_connected = payload["isConnected"]
    node.is_disabled = payload["isDisabled"]
    node.xray_version = versions.get("xray")
    node.users_online = payload["usersOnline"]
    node.uptime_seconds = payload.get("xrayUptime")
    node.traffic_used_bytes = payload.get("trafficUsedBytes")
    await db.commit()
    await db.refresh(node)
    return node


@router.post("/nodes/{uuid}/toggle", response_model=AdminNode, dependencies=[AdminAuth])
async def toggle_admin_node(uuid: str, body: AdminNodeToggleRequest, db: AsyncSession = DB):
    try:
        if body.disabled:
            payload = await remnawave.disable_node(uuid)
        else:
            payload = await remnawave.enable_node(uuid)
    except remnawave.RemnawaveError:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Remnawave unavailable")

    node = await _update_node_cache_from_remnawave(db, payload)
    if node is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node not found")
    return _node_to_admin_node(node)


@router.post(
    "/nodes/{uuid}/restart", response_model=AdminOkResponse, status_code=status.HTTP_200_OK,
    dependencies=[AdminAuth],
)
async def restart_admin_node(uuid: str):
    try:
        await remnawave.restart_node(uuid)
    except remnawave.RemnawaveError:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Remnawave unavailable")
    return AdminOkResponse()


class AdminRemnawaveSyncResponse(BaseModel):
    status: str


async def _run_manual_remnawave_sync(acquired: asyncio.Future) -> None:
    from app.tasks import remnawave_sync
    from app.tasks.scheduler import job_lock_name

    async with singleton_lock(job_lock_name("remnawave_sync")) as got_lock:
        acquired.set_result(got_lock)
        if got_lock:
            await remnawave_sync.run_remnawave_sync()


@router.post("/remnawave/sync", response_model=AdminRemnawaveSyncResponse, dependencies=[AdminAuth])
async def trigger_remnawave_sync():
    from app.tasks import remnawave_sync

    if remnawave_sync.sync_in_progress():
        return AdminRemnawaveSyncResponse(status="already_running")
    acquired = asyncio.get_running_loop().create_future()
    task = asyncio.create_task(_run_manual_remnawave_sync(acquired))
    _manual_sync_tasks.add(task)
    task.add_done_callback(_manual_sync_tasks.discard)
    await asyncio.wait({acquired, task}, return_when=asyncio.FIRST_COMPLETED)
    if not acquired.done():
        task.result()
    if not acquired.result():
        return AdminRemnawaveSyncResponse(status="already_running")
    return AdminRemnawaveSyncResponse(status="started")
