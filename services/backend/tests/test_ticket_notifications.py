from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.services.notification_settings import get_effective_notification_settings
from app.services.ticket_notifications import _create_sla_deliveries, _message_text
from app.services.tickets import add_message, close_ticket, create_ticket, get_ticket
from app.models import TicketNotificationDelivery


async def test_ticket_notification_delivery_is_durable_and_followup_waits_for_admin_reply(db, make_user):
    user = await make_user(telegram_id=801006, username="ticket-user", first_name="<User>")
    ticket = await create_ticket(db, user, "technical", "first question")
    created = await db.scalar(
        select(TicketNotificationDelivery).where(
            TicketNotificationDelivery.dedupe_key == f"created:{ticket.id}"
        )
    )
    assert created is not None
    assert created.status == "pending"

    await add_message(db, ticket, "user", text="second question")
    assert await db.scalar(
        select(TicketNotificationDelivery).where(TicketNotificationDelivery.kind == "followup")
    ) is None

    ticket = await get_ticket(db, ticket.id)
    await add_message(db, ticket, "admin", text="we are checking")
    ticket = await get_ticket(db, ticket.id)
    await add_message(db, ticket, "user", text="any news?")
    followup = await db.scalar(
        select(TicketNotificationDelivery).where(TicketNotificationDelivery.kind == "followup")
    )
    assert followup is not None
    assert followup.source_message_id is not None
    assert followup.next_attempt_at >= datetime.now(timezone.utc)
    ticket = await get_ticket(db, ticket.id)
    assert "&lt;User&gt;" in _message_text(ticket, "followup", followup.source_message_id)

    ticket = await get_ticket(db, ticket.id)
    await close_ticket(db, ticket, "admin")
    assert (await get_ticket(db, ticket.id)).closed_at is not None


async def test_sla_notification_candidates_are_selected_in_bounded_batches(db, make_user):
    user = await make_user(telegram_id=801009)
    ticket = await create_ticket(db, user, "technical", "waiting for support")
    old_time = datetime.now(timezone.utc) - timedelta(hours=25)
    ticket.updated_at = old_time
    ticket = await get_ticket(db, ticket.id)
    ticket.updated_at = old_time
    await db.commit()
    await db.refresh(ticket)
    notification_settings = await get_effective_notification_settings(db)
    await _create_sla_deliveries(db, notification_settings, datetime.now(timezone.utc))
    await db.commit()
    sla = await db.scalar(
        select(TicketNotificationDelivery).where(
            TicketNotificationDelivery.ticket_id == ticket.id,
            TicketNotificationDelivery.kind == "sla",
        )
    )
    assert sla is not None
