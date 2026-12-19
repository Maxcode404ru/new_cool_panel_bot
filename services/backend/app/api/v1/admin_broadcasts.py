from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth
from app.models import Broadcast, MediaAsset
from app.services.broadcast import (
    BroadcastError,
    apply_broadcast_update,
    close_interrupted_broadcast,
    delete_orphan_media,
    dispatch_claimed_broadcast,
    lock_broadcast,
    mark_broadcast_deleted,
    resolve_recipients_filter,
    telegram_pending_counts,
    validate_body,
)
from app.services.broadcast_media import InvalidBroadcastMedia, sanitize_broadcast_media
from app.services.user_filter import build_user_filter

router = APIRouter(prefix="/admin/broadcasts", tags=["admin-broadcasts"])

_TARGET_CATEGORIES = ("all", "active", "no_subscription", "trial", "expired", "campaign", "privilege")


class MediaUploadResponse(BaseModel):
    media_asset_id: int


@router.post("/media", response_model=MediaUploadResponse, dependencies=[AdminAuth])
async def upload_broadcast_media(file: UploadFile = File(...), db: AsyncSession = DB):
    raw = await file.read()
    try:
        sanitized = sanitize_broadcast_media(raw, file.content_type or "")
    except InvalidBroadcastMedia as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    asset = MediaAsset(
        kind=sanitized.kind, data=sanitized.data,
        content_type=sanitized.content_type, size_bytes=sanitized.size_bytes,
    )
    db.add(asset)
    await db.commit()
    await db.refresh(asset)
    return MediaUploadResponse(media_asset_id=asset.id)


class BroadcastTargetRequest(BaseModel):
    target_category: str
    target_ref_id: int | None = None


class RecipientPreviewResponse(BaseModel):
    matched_count: int


def _validate_target(target_category: str, target_ref_id: int | None) -> None:
    if target_category not in _TARGET_CATEGORIES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, f"target_category must be one of {_TARGET_CATEGORIES}"
        )
    if target_category in ("campaign", "privilege") and target_ref_id is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "target_ref_id is required for this target_category")


@router.post("/preview-recipients", response_model=RecipientPreviewResponse, dependencies=[AdminAuth])
async def preview_broadcast_recipients(body: BroadcastTargetRequest, db: AsyncSession = DB):
    _validate_target(body.target_category, body.target_ref_id)
    from sqlalchemy import func

    query = build_user_filter(**resolve_recipients_filter(body.target_category, body.target_ref_id))
    result = await db.execute(select(func.count()).select_from(query.subquery()))
    return RecipientPreviewResponse(matched_count=result.scalar_one())


class BroadcastCreateRequest(BaseModel):
    body_markdown: str = Field(max_length=8192)
    media_asset_id: int | None = None
    target_category: str
    target_ref_id: int | None = None
    silent: bool = False
    scheduled_at: datetime | None = None


class BroadcastOut(BaseModel):
    id: int
    body_markdown: str
    media_asset_id: int | None
    target_category: str
    target_ref_id: int | None
    silent: bool
    scheduled_at: datetime | None
    status: str
    sent_at: datetime | None
    total_recipients: int
    sent_count: int
    dnd_count: int
    blocked_count: int
    error_count: int
    created_at: datetime
    edited_at: datetime | None
    deleted_at: datetime | None
    telegram_pending_count: int


def _to_out(b: Broadcast, telegram_pending_count: int = 0) -> BroadcastOut:
    return BroadcastOut(
        id=b.id, body_markdown=b.body_markdown, media_asset_id=b.media_asset_id,
        target_category=b.target_category, target_ref_id=b.target_ref_id, silent=b.silent,
        scheduled_at=b.scheduled_at, status=b.status, sent_at=b.sent_at,
        total_recipients=b.total_recipients, sent_count=b.sent_count, dnd_count=b.dnd_count,
        blocked_count=b.blocked_count, error_count=b.error_count, created_at=b.created_at,
        edited_at=b.edited_at, deleted_at=b.deleted_at, telegram_pending_count=telegram_pending_count,
    )


def _http_error(exc: BroadcastError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


async def _out_with_pending(db: AsyncSession, broadcast: Broadcast) -> BroadcastOut:
    counts = await telegram_pending_counts(db, [broadcast.id])
    return _to_out(broadcast, counts.get(broadcast.id, 0))


@router.post("", response_model=BroadcastOut, status_code=status.HTTP_201_CREATED, dependencies=[AdminAuth])
async def create_admin_broadcast(
    body: BroadcastCreateRequest, background_tasks: BackgroundTasks, db: AsyncSession = DB,
):
    _validate_target(body.target_category, body.target_ref_id)
    if body.media_asset_id is not None and await db.get(MediaAsset, body.media_asset_id) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Media asset not found")
    try:
        validate_body(body.body_markdown, body.media_asset_id is not None)
    except BroadcastError as exc:
        raise _http_error(exc)

    if body.scheduled_at is not None and body.scheduled_at.tzinfo is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "scheduled_at_timezone_required")

    now = datetime.now(timezone.utc)
    is_scheduled_for_later = body.scheduled_at is not None and body.scheduled_at > now
    broadcast = Broadcast(
        body_markdown=body.body_markdown, media_asset_id=body.media_asset_id,
        target_category=body.target_category, target_ref_id=body.target_ref_id, silent=body.silent,
        scheduled_at=body.scheduled_at,
        status="scheduled" if is_scheduled_for_later else "sending",
    )
    db.add(broadcast)
    await db.commit()
    await db.refresh(broadcast)

    if not is_scheduled_for_later:
        background_tasks.add_task(dispatch_broadcast_standalone, broadcast.id)

    return _to_out(broadcast)


async def dispatch_broadcast_standalone(broadcast_id: int) -> None:
    from app.database import AsyncSessionFactory

    async with AsyncSessionFactory() as db:
        await dispatch_claimed_broadcast(db, broadcast_id)


async def sync_broadcast_telegram_standalone() -> None:
    from app.services.worker_lock import run_singleton
    from app.tasks.broadcast_scheduler import run_broadcast_telegram_sync
    from app.tasks.scheduler import job_lock_name

    await run_singleton(job_lock_name("broadcast_telegram_sync"), run_broadcast_telegram_sync)


@router.get("", response_model=list[BroadcastOut], dependencies=[AdminAuth])
async def list_admin_broadcasts(db: AsyncSession = DB):
    result = await db.execute(select(Broadcast).order_by(Broadcast.created_at.desc(), Broadcast.id.desc()))
    broadcasts = result.scalars().all()
    counts = await telegram_pending_counts(db, [b.id for b in broadcasts])
    return [_to_out(b, counts.get(b.id, 0)) for b in broadcasts]


@router.get("/{broadcast_id}", response_model=BroadcastOut, dependencies=[AdminAuth])
async def get_admin_broadcast(broadcast_id: int, db: AsyncSession = DB):
    broadcast = await db.get(Broadcast, broadcast_id)
    if broadcast is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Broadcast not found")
    return await _out_with_pending(db, broadcast)


@router.post("/{broadcast_id}/close-interrupted", response_model=BroadcastOut, dependencies=[AdminAuth])
async def close_admin_interrupted_broadcast(broadcast_id: int, db: AsyncSession = DB):
    try:
        broadcast = await close_interrupted_broadcast(db, broadcast_id)
    except BroadcastError as exc:
        await db.rollback()
        raise _http_error(exc) from exc
    return await _out_with_pending(db, broadcast)


class BroadcastUpdateRequest(BaseModel):
    body_markdown: str | None = Field(default=None, max_length=8192)
    media_asset_id: int | None = None
    target_category: Literal[_TARGET_CATEGORIES] | None = None
    target_ref_id: int | None = None
    silent: bool | None = None
    scheduled_at: datetime | None = None


@router.patch("/{broadcast_id}", response_model=BroadcastOut, dependencies=[AdminAuth])
async def update_admin_broadcast(
    broadcast_id: int, body: BroadcastUpdateRequest, background_tasks: BackgroundTasks, db: AsyncSession = DB,
):
    try:
        broadcast = await lock_broadcast(db, broadcast_id)
        changes = await apply_broadcast_update(
            db, broadcast, body.model_dump(exclude_unset=True), datetime.now(timezone.utc),
        )
    except BroadcastError as exc:
        await db.rollback()
        raise _http_error(exc)

    await db.flush()
    await delete_orphan_media(db, changes.orphan_media_asset_id)
    await db.commit()
    await db.refresh(broadcast)

    if changes.telegram_sync_needed:
        background_tasks.add_task(sync_broadcast_telegram_standalone)
    return await _out_with_pending(db, broadcast)


@router.delete("/{broadcast_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[AdminAuth])
async def delete_admin_broadcast(broadcast_id: int, background_tasks: BackgroundTasks, db: AsyncSession = DB):
    try:
        broadcast = await lock_broadcast(db, broadcast_id)
        sync_needed = await mark_broadcast_deleted(db, broadcast, datetime.now(timezone.utc))
    except BroadcastError as exc:
        await db.rollback()
        raise _http_error(exc)
    await db.commit()

    if sync_needed:
        background_tasks.add_task(sync_broadcast_telegram_standalone)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
