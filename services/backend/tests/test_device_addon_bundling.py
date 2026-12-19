from decimal import Decimal

from sqlalchemy import select

from app.models import Payment, Plan, PlanPeriod
from app.services import user_service
from tests.test_payment_methods import _make_plan_and_period, _rw_response


def _addon_plan(**overrides) -> Plan:
    base = dict(
        name="pro", short_name="pro", price=Decimal("300.00"), duration_days=30, plan_type="periodic",
        name_ru="Pro", name_en="Pro", device_limit_default=3, device_limit_max=10,
        device_addon_price_per_30_days=Decimal("10.00"),
    )
    base.update(overrides)
    return Plan(**base)


# ─── price_bundled_device_addon ──────────────────────────────────────────────

def test_price_bundled_device_addon_zero_quantity_always_succeeds():
    plan = _addon_plan(device_addon_price_per_30_days=None)
    period = PlanPeriod(plan_id=1, duration_days=30, price=Decimal("300.00"))
    price, error = user_service.price_bundled_device_addon(plan, period, 0)
    assert (price, error) == (Decimal("0"), None)


def test_price_bundled_device_addon_full_period_duration():
    plan = _addon_plan()
    period = PlanPeriod(plan_id=1, duration_days=30, price=Decimal("300.00"))
    price, error = user_service.price_bundled_device_addon(plan, period, 2)
    assert error is None
    assert price == Decimal("20.40")


def test_price_bundled_device_addon_unavailable_when_plan_has_no_addon_price():
    plan = _addon_plan(device_addon_price_per_30_days=None)
    period = PlanPeriod(plan_id=1, duration_days=30, price=Decimal("300.00"))
    price, error = user_service.price_bundled_device_addon(plan, period, 1)
    assert (price, error) == (Decimal("0"), "device_addon_unavailable")


def test_price_bundled_device_addon_rejects_exceeding_device_limit_max():
    plan = _addon_plan(device_limit_default=3, device_limit_max=5)
    period = PlanPeriod(plan_id=1, duration_days=30, price=Decimal("300.00"))
    price, error = user_service.price_bundled_device_addon(plan, period, 3)
    assert (price, error) == (Decimal("0"), "device_limit_max_exceeded")


# ─── End-to-end activation via complete_subscription_payment ───────────────

async def test_bundled_addon_activates_atomically_on_first_purchase(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db, price=Decimal("300.00"))
    plan.device_addon_price_per_30_days = Decimal("10.00")
    plan.device_limit_max = 10
    await db.commit()
    user = await make_user(telegram_id=910100001, balance=Decimal("0.00"))

    captured = {}

    async def fake_create_user(**kwargs):
        captured.update(kwargs)
        return _rw_response(expireAt=kwargs["expire_at"].isoformat(), hwidDeviceLimit=kwargs["hwid_device_limit"])

    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)

    addon_price, error = user_service.price_bundled_device_addon(plan, period, 2)
    assert error is None
    assert addon_price == Decimal("20.40")

    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id,
        amount=period.price + addon_price, currency="RUB", provider="balance",
        status="pending", payment_type="subscription", payment_method="balance",
        device_addon_quantity=2,
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    updated_user = await user_service.complete_subscription_payment(db, payment, confirmation_method="balance")

    assert updated_user is not None
    assert updated_user.device_addon_count == 2
    assert updated_user.device_addon_expires_at == updated_user.subscription_expires_at
    assert captured["hwid_device_limit"] == 5


async def test_bundled_addon_quantity_zero_is_unchanged_behavior(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db, price=Decimal("300.00"))
    user = await make_user(telegram_id=910100002, balance=Decimal("0.00"))

    async def fake_create_user(**kwargs):
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)

    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id,
        amount=period.price, currency="RUB", provider="balance",
        status="pending", payment_type="subscription", payment_method="balance",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    updated_user = await user_service.complete_subscription_payment(db, payment, confirmation_method="balance")

    assert updated_user is not None
    assert updated_user.device_addon_count == 0
    assert updated_user.device_addon_expires_at is None


async def test_bundled_addon_via_shortfall_topup_auto_complete(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db, price=Decimal("300.00"))
    plan.device_addon_price_per_30_days = Decimal("10.00")
    plan.device_limit_max = 10
    await db.commit()
    user = await make_user(telegram_id=910100003, balance=Decimal("50.00"))

    async def fake_create_user(**kwargs):
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)

    topup = Payment(
        user_id=user.id, plan_id=None, amount=Decimal("270.40"), currency="RUB", provider="platega",
        status="pending", payment_type="balance", payment_method="sbp",
        pending_purchase_plan_id=plan.id, pending_purchase_period_id=period.id,
        pending_purchase_device_addon_quantity=2,
    )
    db.add(topup)
    await db.commit()
    await db.refresh(topup)

    updated_user = await user_service.complete_balance_payment(db, topup, confirmation_method="manual_check")

    assert updated_user is not None
    assert updated_user.device_addon_count == 2
    assert updated_user.balance == Decimal("0.00")

    sub_payment_result = await db.execute(
        select(Payment).where(Payment.user_id == user.id, Payment.payment_type == "subscription")
    )
    sub_payments = sub_payment_result.scalars().all()
    assert len(sub_payments) == 1
    assert sub_payments[0].amount == Decimal("320.40")
    assert sub_payments[0].device_addon_quantity == 2
