from datetime import datetime
from functools import partial

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, CabinetAuth, CabinetAuthSSE
from app.database import AsyncSessionFactory
from app.models import Notification
from app.services import sse
from app.services.user_notify import cabinet_visible_notification, count_unread_notifications
from app.api.v1.me_common import _get_session_user

router = APIRouter(prefix="/me", tags=["cabinet"])


_NOTIFICATIONS_PAGE_SIZE = 20


class CabinetNotificationOut(BaseModel):
    id: int
    type: str
    ticket_id: int | None
    privilege_id: int | None
    broadcast_id: int | None
    message: str | None
    read: bool
    created_at: datetime


class CabinetNotificationListResponse(BaseModel):
    items: list[CabinetNotificationOut]
    unread_count: int


class CabinetNotificationReadAllResponse(BaseModel):
    unread_count: int


@router.get("/notifications", response_model=CabinetNotificationListResponse)
async def list_me_notifications(session: dict = CabinetAuth, db: AsyncSession = DB):
    user = await _get_session_user(db, session)

    items_result = await db.execute(
        select(Notification)
        .where(Notification.user_id == user.id, cabinet_visible_notification())
        .order_by(Notification.id.desc())
        .limit(_NOTIFICATIONS_PAGE_SIZE)
    )
    items = [
        CabinetNotificationOut(
            id=n.id, type=n.type, ticket_id=n.ticket_id, privilege_id=n.privilege_id,
            broadcast_id=n.broadcast_id, message=n.message, read=n.read, created_at=n.created_at,
        )
        for n in items_result.scalars().all()
    ]

    unread_count = await count_unread_notifications(db, user.id)

    return CabinetNotificationListResponse(items=items, unread_count=unread_count)


@router.post("/notifications/read-all", response_model=CabinetNotificationReadAllResponse)
async def read_all_me_notifications(
    ticket_id: int | None = None, session: dict = CabinetAuth, db: AsyncSession = DB
):
    user = await _get_session_user(db, session)
    filters = [Notification.user_id == user.id, Notification.read.is_(False), cabinet_visible_notification()]
    if ticket_id is not None:
        filters += [Notification.type == "ticket_reply", Notification.ticket_id == ticket_id]
    await db.execute(update(Notification).where(*filters).values(read=True))
    await db.commit()

    if ticket_id is None:
        return CabinetNotificationReadAllResponse(unread_count=0)

    return CabinetNotificationReadAllResponse(unread_count=await count_unread_notifications(db, user.id))


@router.delete("/notifications", response_model=CabinetNotificationReadAllResponse)
async def delete_me_notifications(session: dict = CabinetAuth, db: AsyncSession = DB):
    user = await _get_session_user(db, session)
    await db.execute(
        delete(Notification).where(Notification.user_id == user.id, cabinet_visible_notification())
    )
    await db.commit()
    return CabinetNotificationReadAllResponse(unread_count=0)


@router.get("/notifications/stream")
async def stream_me_notifications(session: dict = CabinetAuthSSE):
    async with AsyncSessionFactory() as db:
        user = await _get_session_user(db, session)
        user_id = user.id
        await db.rollback()

    queue = sse.subscribe_user(user_id)

    return StreamingResponse(
        sse.event_stream(queue, partial(sse.unsubscribe_user, user_id, queue)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
