from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import (
    AccountMergeChallenge,
    ExternalAuthState,
    Notification,
    SubscriptionAbuseAlert,
    SupportTicket,
    TelegramLoginCode,
    TelegramLoginRateLimit,
    TicketNotificationDelivery,
)
from app.services.ephemeral_retention import cleanup_ephemeral_data

NOW = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)


async def test_cleanup_removes_expired_login_codes_and_states(db, make_user):
    canonical = await make_user()
    secondary = await make_user()
    db.add(
        TelegramLoginCode(
            code_hash="old-code",
            poll_token_hash="old-poll",
            expires_at=NOW - timedelta(hours=30),
        )
    )
    db.add(
        TelegramLoginCode(
            code_hash="fresh-code",
            poll_token_hash="fresh-poll",
            expires_at=NOW - timedelta(hours=2),
        )
    )
    db.add(
        ExternalAuthState(
            state_hash="old-state",
            provider="telegram",
            mode="login",
            expires_at=NOW - timedelta(hours=30),
        )
    )
    db.add(
        ExternalAuthState(
            state_hash="fresh-state",
            provider="telegram",
            mode="login",
            expires_at=NOW - timedelta(hours=2),
        )
    )
    db.add(
        AccountMergeChallenge(
            challenge_hash="old-challenge",
            canonical_user_id=canonical.id,
            secondary_user_id=secondary.id,
            provider="telegram",
            expires_at=NOW - timedelta(hours=30),
        )
    )
    await db.commit()

    removed = await cleanup_ephemeral_data(db, now=NOW)

    assert removed["telegram_login_codes"] == 1
    assert removed["external_auth_states"] == 1
    assert removed["account_merge_challenges"] == 1
    remaining_codes = await db.scalars(select(TelegramLoginCode))
    assert [row.code_hash for row in remaining_codes] == ["fresh-code"]
    remaining_states = await db.scalars(select(ExternalAuthState))
    assert [row.state_hash for row in remaining_states] == ["fresh-state"]


async def test_cleanup_removes_stale_login_rate_limits(db):
    db.add(
        TelegramLoginRateLimit(
            client_ip_hash="stale-ip",
            window_started_at=NOW - timedelta(days=31),
            request_count=3,
        )
    )
    db.add(
        TelegramLoginRateLimit(
            client_ip_hash="fresh-ip",
            window_started_at=NOW - timedelta(days=1),
            request_count=1,
        )
    )
    await db.commit()

    removed = await cleanup_ephemeral_data(db, now=NOW)

    assert removed["telegram_login_rate_limits"] == 1
    remaining = await db.scalars(select(TelegramLoginRateLimit))
    assert [row.client_ip_hash for row in remaining] == ["fresh-ip"]


async def test_cleanup_removes_only_terminal_deliveries(db):
    ticket = SupportTicket(user_id=None, category="technical", status="open")
    db.add(ticket)
    await db.flush()

    old_delivery = TicketNotificationDelivery(
        ticket_id=ticket.id,
        kind="ticket_reply",
        dedupe_key="old-sent",
        status="sent",
        attempts=1,
        next_attempt_at=NOW,
        updated_at=NOW - timedelta(days=31),
    )
    fresh_delivery = TicketNotificationDelivery(
        ticket_id=ticket.id,
        kind="ticket_reply",
        dedupe_key="fresh-sent",
        status="sent",
        attempts=1,
        next_attempt_at=NOW,
        updated_at=NOW - timedelta(days=1),
    )
    pending_delivery = TicketNotificationDelivery(
        ticket_id=ticket.id,
        kind="ticket_reply",
        dedupe_key="old-pending",
        status="pending",
        attempts=0,
        next_attempt_at=NOW,
        updated_at=NOW - timedelta(days=31),
    )
    db.add_all([old_delivery, fresh_delivery, pending_delivery])
    await db.commit()

    removed = await cleanup_ephemeral_data(db, now=NOW)

    assert removed["ticket_notification_deliveries"] == 1
    remaining = await db.scalars(select(TicketNotificationDelivery))
    assert sorted(row.dedupe_key for row in remaining) == ["fresh-sent", "old-pending"]


async def test_cleanup_removes_old_notifications_but_keeps_fresh(db, make_user):
    user = await make_user()
    db.add(Notification(user_id=user.id, type="broadcast", created_at=NOW - timedelta(days=91)))
    db.add(Notification(user_id=user.id, type="broadcast", created_at=NOW - timedelta(days=10)))
    await db.commit()

    removed = await cleanup_ephemeral_data(db, now=NOW)

    assert removed["notifications"] == 1
    remaining = await db.scalars(select(Notification))
    assert len(list(remaining)) == 1


async def test_cleanup_removes_resolved_abuse_alerts_but_keeps_open(db, make_user):
    user = await make_user()
    db.add(
        SubscriptionAbuseAlert(
            user_id=user.id,
            ip_count=5,
            device_limit=2,
            status="dismissed",
            resolved_at=NOW - timedelta(days=91),
        )
    )
    db.add(
        SubscriptionAbuseAlert(
            user_id=user.id,
            ip_count=5,
            device_limit=2,
            status="open",
        )
    )
    await db.commit()

    removed = await cleanup_ephemeral_data(db, now=NOW)

    assert removed["subscription_abuse_alerts"] == 1
    remaining = await db.scalars(select(SubscriptionAbuseAlert))
    assert [row.status for row in remaining] == ["open"]
