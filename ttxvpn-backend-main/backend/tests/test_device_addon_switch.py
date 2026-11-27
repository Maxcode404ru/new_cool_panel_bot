from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import Payment, Plan, PlanPeriod, User
from app.services import user_service
from tests.test_payment_methods import _rw_response


async def _make_plan(db, name, price, addon_price, device_limit_default, device_limit_max) -> tuple[Plan, PlanPeriod]:
    plan = Plan(
        name=name, short_name=name, price=price, duration_days=30, plan_type="periodic",
        name_ru=name, name_en=name, device_limit_default=device_limit_default,
        device_limit_max=device_limit_max, device_addon_price_per_30_days=addon_price,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=price)
    db.add(period)
    await db.commit()
    await db.refresh(period)
    return plan, period


@pytest.mark.parametrize("carried,requested,error", (
    (0, 5, None),
    (4, 1, None),
    (5, 1, "device_limit_max_exceeded"),
    (15, 1, "device_limit_max_exceeded"),
    (15, 0, None),
))
async def test_switch_new_addons_respect_cap_and_preserve_paid_carryover(
    db, make_user, carried, requested, error,
):
    old, _ = await _make_plan(db, "premium", Decimal("299.00"), Decimal("30.00"), 5, 30)
    target, period = await _make_plan(db, "standard", Decimal("149.00"), Decimal("10.00"), 5, 10)
    expiry = datetime.now(timezone.utc) + timedelta(days=20)
    user = await make_user(
        current_plan_name=old.name, subscription_status="active", subscription_expires_at=expiry,
        device_addon_count=carried, device_addon_expires_at=expiry,
    )
    quote = await user_service.quote_subscription_purchase(db, user, target, period, requested)
    assert quote.mode == "switch"
    assert quote.error_code == error
    assert quote.resulting_device_addon_count == carried + requested


async def test_switch_with_uncapped_target_allows_new_addons(db, make_user):
    old, _ = await _make_plan(db, "premium", Decimal("299.00"), Decimal("30.00"), 5, 30)
    target, period = await _make_plan(db, "uncapped", Decimal("149.00"), Decimal("10.00"), 5, None)
    expiry = datetime.now(timezone.utc) + timedelta(days=20)
    user = await make_user(
        current_plan_name=old.name, subscription_status="active", subscription_expires_at=expiry,
        device_addon_count=15, device_addon_expires_at=expiry,
    )
    quote = await user_service.quote_subscription_purchase(db, user, target, period, 1)
    assert quote.error_code is None
    assert quote.resulting_device_addon_count == 16


async def test_cabinet_rejects_over_cap_switch_before_balance_debit(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    monkeypatch.setattr("app.services.user.checkout.require_remnawave_online", lambda: None)
    old, _ = await _make_plan(db, "premium", Decimal("299.00"), Decimal("30.00"), 5, 30)
    target, period = await _make_plan(db, "standard", Decimal("149.00"), Decimal("10.00"), 5, 10)
    expiry = datetime.now(timezone.utc) + timedelta(days=20)
    user = await make_user(
        balance=Decimal("1000.00"), current_plan_name=old.name, subscription_status="active",
        subscription_expires_at=expiry, device_addon_count=15, device_addon_expires_at=expiry,
    )
    response = await client.post(
        "/api/me/subscription/purchase/balance", headers=cabinet_auth(user),
        json={"plan_id": target.id, "period_id": period.id, "device_addon_quantity": 1},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "device_limit_max_exceeded"
    await db.refresh(user)
    assert user.balance == Decimal("1000.00")
    assert user.device_addon_count == 15
    assert (await db.execute(select(Payment).where(Payment.user_id == user.id))).scalars().all() == []


async def test_switch_upgrade_charges_surcharge_and_carries_count_uncapped(db, make_user, monkeypatch):
    standard, standard_period = await _make_plan(db, "standard", Decimal("149.00"), Decimal("10.00"), 5, 10)
    premium, premium_period = await _make_plan(db, "premium", Decimal("299.00"), Decimal("30.00"), 5, 30)

    now = datetime.now(timezone.utc)
    user = await make_user(
        telegram_id=910300001, balance=Decimal("10000.00"), current_plan_name=standard.name,
        subscription_status="active", subscription_expires_at=now + timedelta(days=30),
        device_addon_count=10, device_addon_expires_at=now + timedelta(days=30), remnawave_numeric_id=881,
    )

    captured = {}

    async def fake_update_user(**kwargs):
        captured.update(kwargs)
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    quote = await user_service.quote_subscription_purchase(db, user, premium, premium_period, 0)
    assert quote.mode == "switch"
    assert quote.switch_addon_surcharge == Decimal("201.00")
    assert quote.resulting_device_addon_count == 10

    payment = Payment(
        user_id=user.id, plan_id=premium.id, plan_period_id=premium_period.id, amount=quote.total,
        currency="RUB", provider="balance", status="pending", payment_type="subscription", payment_method="balance",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    updated_user = await user_service.complete_subscription_payment(db, payment, confirmation_method="balance")

    assert updated_user.device_addon_count == 10
    assert captured["hwid_device_limit"] == 5 + 10


async def test_switch_downgrade_carries_count_uncapped_until_next_renewal(db, make_user, monkeypatch):
    standard, standard_period = await _make_plan(db, "standard", Decimal("149.00"), Decimal("10.00"), 5, 10)
    premium, premium_period = await _make_plan(db, "premium", Decimal("299.00"), Decimal("30.00"), 5, 30)

    now = datetime.now(timezone.utc)
    user = await make_user(
        telegram_id=910300002, balance=Decimal("10000.00"), current_plan_name=premium.name,
        subscription_status="active", subscription_expires_at=now + timedelta(days=20),
        device_addon_count=15, device_addon_expires_at=now + timedelta(days=20), remnawave_numeric_id=882,
    )

    captured = {}

    async def fake_update_user(**kwargs):
        captured.update(kwargs)
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    quote = await user_service.quote_subscription_purchase(db, user, standard, standard_period, 0)
    assert quote.mode == "switch"
    assert quote.switch_addon_surcharge == Decimal("0")
    assert quote.resulting_device_addon_count == 15

    payment = Payment(
        user_id=user.id, plan_id=standard.id, plan_period_id=standard_period.id, amount=quote.total,
        currency="RUB", provider="balance", status="pending", payment_type="subscription", payment_method="balance",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    updated_user = await user_service.complete_subscription_payment(db, payment, confirmation_method="balance")

    assert updated_user.device_addon_count == 15
    assert captured["hwid_device_limit"] == 5 + 15

    captured.clear()
    renewal_quote = await user_service.quote_subscription_purchase(db, updated_user, standard, standard_period, 0)
    assert renewal_quote.mode == "renewal"
    assert renewal_quote.resulting_device_addon_count == 5

    renewal_payment = Payment(
        user_id=updated_user.id, plan_id=standard.id, plan_period_id=standard_period.id,
        amount=renewal_quote.total, currency="RUB", provider="balance", status="pending",
        payment_type="subscription", payment_method="balance",
    )
    db.add(renewal_payment)
    await db.commit()
    await db.refresh(renewal_payment)

    final_user = await user_service.complete_subscription_payment(db, renewal_payment, confirmation_method="balance")

    assert final_user.device_addon_count == 5
    assert captured["hwid_device_limit"] == 5 + 5
