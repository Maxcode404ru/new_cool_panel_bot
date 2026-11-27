import html
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import AsyncSessionFactory
from app.models import SupportTicket, SupportTicketMessage, TicketNotificationDelivery
from app.services import telegram_notify
from app.services.notification_settings import NotificationSettingsSnapshot, get_effective_notification_settings

logger = logging.getLogger(__name__)

_MAX_BATCH = 100
_STALE_SENDING_AFTER = timedelta(minutes=5)
_RETRY_DELAY = timedelta(minutes=5)


@dataclass(frozen=True)
class _DeliveryPayload:
    delivery_id: int
    target: str
    text: str


def _user_label(ticket: SupportTicket) -> str:
    user = ticket.user
    if user is None:
        return "Пользователь удалён"
    name = " ".join(part for part in (user.first_name, user.last_name) if part).strip() or "Пользователь"
    username = f"@{user.username}" if user.username else "—"
    telegram_id = str(user.telegram_id) if user.telegram_id is not None else "—"
    return f"{html.escape(name)} · {html.escape(username)} · <code>{telegram_id}</code>"


def _message_text(ticket: SupportTicket, kind: str, source_message_id: int | None = None) -> str:
    source = next(
        (message for message in ticket.messages if message.id == source_message_id),
        ticket.messages[-1] if ticket.messages else None,
    )
    body = html.escape((source.text if source and source.text else "Вложение без текста")[:1000])
    if kind == "created":
        heading = f"🆕 <b>Новый тикет #{ticket.id}</b>"
    elif kind == "followup":
        heading = f"💬 <b>Новое сообщение в тикете #{ticket.id}</b>"
    else:
        heading = f"⏰ <b>Тикет #{ticket.id} просрочен</b>"
    return f"{heading}\n\n👤 {_user_label(ticket)}\n🗂 {html.escape(ticket.category)}\n\n{body}"


def _event_enabled(settings: NotificationSettingsSnapshot, kind: str) -> bool:
    return settings.events.get({
        "created": "ticket_created",
        "followup": "ticket_followup",
        "sla": "ticket_sla",
    }[kind], True)


def _target(settings: NotificationSettingsSnapshot, ticket: SupportTicket) -> str | None:
    return settings.ticket_category_chats.get(ticket.category) or settings.ticket_main_chat


async def _create_sla_deliveries(db: AsyncSession, settings: NotificationSettingsSnapshot, now: datetime) -> None:
    if not settings.ticket_sla_enabled:
        return
    latest_message_id = (
        select(func.max(SupportTicketMessage.id))
        .where(
            SupportTicketMessage.ticket_id == SupportTicket.id,
            SupportTicketMessage.sender_type == "user",
        )
        .correlate(SupportTicket)
        .scalar_subquery()
    )
    result = await db.execute(
        select(SupportTicket)
        .join(SupportTicketMessage, SupportTicketMessage.id == latest_message_id)
        .options(selectinload(SupportTicket.messages))
        .where(
            SupportTicket.status == "open",
            SupportTicket.updated_at <= now - timedelta(hours=settings.ticket_sla_hours),
            SupportTicketMessage.sender_type == "user",
        )
        .order_by(SupportTicket.updated_at, SupportTicket.id)
        .limit(_MAX_BATCH)
    )
    for ticket in result.scalars().all():
        if not ticket.messages:
            continue
        last_message = ticket.messages[-1]
        if last_message.sender_type != "user":
            continue
        dedupe_key = f"sla:{last_message.id}"
        delivery = await db.scalar(
            select(TicketNotificationDelivery).where(TicketNotificationDelivery.dedupe_key == dedupe_key)
        )
        if delivery is None:
            db.add(TicketNotificationDelivery(
                ticket_id=ticket.id,
                source_message_id=last_message.id,
                kind="sla",
                dedupe_key=dedupe_key,
                status="pending",
                attempts=0,
                next_attempt_at=now,
            ))
        elif delivery.status == "sent" and delivery.last_sent_at is not None and delivery.last_sent_at <= now - timedelta(hours=settings.ticket_sla_hours):
            delivery.status = "pending"
            delivery.next_attempt_at = now


async def _claim_due_deliveries() -> list[_DeliveryPayload]:
    now = datetime.now(timezone.utc)
    async with AsyncSessionFactory() as db:
        await db.execute(
            update(TicketNotificationDelivery)
            .where(
                TicketNotificationDelivery.status == "sending",
                TicketNotificationDelivery.updated_at < now - _STALE_SENDING_AFTER,
            )
            .values(status="pending", next_attempt_at=now)
        )
        settings = await get_effective_notification_settings(db)
        await _create_sla_deliveries(db, settings, now)

        result = await db.execute(
            select(TicketNotificationDelivery)
            .options(
                selectinload(TicketNotificationDelivery.ticket).selectinload(SupportTicket.messages),
                selectinload(TicketNotificationDelivery.ticket).selectinload(SupportTicket.user),
            )
            .where(
                TicketNotificationDelivery.status == "pending",
                TicketNotificationDelivery.next_attempt_at <= now,
            )
            .order_by(TicketNotificationDelivery.id)
            .limit(_MAX_BATCH)
            .with_for_update(skip_locked=True)
        )
        payloads: list[_DeliveryPayload] = []
        for delivery in result.scalars().all():
            ticket = delivery.ticket
            if ticket is None or ticket.status != "open":
                delivery.status = "skipped"
                continue
            if not _event_enabled(settings, delivery.kind):
                delivery.status = "skipped"
                continue
            target = _target(settings, ticket)
            if not target:
                delivery.status = "skipped"
                continue
            delivery.status = "sending"
            delivery.attempts += 1
            payloads.append(_DeliveryPayload(
                delivery_id=delivery.id,
                target=target,
                text=_message_text(ticket, delivery.kind, delivery.source_message_id),
            ))
        await db.commit()
        return payloads


async def _finish_delivery(payload: _DeliveryPayload, success: bool) -> None:
    now = datetime.now(timezone.utc)
    async with AsyncSessionFactory() as db:
        delivery = await db.get(TicketNotificationDelivery, payload.delivery_id)
        if delivery is None:
            return
        if success:
            delivery.status = "sent"
            delivery.last_sent_at = now
            delivery.last_error = None
        else:
            delivery.status = "pending"
            delivery.next_attempt_at = now + _RETRY_DELAY
            delivery.last_error = "telegram_delivery_failed"
        await db.commit()


async def run_ticket_notification_worker() -> None:
    payloads = await _claim_due_deliveries()
    for payload in payloads:
        try:
            success = await telegram_notify.send_to_chat(payload.target, payload.text)
        except Exception as exc:
            logger.warning("Ticket notification delivery failed (%s): %s", payload.delivery_id, exc)
            success = False
        await _finish_delivery(payload, success)
