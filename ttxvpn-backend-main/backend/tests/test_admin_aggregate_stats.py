from datetime import datetime, timedelta, timezone

import pytest

from app.api.v1.admin_campaigns import list_admin_campaigns
from app.api.v1.admin_stats import get_admin_statistics_support
from app.models import Campaign, SupportTicket, SupportTicketMessage


# ─── Campaign list ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_campaign_list_counts_users_per_campaign(db, make_user):
    busy = Campaign(name="Busy", label="busy", bonuses=[{"type": "none"}])
    empty = Campaign(name="Empty", label="empty", bonuses=[{"type": "none"}])
    db.add_all([busy, empty])
    await db.flush()
    for offset in range(3):
        await make_user(telegram_id=931000001 + offset, campaign_id=busy.id)
    await make_user(telegram_id=931000010)

    campaigns = {item.label: item for item in await list_admin_campaigns(db=db)}

    assert campaigns["busy"].user_count == 3
    assert campaigns["empty"].user_count == 0
    assert [bonus.type for bonus in campaigns["empty"].bonuses] == ["none"]


# ─── Support statistics ────────────────────────────────────────────────────


async def _ticket(db, category, created_at, *, first_admin_after=None, status="open"):
    ticket = SupportTicket(category=category, status=status, created_at=created_at)
    db.add(ticket)
    await db.flush()
    db.add(SupportTicketMessage(ticket_id=ticket.id, sender_type="user", text="help", created_at=created_at))
    if first_admin_after is not None:
        db.add(SupportTicketMessage(
            ticket_id=ticket.id, sender_type="admin", text="later",
            created_at=created_at + first_admin_after + timedelta(minutes=5),
        ))
        db.add(SupportTicketMessage(
            ticket_id=ticket.id, sender_type="admin", text="first",
            created_at=created_at + first_admin_after,
        ))
    await db.flush()
    return ticket


@pytest.mark.asyncio
async def test_support_statistics_aggregates_by_category(db):
    now = datetime.now(timezone.utc)
    await _ticket(db, "billing", now - timedelta(minutes=1), first_admin_after=timedelta(seconds=60))
    await _ticket(db, "billing", now - timedelta(days=3), first_admin_after=timedelta(seconds=180), status="closed")
    await _ticket(db, "technical", now - timedelta(days=20))
    await _ticket(db, "technical", now - timedelta(days=40), first_admin_after=timedelta(seconds=600))

    stats = await get_admin_statistics_support(db=db)

    assert stats.open_count == 3
    created = {item.category: item for item in stats.created}
    assert [item.category for item in stats.created][0] == "all"
    assert (created["all"].week, created["all"].month) == (2, 3)
    assert (created["billing"].week, created["billing"].month) == (2, 2)
    assert (created["technical"].week, created["technical"].month) == (0, 1)
    assert (created["idea"].today, created["idea"].week, created["idea"].month) == (0, 0, 0)

    response = {item.category: item for item in stats.response_time}
    assert response["billing"].sample_count == 2
    assert response["billing"].avg_response_seconds == pytest.approx(120)
    assert response["technical"].sample_count == 1
    assert response["technical"].avg_response_seconds == pytest.approx(600)
    assert response["all"].sample_count == 3
    assert response["all"].avg_response_seconds == pytest.approx(280)
    assert response["idea"].sample_count == 0
    assert response["idea"].avg_response_seconds is None


@pytest.mark.asyncio
async def test_support_statistics_tolerates_unknown_category(db):
    now = datetime.now(timezone.utc)
    await _ticket(db, "legacy", now - timedelta(hours=1), first_admin_after=timedelta(seconds=30))
    await _ticket(db, "other", now - timedelta(hours=1), first_admin_after=timedelta(seconds=90))

    stats = await get_admin_statistics_support(db=db)

    assert "legacy" not in {item.category for item in stats.created}
    created = {item.category: item for item in stats.created}
    assert created["all"].week == 2
    response = {item.category: item for item in stats.response_time}
    assert response["all"].sample_count == 2
    assert response["all"].avg_response_seconds == pytest.approx(60)
    assert response["other"].avg_response_seconds == pytest.approx(90)
