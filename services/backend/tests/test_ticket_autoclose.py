from datetime import datetime, timedelta, timezone

from app.models import SupportTicket
from app.services.tickets import (
    add_message,
    auto_close_stale_tickets,
    close_ticket,
    count_pending_user_replies,
    create_ticket,
    get_ticket,
)


async def _age_last_message(db, ticket_id: int, hours: int, now: datetime) -> None:
    ticket = await get_ticket(db, ticket_id)
    ticket.messages[-1].created_at = now - timedelta(hours=hours)
    await db.commit()


async def test_auto_close_only_closes_stale_tickets_with_a_last_admin_reply(db, make_user):
    user = await make_user(telegram_id=801020)
    now = datetime.now(timezone.utc)

    stale = await create_ticket(db, user, "technical", "admin answered first")
    await add_message(db, await get_ticket(db, stale.id), "admin", text="answer")
    await _age_last_message(db, stale.id, 73, now)

    recent = await create_ticket(db, user, "billing", "recent admin answer")
    await add_message(db, await get_ticket(db, recent.id), "admin", text="answer")
    await _age_last_message(db, recent.id, 71, now)

    waiting = await create_ticket(db, user, "other", "user is waiting")
    await _age_last_message(db, waiting.id, 73, now)

    assert await auto_close_stale_tickets(db, now=now) == 1

    stale = await get_ticket(db, stale.id)
    assert stale.status == "closed"
    assert stale.closed_by == "auto"
    assert stale.closed_at is not None
    assert (await get_ticket(db, recent.id)).status == "open"
    assert (await get_ticket(db, waiting.id)).status == "open"

    assert await auto_close_stale_tickets(db, now=now) == 0


async def test_pending_count_counts_open_tickets_waiting_for_an_admin_reply(db, make_user):
    from app.api.v1.admin_support import get_admin_support_pending_count

    user = await make_user(telegram_id=801021)

    await create_ticket(db, user, "technical", "waiting one")
    await create_ticket(db, user, "billing", "waiting two")

    answered = await create_ticket(db, user, "other", "answered")
    await add_message(db, await get_ticket(db, answered.id), "admin", text="answer")

    closed = await create_ticket(db, user, "idea", "closed by user")
    await close_ticket(db, await get_ticket(db, closed.id), "user")

    db.add(SupportTicket(user_id=user.id, category="other", status="open"))
    await db.commit()

    assert await count_pending_user_replies(db) == 2
    assert (await get_admin_support_pending_count(db=db)).pending_count == 2
