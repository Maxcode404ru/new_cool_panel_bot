import logging
from datetime import datetime
from functools import partial

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import DB, AdminAuth, AdminAuthSSE, resolve_session_user
from app.api.v1.support import _status_for, read_message_images
from app.models import Notification, SupportTicket
from app.models.support_ticket import TICKET_CATEGORIES
from app.services import remnawave, sse, tickets
from app.services.telegram_notify import send_to_user
from app.services.user_notify import count_unread_notifications

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin", "admin-support"])


# ─── Support tickets ────────────────────────────────────────────────────────

class AdminTicketMessageOut(BaseModel):
    id: int
    sender_type: str
    sender_admin_telegram_id: int | None
    text: str | None
    has_image: bool
    image_ids: list[int]
    created_at: datetime


class AdminTicketOut(BaseModel):
    id: int
    category: str
    status: str
    user_id: int | None
    user_telegram_id: int | None
    username: str | None
    created_at: datetime
    updated_at: datetime
    closed_by: str | None
    closed_at: datetime | None
    remnawave_url: str | None
    messages: list[AdminTicketMessageOut]


class AdminTicketListResponse(BaseModel):
    items: list[AdminTicketOut]
    total: int
    page: int
    page_size: int


class AdminSupportPendingCountOut(BaseModel):
    pending_count: int


def _to_admin_ticket_out(ticket: SupportTicket) -> AdminTicketOut:
    return AdminTicketOut(
        id=ticket.id,
        category=ticket.category,
        status=ticket.status,
        user_id=ticket.user_id,
        user_telegram_id=ticket.user.telegram_id if ticket.user else None,
        username=ticket.user.username if ticket.user else None,
        created_at=ticket.created_at,
        updated_at=ticket.updated_at,
        closed_by=ticket.closed_by,
        closed_at=ticket.closed_at,
        remnawave_url=remnawave.get_user_admin_url(
            ticket.user.remnawave_numeric_id if ticket.user else None
        ),
        messages=[
            AdminTicketMessageOut(
                id=m.id, sender_type=m.sender_type, sender_admin_telegram_id=m.sender_admin_telegram_id,
                text=m.text, has_image=m.has_image, image_ids=m.image_ids, created_at=m.created_at,
            )
            for m in ticket.messages
        ],
    )


@router.get("/support/tickets", response_model=AdminTicketListResponse, dependencies=[AdminAuth])
async def list_admin_tickets(
    ticket_status: str | None = Query(None, alias="status"),
    category: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = DB,
):
    base_filter = []
    if ticket_status:
        base_filter.append(SupportTicket.status == ticket_status)
    if category:
        base_filter.append(SupportTicket.category == category)

    total_result = await db.execute(select(func.count()).select_from(SupportTicket).where(*base_filter))
    total = total_result.scalar_one()

    items_result = await db.execute(
        select(SupportTicket)
        .options(selectinload(SupportTicket.messages), selectinload(SupportTicket.user))
        .where(*base_filter)
        .order_by(SupportTicket.updated_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = [_to_admin_ticket_out(t) for t in items_result.scalars().all()]
    return AdminTicketListResponse(items=items, total=total, page=page, page_size=page_size)


@router.get(
    "/support/pending-count", response_model=AdminSupportPendingCountOut, dependencies=[AdminAuth]
)
async def get_admin_support_pending_count(db: AsyncSession = DB):
    return AdminSupportPendingCountOut(pending_count=await tickets.count_pending_user_replies(db))


async def _get_admin_ticket(db: AsyncSession, ticket_id: int) -> SupportTicket:
    result = await db.execute(
        select(SupportTicket)
        .options(selectinload(SupportTicket.messages), selectinload(SupportTicket.user))
        .where(SupportTicket.id == ticket_id)
        .execution_options(populate_existing=True)
    )
    ticket = result.scalar_one_or_none()
    if not ticket:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")
    return ticket


@router.get("/support/tickets/{ticket_id}", response_model=AdminTicketOut, dependencies=[AdminAuth])
async def get_admin_ticket(ticket_id: int, db: AsyncSession = DB):
    ticket = await _get_admin_ticket(db, ticket_id)
    return _to_admin_ticket_out(ticket)


@router.post("/support/tickets/{ticket_id}/messages", response_model=AdminTicketOut)
async def add_admin_ticket_message(
    ticket_id: int,
    text: str | None = Form(None),
    image: UploadFile | None = File(None),
    images: list[UploadFile] | None = File(None),
    session: dict = AdminAuth,
    db: AsyncSession = DB,
):
    ticket = await _get_admin_ticket(db, ticket_id)
    acting_admin = await resolve_session_user(db, session)
    images_raw = await read_message_images(image, images)
    try:
        await tickets.add_message(
            db, ticket, sender_type="admin", text=text, images_raw=images_raw,
            sender_admin_telegram_id=acting_admin.telegram_id if acting_admin else None,
        )
    except tickets.TicketError as exc:
        raise HTTPException(status_code=_status_for(exc.code), detail=exc.code)

    if ticket.user_id is not None and ticket.user is not None:
        notification = Notification(user_id=ticket.user_id, type="ticket_reply", ticket_id=ticket.id)
        db.add(notification)
        await db.commit()
        await db.refresh(notification)

        sse.publish_to_user(ticket.user_id, "notification", {
            "id": notification.id,
            "type": notification.type,
            "ticket_id": notification.ticket_id,
            "message": notification.message,
            "read": notification.read,
            "created_at": notification.created_at.isoformat(),
            "unread_count": await count_unread_notifications(db, ticket.user_id),
        })
        if not ticket.user.is_banned:
            try:
                await send_to_user(
                    ticket.user.telegram_id,
                    f"💬 <b>Ответ в тикете #{ticket.id}</b>\n\nАдминистратор ответил на ваше обращение в поддержку.",
                    reply_markup={"inline_keyboard": [[
                        {"text": "Открыть тикет", "web_app": {"url": f"https://vpn.twentur.com/support?ticket={ticket.id}"}}
                    ]]},
                    disable_notification=ticket.user.notifications_muted,
                )
            except Exception as exc:
                logger.error(
                    "Failed to send ticket-reply Telegram notification (ticket=%s, user=%s): %s",
                    ticket.id, ticket.user.telegram_id, exc,
                )

    ticket = await _get_admin_ticket(db, ticket_id)
    return _to_admin_ticket_out(ticket)


@router.post("/support/tickets/{ticket_id}/close", response_model=AdminTicketOut, dependencies=[AdminAuth])
async def close_admin_ticket(ticket_id: int, db: AsyncSession = DB):
    ticket = await _get_admin_ticket(db, ticket_id)
    try:
        await tickets.close_ticket(db, ticket, closed_by="admin")
    except tickets.TicketError as exc:
        raise HTTPException(status_code=_status_for(exc.code), detail=exc.code)
    ticket = await _get_admin_ticket(db, ticket_id)
    return _to_admin_ticket_out(ticket)


@router.get("/support/tickets/{ticket_id}/messages/{message_id}/image", dependencies=[AdminAuth])
async def get_admin_ticket_message_image(ticket_id: int, message_id: int, db: AsyncSession = DB):
    ticket = await _get_admin_ticket(db, ticket_id)
    image = await tickets.get_message_image(db, ticket.id, message_id)
    if image is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
    content, media_type = image
    return Response(content=content, media_type=media_type)


@router.get(
    "/support/tickets/{ticket_id}/messages/{message_id}/images/{image_id}", dependencies=[AdminAuth]
)
async def get_admin_ticket_message_image_by_id(
    ticket_id: int, message_id: int, image_id: int, db: AsyncSession = DB
):
    ticket = await _get_admin_ticket(db, ticket_id)
    image = await tickets.get_message_image(db, ticket.id, message_id, image_id)
    if image is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
    content, media_type = image
    return Response(content=content, media_type=media_type)


@router.get("/support/categories", dependencies=[AdminAuth])
async def get_admin_ticket_categories():
    return list(TICKET_CATEGORIES)


@router.get("/support/stream")
async def stream_admin_support(session: dict = AdminAuthSSE):
    queue = sse.subscribe_admin()

    return StreamingResponse(
        sse.event_stream(queue, partial(sse.unsubscribe_admin, queue)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
