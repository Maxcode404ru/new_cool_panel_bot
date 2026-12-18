from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.models import Plan
from app.services import remnawave, traffic_reset
from app.services.user.identity import compute_remnawave_fields
from app.tasks import anchored_traffic_reset


def utc(year, month, day, hour=12, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


def _plan(mode: str | None) -> Plan:
    return Plan(
        name="pro", name_ru="Pro", name_en="Pro", price=Decimal("100.00"),
        duration_days=30, plan_type="periodic", device_limit_default=3,
        traffic_reset_mode=mode,
    )


def test_billing_cycle_reset_keeps_the_purchase_day():
    anchor = utc(2026, 9, 9, 10, 30)
    assert traffic_reset.next_reset_at(anchor, utc(2026, 9, 10)) == utc(2026, 10, 9, 10, 30)
    assert traffic_reset.next_reset_at(anchor, utc(2026, 10, 9, 9)) == utc(2026, 10, 9, 10, 30)
    assert traffic_reset.next_reset_at(anchor, utc(2026, 10, 9, 11)) == utc(2026, 11, 9, 10, 30)


def test_billing_cycle_clamps_to_the_last_day_of_a_short_month():
    anchor = utc(2027, 1, 31, 8)
    assert traffic_reset.next_reset_at(anchor, utc(2027, 2, 1)) == utc(2027, 2, 28, 8)
    assert traffic_reset.next_reset_at(utc(2028, 1, 31, 8), utc(2028, 2, 1)) == utc(2028, 2, 29, 8)


def test_billing_cycle_does_not_reset_before_the_anchor():
    assert traffic_reset.scheduled_reset_at_or_before(utc(2026, 9, 9), utc(2026, 9, 1)) is None
    assert traffic_reset.due_billing_reset_at(_user(utc(2026, 9, 9)), utc(2026, 9, 8)) is None


def test_billing_cycle_resets_first_on_the_next_monthly_boundary():
    anchor = utc(2028, 1, 31, 8)
    user = _user(anchor)
    first = utc(2028, 2, 29, 8)
    assert traffic_reset.next_reset_at(anchor, anchor - timedelta(seconds=1)) == first
    assert traffic_reset.due_billing_reset_at(user, anchor) is None
    assert traffic_reset.due_billing_reset_at(user, first - timedelta(seconds=1)) is None
    assert traffic_reset.due_billing_reset_at(user, first) == first
    assert traffic_reset.due_billing_reset_at(user, utc(2028, 4, 30, 9)) == utc(2028, 4, 30, 8)


def _user(anchor, last=None):
    from app.models import User

    return User(
        id=1, telegram_id=1, referral_code="A" * 6,
        traffic_reset_anchor_at=anchor, traffic_reset_last_at=last,
    )


def test_due_reset_advances_after_a_completed_reset():
    user = _user(utc(2026, 9, 9), utc(2026, 10, 9))
    assert traffic_reset.due_billing_reset_at(user, utc(2026, 10, 10)) is None
    assert traffic_reset.due_billing_reset_at(user, utc(2026, 11, 9)) == utc(2026, 11, 9)


async def test_hourly_task_resets_once_and_persists_the_schedule(db, make_user, monkeypatch):
    user = await make_user(
        telegram_id=820000001, remnawave_numeric_id=9201, subscription_status="active",
        subscription_expires_at=utc(2026, 12, 31), current_plan_name="pro",
        traffic_reset_anchor_at=utc(2026, 9, 9, 10), traffic_reset_last_at=None,
    )
    db.add(_plan("billing_cycle_monthly"))
    await db.commit()
    calls: list[int] = []

    async def _reset(remnawave_id):
        calls.append(remnawave_id)
        return {"id": remnawave_id}

    monkeypatch.setattr(anchored_traffic_reset.remnawave, "reset_user_traffic", _reset)

    assert await anchored_traffic_reset.reset_due_traffic(db, utc(2026, 9, 9, 11)) == 0
    assert calls == []
    now = utc(2026, 10, 9, 11)
    assert await anchored_traffic_reset.reset_due_traffic(db, now) == 1
    assert calls == [9201]
    await db.refresh(user)
    assert user.traffic_reset_last_at == utc(2026, 10, 9, 10)
    assert await anchored_traffic_reset.reset_due_traffic(db, now) == 0
    assert calls == [9201]


async def test_hourly_task_retries_after_a_panel_error(db, make_user, monkeypatch):
    user = await make_user(
        telegram_id=820000002, remnawave_numeric_id=9202, subscription_status="active",
        subscription_expires_at=utc(2026, 12, 31), current_plan_name="pro",
        traffic_reset_anchor_at=utc(2026, 9, 9, 10),
    )
    db.add(_plan("billing_cycle_monthly"))
    await db.commit()

    async def _unavailable(remnawave_id):
        raise remnawave.RemnawaveUnavailable("panel down")

    monkeypatch.setattr(anchored_traffic_reset.remnawave, "reset_user_traffic", _unavailable)
    assert await anchored_traffic_reset.reset_due_traffic(db, utc(2026, 10, 9, 11)) == 0
    await db.refresh(user)
    assert user.traffic_reset_last_at is None


async def test_hourly_task_continues_after_identity_rejection_in_multi_user_page(
    db, make_user, monkeypatch,
):
    first = await make_user(
        telegram_id=820000020, remnawave_numeric_id=9220, subscription_status="active",
        subscription_expires_at=utc(2026, 12, 31), current_plan_name="pro",
        traffic_reset_anchor_at=utc(2026, 9, 9, 10),
    )
    second = await make_user(
        telegram_id=820000021, remnawave_numeric_id=9221, subscription_status="active",
        subscription_expires_at=utc(2026, 12, 31), current_plan_name="pro",
        traffic_reset_anchor_at=utc(2026, 9, 9, 10),
    )
    db.add(_plan("billing_cycle_monthly"))
    await db.commit()
    calls: list[int] = []

    async def _reset(remnawave_id):
        calls.append(remnawave_id)
        if remnawave_id == 9220:
            return {"id": 99999, "status": "ACTIVE", "usedTrafficBytes": 0}
        return {"id": remnawave_id, "status": "ACTIVE", "usedTrafficBytes": 0}

    monkeypatch.setattr(
        anchored_traffic_reset.remnawave, "reset_user_traffic", _reset
    )
    assert await anchored_traffic_reset.reset_due_traffic(db, utc(2026, 10, 9, 11)) == 1
    await db.refresh(first)
    await db.refresh(second)
    assert calls == [9220, 9221]
    assert first.traffic_reset_last_at is None
    assert second.traffic_reset_last_at == utc(2026, 10, 9, 10)


async def test_hourly_task_ignores_mismatched_or_concurrently_merged_identity(
    db, make_user, monkeypatch,
):
    from sqlalchemy import select

    from app.models import User

    user = await make_user(
        telegram_id=820000010, remnawave_numeric_id=9210, subscription_status="active",
        subscription_expires_at=utc(2026, 12, 31), current_plan_name="pro",
        traffic_reset_anchor_at=utc(2026, 9, 9, 10),
    )
    canonical = await make_user(telegram_id=820000011)
    user_id = user.id
    canonical_id = canonical.id
    db.add(_plan("billing_cycle_monthly"))
    await db.commit()

    async def _wrong_identity(remnawave_id):
        return {"id": remnawave_id + 1, "status": "ACTIVE", "usedTrafficBytes": 0}

    monkeypatch.setattr(
        anchored_traffic_reset.remnawave, "reset_user_traffic", _wrong_identity
    )
    assert await anchored_traffic_reset.reset_due_traffic(db, utc(2026, 10, 9, 11)) == 0
    await db.refresh(user)
    assert user.traffic_reset_last_at is None

    # Use the test session factory rather than the application engine.
    from app.services import panel_delivery

    factory = panel_delivery._session_factory_for(db)

    async def _reset_then_merged_test(remnawave_id):
        async with factory() as side:
            from app.services.subscription_segments import lock_accounting

            await lock_accounting(side)
            row = await side.scalar(
                select(User).where(User.id == user_id).with_for_update()
            )
            row.merged_into_user_id = canonical_id
            await side.commit()
        return {"id": remnawave_id, "status": "ACTIVE", "usedTrafficBytes": 0}

    monkeypatch.setattr(
        anchored_traffic_reset.remnawave, "reset_user_traffic",
        _reset_then_merged_test,
    )
    assert await anchored_traffic_reset.reset_due_traffic(db, utc(2026, 10, 9, 11)) == 0
    await db.refresh(user)
    assert user.traffic_reset_last_at is None


def test_billing_cycle_uses_backend_reset_not_panel_rolling():
    assert compute_remnawave_fields(_plan("billing_cycle_monthly"))["traffic_limit_strategy"] == "NO_RESET"
    assert compute_remnawave_fields(_plan("global_monthly"))["traffic_limit_strategy"] == "MONTH"


async def test_bot_user_read_exposes_the_next_reset_date(db, make_user):
    from app.api.v1.users_common import bot_user_read

    user = await make_user(
        telegram_id=820000003, current_plan_name="pro", subscription_status="active",
        subscription_expires_at=utc(2026, 12, 31), traffic_reset_anchor_at=utc(2026, 9, 9, 10),
    )
    db.add(_plan("billing_cycle_monthly"))
    await db.commit()

    assert (await bot_user_read(db, user)).traffic_reset_at == traffic_reset.next_reset_at(
        utc(2026, 9, 9, 10), datetime.now(timezone.utc)
    )


async def test_cabinet_profile_and_subscription_expose_nullable_reset_fields(
    client, db, make_user, cabinet_auth, monkeypatch
):
    frozen_now = utc(2026, 11, 13, 12)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return frozen_now if tz is not None else frozen_now.replace(tzinfo=None)

    monkeypatch.setattr(traffic_reset, "datetime", FrozenDateTime)
    user = await make_user(
        telegram_id=820000004,
        subscription_status="active",
        subscription_expires_at=utc(2027, 1, 1),
        current_plan_name="pro",
        traffic_reset_anchor_at=utc(2026, 10, 9, 10),
    )
    db.add(_plan(traffic_reset.BILLING_CYCLE_MONTHLY))
    await db.commit()

    profile = await client.get("/api/me", headers=cabinet_auth(user))
    subscription = await client.get("/api/me/subscription", headers=cabinet_auth(user))

    assert profile.status_code == subscription.status_code == 200
    expected_reset = utc(2026, 12, 9, 10)
    for body in (profile.json(), subscription.json()):
        assert body["traffic_reset_mode"] == traffic_reset.BILLING_CYCLE_MONTHLY
        assert body["traffic_reset_at"] == expected_reset.isoformat().replace("+00:00", "Z")

    user_without_plan = await make_user(telegram_id=820000005)
    empty_profile = await client.get("/api/me", headers=cabinet_auth(user_without_plan))
    empty_subscription = await client.get(
        "/api/me/subscription", headers=cabinet_auth(user_without_plan)
    )
    assert empty_profile.status_code == empty_subscription.status_code == 200
    assert empty_profile.json()["traffic_reset_mode"] is None
    assert empty_profile.json()["traffic_reset_at"] is None
    assert empty_subscription.json()["traffic_reset_mode"] is None
    assert empty_subscription.json()["traffic_reset_at"] is None


def test_anchor_is_set_once_and_can_be_restarted():
    plan = _plan("billing_cycle_monthly")
    user = _user(None)
    traffic_reset.ensure_traffic_reset_anchor(user, plan, utc(2026, 9, 9, 10))
    assert user.traffic_reset_anchor_at == utc(2026, 9, 9, 10)
    traffic_reset.ensure_traffic_reset_anchor(user, plan, utc(2026, 10, 1, 10))
    assert user.traffic_reset_anchor_at == utc(2026, 9, 9, 10)
    traffic_reset.ensure_traffic_reset_anchor(user, plan, utc(2026, 10, 20, 10), restart=True)
    assert user.traffic_reset_anchor_at == utc(2026, 10, 20, 10)
    assert user.traffic_reset_last_at is None
