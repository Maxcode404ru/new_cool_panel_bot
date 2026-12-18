from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select, text

from app.api.v1 import me_subscription as me
from app.config import settings
from app.models import AutopayAttempt, Payment, Plan, PlanPeriod, Privilege
from app.services import autopay, renewal_period, user_service

_RW = {
    "id": 555, "username": "twx_test", "shortUuid": "abc", "subscriptionUrl": "https://x/get/abc",
    "status": "ACTIVE", "expireAt": "2099-01-01T00:00:00+00:00", "trafficLimitBytes": None, "userTraffic": {},
}


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    async def _quiet(*args, **kwargs):
        return False

    async def _update_user(**kwargs):
        return {
            **_RW,
            "expireAt": kwargs["expire_at"].isoformat(),
            "status": kwargs.get("status", "ACTIVE"),
            "hwidDeviceLimit": kwargs.get("hwid_device_limit"),
            "activeInternalSquads": kwargs.get("active_internal_squads", []),
            "trafficLimitBytes": kwargs.get("traffic_limit_bytes"),
            "trafficLimitStrategy": kwargs.get("traffic_limit_strategy"),
            "tag": kwargs.get("tag"),
        }

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _quiet)
    monkeypatch.setattr("app.services.notify._send", _quiet)
    monkeypatch.setattr("app.services.remnawave.update_user", _update_user)


def _session(user) -> dict:
    return {"user_id": user.id, "telegram_id": user.telegram_id, "permissions": []}


def _in_days(days: float) -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=days)


async def _plan(db, name: str, *durations: tuple[int, str], plan_type: str = "periodic") -> tuple[Plan, dict]:
    plan = Plan(
        name=name, short_name=name, price=Decimal("100.00"), duration_days=30, plan_type=plan_type,
        name_ru=name, name_en=name, device_limit_default=3,
    )
    db.add(plan)
    await db.flush()
    periods = {}
    for days, price in durations:
        period = PlanPeriod(plan_id=plan.id, duration_days=days, price=Decimal(price))
        db.add(period)
        periods[days] = period
    await db.commit()
    return plan, periods


def _periods(*durations: int) -> list[PlanPeriod]:
    return [PlanPeriod(id=index, plan_id=1, duration_days=days, price=Decimal(days)) for index, days in enumerate(durations, 1)]


@pytest.mark.parametrize(
    ("remaining", "expected"),
    [(300, 360), (100, 180), (20, 30), (0, 30), (90, 90), (90.5, 180), (400, 360)],
)
def test_period_for_remaining_days_takes_the_shortest_covering_period(remaining, expected):
    period = renewal_period.period_for_remaining_days(_periods(360, 30, 180, 90), remaining)
    assert period.duration_days == expected


def test_period_for_remaining_days_without_periods_is_none():
    assert renewal_period.period_for_remaining_days([], 10) is None


async def test_admin_granted_single_period_plan_gets_a_renewal_price(db, make_user):
    plan, periods = await _plan(db, "year", (360, "1990.00"))
    user = await make_user(
        telegram_id=950100001, subscription_status="active", subscription_expires_at=_in_days(10),
        current_plan_name=plan.name, current_plan_period_id=None,
    )

    result = await me.get_me_subscription(session=_session(user), db=db)

    quote = await user_service.quote_subscription_purchase(db, user, plan, periods[360], 0)
    assert result.renewal_price == str(quote.total) == "1990.00"
    assert result.renewal_plan_price == str(quote.plan_price)
    assert result.renewal_device_addon_price == str(quote.auto_renew_addon_price)
    assert result.renewal_duration_days == 360


async def test_multi_period_plan_without_stored_or_paid_period_uses_days_left(db, make_user):
    plan, periods = await _plan(db, "multi", (30, "100.00"), (180, "500.00"), (360, "900.00"))
    user = await make_user(
        telegram_id=950100002, subscription_status="active", subscription_expires_at=_in_days(100),
        current_plan_name=plan.name, current_plan_period_id=None,
    )

    result = await me.get_me_subscription(session=_session(user), db=db)

    assert (result.renewal_price, result.renewal_duration_days) == ("500.00", 180)


async def test_paid_period_wins_over_days_left_and_a_foreign_stored_period(db, make_user):
    plan, periods = await _plan(db, "paid", (30, "100.00"), (360, "900.00"))
    other, other_periods = await _plan(db, "other", (90, "250.00"))
    user = await make_user(
        telegram_id=950100003, subscription_status="active", subscription_expires_at=_in_days(300),
        current_plan_name=plan.name, current_plan_period_id=other_periods[90].id,
    )
    db.add(Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=periods[30].id, amount=Decimal("100.00"),
        currency="RUB", provider="balance", status="completed", payment_type="subscription",
        payment_method="balance", completed_at=_in_days(-1),
    ))
    await db.commit()

    result = await me.get_me_subscription(session=_session(user), db=db)

    assert (result.renewal_price, result.renewal_duration_days) == ("100.00", 30)


async def test_stored_period_of_the_current_plan_wins(db, make_user):
    plan, periods = await _plan(db, "stored", (30, "100.00"), (360, "900.00"))
    user = await make_user(
        telegram_id=950100004, subscription_status="active", subscription_expires_at=_in_days(5),
        current_plan_name=plan.name, current_plan_period_id=periods[360].id,
    )

    result = await me.get_me_subscription(session=_session(user), db=db)

    assert result.current_plan_period_id == periods[360].id
    assert (result.renewal_price, result.renewal_duration_days) == ("900.00", 360)


async def test_archived_plan_renewal_stops_after_30_days(db, make_user):
    plan, _ = await _plan(db, "legacy", (30, "100.00"))
    plan.is_archived = True
    await db.commit()
    within_grace = await make_user(
        telegram_id=950100040, subscription_status="expired",
        subscription_expires_at=_in_days(-29), current_plan_name=plan.name,
    )
    past_grace = await make_user(
        telegram_id=950100041, subscription_status="expired",
        subscription_expires_at=_in_days(-31), current_plan_name=plan.name,
    )

    within = await me.get_me_subscription(session=_session(within_grace), db=db)
    past = await me.get_me_subscription(session=_session(past_grace), db=db)

    assert within.renewal_price == "100.00"
    assert past.renewal_price is None
    assert past.renewal_duration_days is None


async def test_archived_plan_renewal_stops_at_exact_30_day_boundary(db, make_user):
    plan, _ = await _plan(db, "legacy-exact", (30, "100.00"))
    plan.is_archived = True
    await db.commit()
    user = await make_user(
        telegram_id=950100042,
        subscription_status="expired",
        subscription_expires_at=datetime.now(timezone.utc) - timedelta(days=30),
        current_plan_name=plan.name,
    )

    result = await me.get_me_subscription(session=_session(user), db=db)

    assert result.renewal_price is None
    assert result.renewal_duration_days is None


async def test_privilege_restricted_plan_hides_renewal_price_without_privilege(db, make_user):
    plan, _ = await _plan(db, "vip-legacy", (30, "100.00"))
    vip = Privilege(name="Renewal VIP", is_default=False)
    basic = Privilege(name="Renewal Basic", is_default=False)
    db.add_all([vip, basic])
    await db.commit()
    await db.refresh(vip)
    await db.refresh(basic)
    plan.privilege_ids = [vip.id]
    await db.commit()
    user = await make_user(
        telegram_id=950100043,
        privilege_id=basic.id,
        subscription_status="active",
        subscription_expires_at=_in_days(5),
        current_plan_name=plan.name,
    )

    result = await me.get_me_subscription(session=_session(user), db=db)

    assert result.renewal_price is None
    assert result.renewal_duration_days is None


async def test_non_periodic_plan_has_no_renewal_price(db, make_user):
    plan, _ = await _plan(db, "lifetime", (30, "100.00"), plan_type="lifetime")
    user = await make_user(
        telegram_id=950100005, subscription_status="active", subscription_expires_at=_in_days(5),
        current_plan_name=plan.name,
    )

    result = await me.get_me_subscription(session=_session(user), db=db)

    assert result.renewal_price is None and result.renewal_duration_days is None


async def test_paid_purchase_stores_its_period(db, make_user):
    plan, periods = await _plan(db, "buy", (30, "100.00"), (360, "900.00"))
    user = await make_user(
        telegram_id=950100006, balance=Decimal("0"), remnawave_numeric_id=555,
        current_plan_name=plan.name, current_plan_period_id=periods[30].id,
        subscription_status="active", subscription_expires_at=_in_days(5),
    )
    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=periods[360].id, amount=Decimal("900.00"),
        currency="RUB", provider="balance", status="pending", payment_type="subscription", payment_method="balance",
    )
    db.add(payment)
    await db.commit()

    updated = await user_service.complete_subscription_payment(db, payment, confirmation_method="balance")

    assert updated.current_plan_period_id == periods[360].id


async def test_admin_create_stores_the_chosen_period(db, client, make_user, cabinet_auth, monkeypatch):
    plan, periods = await _plan(db, "grant", (30, "100.00"), (360, "900.00"))
    admin = await make_user(telegram_id=950100010)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    user = await make_user(telegram_id=950100011, remnawave_numeric_id=555)

    response = await client.post(
        f"/api/admin/users/{user.id}/subscription/create",
        json={"plan_id": plan.id, "period_id": periods[30].id}, headers=cabinet_auth(admin),
    )
    assert response.status_code == 200, response.text

    await db.refresh(user)
    assert user.current_plan_period_id == periods[30].id
    cabinet = await client.get("/api/me/subscription", headers=cabinet_auth(user))
    assert cabinet.json()["current_plan_period_id"] == periods[30].id
    assert cabinet.json()["renewal_price"] == "100.00"


async def test_plan_change_keeps_or_resolves_the_period(db, make_user):
    first, first_periods = await _plan(db, "first", (30, "100.00"), (360, "900.00"))
    second, second_periods = await _plan(db, "second", (30, "150.00"), (180, "700.00"), (360, "1200.00"))
    user = await make_user(
        telegram_id=950100012, remnawave_numeric_id=555, subscription_status="active",
        subscription_expires_at=_in_days(100), current_plan_name=first.name,
        current_plan_period_id=first_periods[30].id,
    )

    await user_service.change_user_plan(db, user, second)
    assert user.current_plan_period_id == second_periods[180].id

    user.current_plan_period_id = second_periods[30].id
    await db.commit()
    await user_service.change_user_plan(db, user, second)
    assert user.current_plan_period_id == second_periods[30].id


async def test_tick_stores_missing_periods_and_drops_foreign_ones(db, make_user):
    plan, periods = await _plan(db, "tick", (30, "100.00"), (180, "500.00"), (360, "900.00"))
    other, other_periods = await _plan(db, "tick-other", (90, "250.00"))
    lifetime, _ = await _plan(db, "tick-lifetime", (30, "100.00"), plan_type="lifetime")
    missing = await make_user(
        telegram_id=950100020, subscription_status="active", subscription_expires_at=_in_days(300),
        current_plan_name=plan.name, current_plan_period_id=None,
    )
    foreign = await make_user(
        telegram_id=950100021, subscription_status="active", subscription_expires_at=_in_days(20),
        current_plan_name=plan.name, current_plan_period_id=other_periods[90].id,
    )
    stale_lifetime = await make_user(
        telegram_id=950100022, subscription_status="active", subscription_expires_at=_in_days(20),
        current_plan_name=lifetime.name, current_plan_period_id=other_periods[90].id,
    )
    expired = await make_user(
        telegram_id=950100023, subscription_status="expired", subscription_expires_at=_in_days(-5),
        current_plan_name=plan.name, current_plan_period_id=None,
    )

    assert await renewal_period.assign_missing_renewal_periods(db) == 3

    for user in (missing, foreign, stale_lifetime, expired):
        await db.refresh(user)
    assert missing.current_plan_period_id == periods[360].id
    assert foreign.current_plan_period_id == periods[30].id
    assert stale_lifetime.current_plan_period_id is None
    assert expired.current_plan_period_id is None
    assert await renewal_period.assign_missing_renewal_periods(db) == 0


async def test_assign_missing_periods_pages_and_preserves_duplicate_name_rules(db, make_user, monkeypatch):
    await db.execute(text("DROP INDEX uq_plans_name"))
    try:
        plan, periods = await _plan(db, "duplicate-name", (30, "100.00"), (180, "500.00"))
        duplicate, duplicate_periods = await _plan(db, "duplicate-name", (90, "250.00"))
        paid_user = await make_user(
            telegram_id=950100024, subscription_status="active", subscription_expires_at=_in_days(100),
            current_plan_name=plan.name, current_plan_period_id=None,
        )
        fallback_user = await make_user(
            telegram_id=950100025, subscription_status="active", subscription_expires_at=_in_days(100),
            current_plan_name=plan.name, current_plan_period_id=None,
        )
        stored_duplicate_user = await make_user(
            telegram_id=950100026, subscription_status="active", subscription_expires_at=_in_days(100),
            current_plan_name=plan.name, current_plan_period_id=duplicate_periods[90].id,
        )
        now = datetime.now(timezone.utc)
        db.add_all([
            Payment(
                user_id=paid_user.id, plan_id=plan.id, plan_period_id=periods[30].id,
                amount=Decimal("100.00"), currency="RUB", provider="balance", status="completed",
                payment_type="subscription", payment_method="balance", completed_at=now - timedelta(days=2),
            ),
            Payment(
                user_id=paid_user.id, plan_id=duplicate.id, plan_period_id=duplicate_periods[90].id,
                amount=Decimal("250.00"), currency="RUB", provider="balance", status="completed",
                payment_type="subscription", payment_method="balance", completed_at=now - timedelta(days=1),
            ),
        ])
        await db.commit()
        monkeypatch.setattr(renewal_period, "_RENEWAL_PERIOD_BATCH_SIZE", 1)

        assert await renewal_period.assign_missing_renewal_periods(db) == 2

        await db.refresh(paid_user)
        await db.refresh(fallback_user)
        await db.refresh(stored_duplicate_user)
        assert paid_user.current_plan_period_id == periods[30].id
        assert fallback_user.current_plan_period_id == periods[180].id
        assert stored_duplicate_user.current_plan_period_id == duplicate_periods[90].id
    finally:
        await db.rollback()
        await db.execute(text(
            "UPDATE plans SET name = name || '-spare-' || id::text "
            "WHERE name = 'duplicate-name' "
            "AND id <> (SELECT min(id) FROM plans WHERE name = 'duplicate-name')"
        ))
        await db.execute(text("CREATE UNIQUE INDEX uq_plans_name ON plans (name)"))
        await db.commit()


async def test_autopay_charges_a_single_period_plan_without_a_stored_period(db, make_user):
    plan, periods = await _plan(db, "auto", (360, "900.00"))
    user = await make_user(
        telegram_id=950100030, subscription_status="active", subscription_expires_at=_in_days(1),
        current_plan_name=plan.name, current_plan_period_id=None, autopay_enabled=True,
        balance=Decimal("1000.00"), remnawave_numeric_id=555,
    )

    await autopay.run_tick(db)

    await db.refresh(user)
    attempts = (await db.scalars(select(AutopayAttempt).where(AutopayAttempt.user_id == user.id))).all()
    assert [attempt.status for attempt in attempts if attempt.status != "cancelled"] == ["succeeded"]
    payment = await db.scalar(select(Payment).where(Payment.user_id == user.id))
    assert (payment.plan_period_id, payment.amount, payment.status) == (periods[360].id, Decimal("900.00"), "completed")
    assert user.balance == Decimal("100.00")
    assert user.current_plan_period_id == periods[360].id
