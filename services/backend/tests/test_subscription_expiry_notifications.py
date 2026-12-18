from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models import Plan, SubscriptionExpiryNotification
from app.services import subscription_expiry
from app.tasks import scheduler as scheduler_module


def _plan() -> Plan:
    return Plan(
        name="PRO",
        price=Decimal("100.00"),
        duration_days=30,
        plan_type="periodic",
        name_ru="<PRO>",
        name_en="PRO",
    )


def _capture_telegram(monkeypatch, *, outcomes: list[bool] | None = None):
    calls: list[tuple[int, str, dict]] = []
    remaining = list(outcomes or [])

    async def _send(telegram_id: int, text: str, **kwargs):
        calls.append((telegram_id, text, kwargs))
        return remaining.pop(0) if remaining else True

    monkeypatch.setattr(subscription_expiry.user_notify.telegram_notify, "send_to_user", _send)
    return calls


def test_reminder_threshold_uses_the_most_urgent_due_window():
    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)

    assert subscription_expiry.reminder_threshold_days(now + timedelta(days=6), now) is None
    assert subscription_expiry.reminder_threshold_days(now + timedelta(days=5), now) == 5
    assert subscription_expiry.reminder_threshold_days(
        now + timedelta(days=5) + timedelta(seconds=1), now
    ) is None
    assert subscription_expiry.reminder_threshold_days(now + timedelta(days=3), now) == 3
    assert subscription_expiry.reminder_threshold_days(now + timedelta(days=1), now) == 1
    assert subscription_expiry.reminder_threshold_days(now, now) is None
    assert subscription_expiry.reminder_threshold_days(now - timedelta(seconds=1), now) is None


async def test_sends_each_threshold_once_per_expiry_cycle(db, make_user, monkeypatch):
    plan = _plan()
    db.add(plan)
    await db.commit()

    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    expires_at = now + timedelta(days=5) - timedelta(hours=1)
    user = await make_user(
        telegram_id=950200001,
        subscription_status="active",
        subscription_expires_at=expires_at,
        current_plan_name=plan.name,
        language_code="ru",
    )
    calls = _capture_telegram(monkeypatch)

    assert await subscription_expiry.send_due_subscription_expiry_notifications(db, now) == 1
    assert len(calls) == 1
    chat_id, text, kwargs = calls[0]
    assert chat_id == user.telegram_id
    assert "через 5 дней" in text
    assert "&lt;PRO&gt;" in text
    assert "<PRO>" not in text
    assert "<b>" in text
    assert kwargs["disable_notification"] is False
    assert kwargs["reply_markup"] == {
        "inline_keyboard": [[
            {"text": "Продлить тариф", "callback_data": "menu:subscribe"},
        ]],
    }

    assert await subscription_expiry.send_due_subscription_expiry_notifications(db, now) == 0
    assert len(calls) == 1

    three_days = expires_at - timedelta(days=3) + timedelta(hours=1)
    assert await subscription_expiry.send_due_subscription_expiry_notifications(db, three_days) == 1
    assert "через 3 дня" in calls[-1][1]

    one_day = expires_at - timedelta(days=1) + timedelta(hours=1)
    assert await subscription_expiry.send_due_subscription_expiry_notifications(db, one_day) == 1
    assert "завтра" in calls[-1][1]

    rows = (
        await db.scalars(
            select(SubscriptionExpiryNotification)
            .where(SubscriptionExpiryNotification.user_id == user.id)
            .order_by(SubscriptionExpiryNotification.threshold_days)
        )
    ).all()
    assert [row.threshold_days for row in rows] == [1, 3, 5]
    assert {row.expires_on for row in rows} == {expires_at.date()}


async def test_failed_delivery_does_not_consume_the_reminder(db, make_user, monkeypatch):
    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    user = await make_user(
        telegram_id=950200002,
        subscription_status="active",
        subscription_expires_at=now + timedelta(days=4),
        current_plan_name="PRO",
    )
    calls = _capture_telegram(monkeypatch, outcomes=[False, True])

    assert await subscription_expiry.send_due_subscription_expiry_notifications(db, now) == 0
    assert len(calls) == 1
    count = await db.scalar(
        select(func.count()).select_from(SubscriptionExpiryNotification).where(
            SubscriptionExpiryNotification.user_id == user.id
        )
    )
    assert count == 0

    assert await subscription_expiry.send_due_subscription_expiry_notifications(db, now) == 1
    assert len(calls) == 2
    count = await db.scalar(
        select(func.count()).select_from(SubscriptionExpiryNotification).where(
            SubscriptionExpiryNotification.user_id == user.id
        )
    )
    assert count == 1


async def test_muted_user_gets_a_silent_message(db, make_user, monkeypatch):
    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    await make_user(
        telegram_id=950200003,
        subscription_status="active",
        subscription_expires_at=now + timedelta(hours=12),
        current_plan_name="PRO",
        notifications_muted=True,
    )
    calls = _capture_telegram(monkeypatch)

    assert await subscription_expiry.send_due_subscription_expiry_notifications(db, now) == 1
    assert calls[0][2]["disable_notification"] is True


async def test_skips_users_outside_the_eligible_state(db, make_user, monkeypatch):
    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    await make_user(
        telegram_id=950200010,
        subscription_status="inactive",
        subscription_expires_at=now + timedelta(days=2),
        current_plan_name="PRO",
    )
    await make_user(
        telegram_id=950200011,
        subscription_status="active",
        subscription_expires_at=now - timedelta(hours=1),
        current_plan_name="PRO",
    )
    await make_user(
        telegram_id=950200012,
        subscription_status="active",
        subscription_expires_at=now + timedelta(days=2),
        current_plan_name="PRO",
        is_banned=True,
    )
    await make_user(
        subscription_status="active",
        subscription_expires_at=now + timedelta(days=2),
        current_plan_name="PRO",
    )
    await make_user(
        telegram_id=950200013,
        subscription_status="active",
        subscription_expires_at=now + timedelta(days=6),
        current_plan_name="PRO",
    )
    await make_user(
        telegram_id=950200014,
        subscription_status="active",
        subscription_expires_at=now + timedelta(days=2),
        current_plan_name=None,
    )
    calls = _capture_telegram(monkeypatch)

    assert await subscription_expiry.send_due_subscription_expiry_notifications(db, now) == 0
    assert calls == []


async def test_direct_expiry_notification_is_suppressed_for_a_banned_user(
    db, make_user, monkeypatch
):
    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    user = await make_user(
        telegram_id=950200030,
        subscription_status="active",
        subscription_expires_at=now + timedelta(days=1),
        current_plan_name="PRO",
        is_banned=True,
    )

    async def _unexpected(*args, **kwargs):
        raise AssertionError("a banned user must not receive an expiry reminder")

    monkeypatch.setattr(subscription_expiry.user_notify.telegram_notify, "send_to_user", _unexpected)

    assert await subscription_expiry.user_notify.notify_subscription_expiring(
        user, "PRO", now + timedelta(days=1), 1,
    ) is False


async def test_renewal_starts_a_new_reminder_cycle(db, make_user, monkeypatch):
    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    expires_at = now + timedelta(days=5) - timedelta(hours=1)
    user = await make_user(
        telegram_id=950200020,
        subscription_status="active",
        subscription_expires_at=expires_at,
        current_plan_name="PRO",
    )
    _capture_telegram(monkeypatch)

    assert await subscription_expiry.send_due_subscription_expiry_notifications(db, now) == 1

    renewed_until = expires_at + timedelta(days=30)
    user.subscription_expires_at = renewed_until
    await db.commit()

    assert await subscription_expiry.send_due_subscription_expiry_notifications(db, now) == 0
    renewed_now = renewed_until - timedelta(days=5) + timedelta(hours=1)
    assert await subscription_expiry.send_due_subscription_expiry_notifications(db, renewed_now) == 1

    rows = (
        await db.scalars(
            select(SubscriptionExpiryNotification).where(
                SubscriptionExpiryNotification.user_id == user.id,
                SubscriptionExpiryNotification.threshold_days == 5,
            )
        )
    ).all()
    assert {row.expires_on for row in rows} == {expires_at.date(), renewed_until.date()}


def test_scheduler_runs_expiry_reminders_every_eight_hours_under_its_singleton_lock(monkeypatch):
    from app.tasks.subscription_expiry_notifications import run_subscription_expiry_notifications

    captured = []
    monkeypatch.setattr(
        scheduler_module.scheduler, "add_job",
        lambda *args, **kwargs: captured.append((args, kwargs)),
    )
    monkeypatch.setattr(scheduler_module.scheduler, "start", lambda: None)
    scheduler_module.setup_scheduler()

    args, options = next(
        item for item in captured if item[1]["id"] == "subscription_expiry_notifications"
    )
    assert args[1] == "interval"
    assert options["hours"] == 8
    assert args[0].func is scheduler_module.run_singleton
    assert args[0].args == (
        "scheduler:subscription_expiry_notifications",
        run_subscription_expiry_notifications,
    )
