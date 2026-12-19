from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.models import Payment, Plan, PlanPeriod, User
from app.services import user_service
from tests.test_payment_methods import _make_plan_and_period, _rw_response


def _plan(**overrides) -> Plan:
    base = dict(
        name="pro", short_name="pro", price=Decimal("300.00"), duration_days=30, plan_type="periodic",
        name_ru="Pro", name_en="Pro", device_limit_default=5, device_limit_max=10,
        device_addon_price_per_30_days=Decimal("10.00"),
    )
    base.update(overrides)
    return Plan(**base)


# ─── resolve_renewal_device_addon_target ─────────────────────────────────────

def test_resolve_target_keeps_current_when_no_pending():
    plan = _plan()
    now = datetime.now(timezone.utc)
    user = User(telegram_id=1, device_addon_count=3, device_addon_expires_at=now + timedelta(days=1))
    assert user_service.resolve_renewal_device_addon_target(user, plan) == 3


def test_resolve_target_consumes_pending_decrease():
    plan = _plan()
    now = datetime.now(timezone.utc)
    user = User(
        telegram_id=1, device_addon_count=5, device_addon_expires_at=now + timedelta(days=1),
        device_addon_pending_count=2,
    )
    assert user_service.resolve_renewal_device_addon_target(user, plan) == 2


def test_resolve_target_caps_to_plan_max():
    plan = _plan(device_limit_default=5, device_limit_max=8)
    now = datetime.now(timezone.utc)
    user = User(telegram_id=1, device_addon_count=6, device_addon_expires_at=now + timedelta(days=1))
    assert user_service.resolve_renewal_device_addon_target(user, plan) == 3


def test_resolve_target_expired_addon_is_zero():
    plan = _plan()
    now = datetime.now(timezone.utc)
    user = User(telegram_id=1, device_addon_count=5, device_addon_expires_at=now - timedelta(days=1))
    assert user_service.resolve_renewal_device_addon_target(user, plan) == 0


# ─── End-to-end same-plan renewal ────────────────────────────────────────────

async def test_same_plan_renewal_auto_recharges_addon(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db, price=Decimal("300.00"), duration_days=30)
    plan.device_addon_price_per_30_days = Decimal("10.00")
    plan.device_limit_max = 10
    await db.commit()

    now = datetime.now(timezone.utc)
    user = await make_user(
        telegram_id=910200001, balance=Decimal("1000.00"), current_plan_name=plan.name,
        subscription_status="active", subscription_expires_at=now + timedelta(days=5),
        device_addon_count=2, device_addon_expires_at=now + timedelta(days=5), remnawave_numeric_id=777,
    )

    captured = {}

    async def fake_update_user(**kwargs):
        captured.update(kwargs)
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    quote = await user_service.quote_subscription_purchase(db, user, plan, period, 0)
    assert quote.mode == "renewal"
    assert quote.auto_renew_addon_price == Decimal("20.40")

    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=quote.total,
        currency="RUB", provider="balance", status="pending", payment_type="subscription", payment_method="balance",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    updated_user = await user_service.complete_subscription_payment(db, payment, confirmation_method="balance")

    assert updated_user is not None
    assert updated_user.device_addon_count == 2
    assert updated_user.device_addon_expires_at == updated_user.subscription_expires_at
    assert captured["hwid_device_limit"] == 3 + 2


async def test_same_plan_renewal_caps_addon_to_plan_max(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db, price=Decimal("300.00"), duration_days=30)
    plan.device_addon_price_per_30_days = Decimal("10.00")
    plan.device_limit_default = 5
    plan.device_limit_max = 7
    await db.commit()

    now = datetime.now(timezone.utc)
    user = await make_user(
        telegram_id=910200002, balance=Decimal("1000.00"), current_plan_name=plan.name,
        subscription_status="active", subscription_expires_at=now + timedelta(days=5),
        device_addon_count=5, device_addon_expires_at=now + timedelta(days=5), remnawave_numeric_id=778,
    )

    async def fake_update_user(**kwargs):
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    quote = await user_service.quote_subscription_purchase(db, user, plan, period, 0)
    assert quote.resulting_device_addon_count == 2

    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=quote.total,
        currency="RUB", provider="balance", status="pending", payment_type="subscription", payment_method="balance",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    updated_user = await user_service.complete_subscription_payment(db, payment, confirmation_method="balance")

    assert updated_user.device_addon_count == 2


async def test_pending_decrease_applied_only_at_renewal_not_before(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db, price=Decimal("300.00"), duration_days=30)
    plan.device_addon_price_per_30_days = Decimal("10.00")
    plan.device_limit_max = 10
    await db.commit()

    now = datetime.now(timezone.utc)
    user = await make_user(
        telegram_id=910200003, balance=Decimal("1000.00"), current_plan_name=plan.name,
        subscription_status="active", subscription_expires_at=now + timedelta(days=5),
        device_addon_count=5, device_addon_expires_at=now + timedelta(days=5), remnawave_numeric_id=779,
    )

    success, reason = user_service.schedule_device_addon_decrease(user, 2)
    assert (success, reason) == (True, "ok")
    await db.commit()

    assert user.device_addon_count == 5
    assert user.device_addon_pending_count == 2

    async def fake_update_user(**kwargs):
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    quote = await user_service.quote_subscription_purchase(db, user, plan, period, 0)
    assert quote.resulting_device_addon_count == 2

    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=quote.total,
        currency="RUB", provider="balance", status="pending", payment_type="subscription", payment_method="balance",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    updated_user = await user_service.complete_subscription_payment(db, payment, confirmation_method="balance")

    assert updated_user.device_addon_count == 2
    assert updated_user.device_addon_pending_count is None
