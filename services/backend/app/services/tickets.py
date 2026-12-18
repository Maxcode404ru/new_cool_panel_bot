import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import (
    SupportTicket,
    SupportTicketMessage,
    SupportTicketMessageImage,
    TicketNotificationDelivery,
    User,
)
from app.models.support_ticket import TICKET_CATEGORIES
from app.services import sse
from app.services.notification_settings import get_effective_notification_settings
from app.services.ticket_image import InvalidTicketImage, sanitize_ticket_image

_MAX_OPEN_TICKETS_PER_USER = 5
_MAX_TEXT_LENGTH = 2000
MAX_IMAGES_PER_MESSAGE = 10
TICKET_AUTO_CLOSE_HOURS = 72
_AUTO_CLOSE_AFTER = timedelta(hours=TICKET_AUTO_CLOSE_HOURS)
_AUTO_CLOSE_BATCH = 500


class TicketError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _latest_message_id():
    return (
        select(func.max(SupportTicketMessage.id))
        .where(SupportTicketMessage.ticket_id == SupportTicket.id)
        .correlate(SupportTicket)
        .scalar_subquery()
    )


async def count_pending_user_replies(db: AsyncSession) -> int:
    result = await db.execute(
        select(func.count())
        .select_from(SupportTicket)
        .join(SupportTicketMessage, SupportTicketMessage.id == _latest_message_id())
        .where(
            SupportTicket.status == "open",
            SupportTicketMessage.sender_type == "user",
        )
    )
    return result.scalar_one()


async def auto_close_stale_tickets(db: AsyncSession, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    cutoff = now - _AUTO_CLOSE_AFTER
    stale_ticket_ids = (
        select(SupportTicket.id)
        .join(SupportTicketMessage, SupportTicketMessage.id == _latest_message_id())
        .where(
            SupportTicket.status == "open",
            SupportTicketMessage.sender_type == "admin",
            SupportTicketMessage.created_at <= cutoff,
        )
        .order_by(SupportTicket.updated_at, SupportTicket.id)
        .limit(_AUTO_CLOSE_BATCH)
    )
    result = await db.execute(
        update(SupportTicket)
        .where(SupportTicket.id.in_(stale_ticket_ids))
        .values(status="closed", closed_by="auto", closed_at=now)
        .returning(SupportTicket.id)
    )
    closed_ids = result.scalars().all()
    await db.commit()
    return len(closed_ids)


def _message_event(message: SupportTicketMessage) -> dict:
    return {
        "ticket_id": message.ticket_id,
        "message_id": message.id,
        "sender_type": message.sender_type,
        "text": message.text,
        "has_image": message.has_image,
        "image_ids": message.image_ids,
        "created_at": message.created_at.isoformat(),
    }


async def create_ticket(db: AsyncSession, user: User, category: str, text: str) -> SupportTicket:
    if category not in TICKET_CATEGORIES:
        raise TicketError("invalid_category")
    text = (text or "").strip()
    if not text:
        raise TicketError("empty_message")
    if len(text) > _MAX_TEXT_LENGTH:
        raise TicketError("message_too_long")

    open_count_result = await db.execute(
        select(SupportTicket).where(SupportTicket.user_id == user.id, SupportTicket.status == "open")
    )
    if len(open_count_result.scalars().all()) >= _MAX_OPEN_TICKETS_PER_USER:
        raise TicketError("too_many_open_tickets")

    ticket = SupportTicket(user_id=user.id, category=category, status="open")
    db.add(ticket)
    await db.flush()

    message = SupportTicketMessage(ticket_id=ticket.id, sender_type="user", text=text)
    db.add(message)
    await db.flush()
    db.add(TicketNotificationDelivery(
        ticket_id=ticket.id,
        source_message_id=message.id,
        kind="created",
        dedupe_key=f"created:{ticket.id}",
        status="pending",
        attempts=0,
        next_attempt_at=datetime.now(timezone.utc),
    ))
    await db.commit()
    await db.refresh(ticket)
    await db.refresh(message)
    sse.publish_to_admins("ticket_message", _message_event(message))
    return ticket


async def get_ticket(db: AsyncSession, ticket_id: int) -> SupportTicket | None:
    result = await db.execute(
        select(SupportTicket)
        .options(selectinload(SupportTicket.messages))
        .where(SupportTicket.id == ticket_id)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def get_message_image(
    db: AsyncSession, ticket_id: int, message_id: int, image_id: int | None = None,
) -> tuple[bytes, str] | None:
    query = (
        select(SupportTicketMessageImage.data, SupportTicketMessageImage.content_type)
        .join(SupportTicketMessage, SupportTicketMessage.id == SupportTicketMessageImage.message_id)
        .where(SupportTicketMessage.id == message_id, SupportTicketMessage.ticket_id == ticket_id)
    )
    if image_id is None:
        query = query.order_by(SupportTicketMessageImage.position).limit(1)
    else:
        query = query.where(SupportTicketMessageImage.id == image_id)
    row = (await db.execute(query)).first()
    if row is None:
        return None
    return row.data, row.content_type


async def add_message(
    db: AsyncSession,
    ticket: SupportTicket,
    sender_type: str,
    text: str | None = None,
    images_raw: list[bytes] | None = None,
    sender_admin_telegram_id: int | None = None,
) -> SupportTicketMessage:
    if ticket.status != "open":
        raise TicketError("ticket_closed")

    text = (text or "").strip() or None
    if text and len(text) > _MAX_TEXT_LENGTH:
        raise TicketError("message_too_long")
    images_raw = [raw for raw in images_raw or [] if raw]
    if not text and not images_raw:
        raise TicketError("empty_message")
    if len(images_raw) > MAX_IMAGES_PER_MESSAGE:
        raise TicketError("too_many_images")

    had_admin_reply = False
    if sender_type == "user":
        had_admin_reply = bool(await db.scalar(
            select(SupportTicketMessage.id)
            .where(
                SupportTicketMessage.ticket_id == ticket.id,
                SupportTicketMessage.sender_type == "admin",
            )
            .limit(1)
        ))

    images = []
    for position, raw in enumerate(images_raw):
        try:
            sanitized = await asyncio.to_thread(sanitize_ticket_image, raw)
        except InvalidTicketImage as exc:
            raise TicketError(f"invalid_image:{exc}")
        images.append(SupportTicketMessageImage(
            position=position,
            data=sanitized.data,
            content_type=sanitized.content_type,
            size_bytes=sanitized.size_bytes,
        ))

    now = datetime.now(timezone.utc)
    message = SupportTicketMessage(
        ticket_id=ticket.id,
        sender_type=sender_type,
        sender_admin_telegram_id=sender_admin_telegram_id,
        text=text,
        images=images,
    )
    db.add(message)
    ticket.updated_at = now
    await db.flush()
    if sender_type == "user" and had_admin_reply:
        notification_settings = await get_effective_notification_settings(db)
        db.add(TicketNotificationDelivery(
            ticket_id=ticket.id,
            source_message_id=message.id,
            kind="followup",
            dedupe_key=f"followup:{message.id}",
            status="pending",
            attempts=0,
            next_attempt_at=now + timedelta(minutes=notification_settings.ticket_followup_delay_minutes),
        ))
    await db.commit()
    await db.refresh(message)

    if sender_type == "user":
        sse.publish_to_admins("ticket_message", _message_event(message))
    elif sender_type == "admin" and ticket.user_id is not None:
        sse.publish_to_user(ticket.user_id, "ticket_message", _message_event(message))

    return message


async def close_ticket(db: AsyncSession, ticket: SupportTicket, closed_by: str) -> None:
    if ticket.status != "open":
        raise TicketError("ticket_closed")
    ticket.status = "closed"
    ticket.closed_by = closed_by
    ticket.closed_at = datetime.now(timezone.utc)
    await db.commit()
