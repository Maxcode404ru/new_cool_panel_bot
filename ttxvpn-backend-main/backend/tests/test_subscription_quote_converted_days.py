from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.api.v1.me_payments import SubscriptionQuoteResponse
from app.models import Payment, Plan, PlanPeriod
from app.services import user_service
from tests.test_payment_methods import _rw_response


async def _make_plan(db, name: str, price: Decimal, duration_days: int) -> tuple[Plan, PlanPeriod]:
    plan = Plan(
        name=name,
        short_name=name,
        price=price,
        duration_days=duration_days,
        plan_type="periodic",
        name_ru=name,
        name_en=name,
        device_limit_default=3,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)

    period = PlanPeriod(plan_id=plan.id, duration_days=duration_days, price=price)
    db.add(period)
    await db.commit()
    await db.refresh(period)
    return plan, period


def _serialize_quote(quote) -> dict:
    return SubscriptionQuoteResponse(
        mode=quote.mode,
        plan_price=quote.plan_price,
        discount_percent=quote.discount_percent,
        discount_amount=Decimal("0"),
        explicit_addon_price=quote.explicit_addon_price,
        auto_renew_addon_price=quote.auto_renew_addon_price,
        switch_addon_surcharge=quote.switch_addon_surcharge,
        total=quote.total,
        converted_days=quote.converted_days,
        resulting_device_addon_count=quote.resulting_device_addon_count,
    ).model_dump()


async def test_quote_returns_zero_converted_days_for_fresh_and_same_plan_renewal(db, make_user):
    plan, period = await _make_plan(db, "pro", Decimal("300.00"), 30)
    fresh_user = await make_user(telegram_id=920000001, subscription_status="inactive")
    active_user = await make_user(
        telegram_id=920000002,
        subscription_status="active",
        current_plan_name=plan.name,
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=12),
    )

    fresh_quote = await user_service.quote_subscription_purchase(db, fresh_user, plan, period, 0)
    renewal_quote = await user_service.quote_subscription_purchase(db, active_user, plan, period, 0)

    assert fresh_quote.mode == "fresh"
    assert fresh_quote.converted_days == 0
    assert renewal_quote.mode == "renewal"
    assert renewal_quote.converted_days == 0

    assert _serialize_quote(fresh_quote)["converted_days"] == 0
    assert _serialize_quote(renewal_quote)["converted_days"] == 0


async def test_switch_to_cheaper_plan_preserves_unused_value_as_exact_days(db, make_user):
    old_plan, _ = await _make_plan(db, "standard", Decimal("300.00"), 30)
    new_plan, new_period = await _make_plan(db, "basic", Decimal("150.00"), 30)
    user = await make_user(
        telegram_id=920000003,
        subscription_status="active",
        current_plan_name=old_plan.name,
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=12, hours=12),
    )

    quote = await user_service.quote_subscription_purchase(db, user, new_plan, new_period, 0)

    assert quote.mode == "switch"
    assert quote.converted_days == 24
    assert isinstance(quote.converted_days, int)
    assert quote.converted_days >= 0


async def test_expensive_switch_uses_selected_period_and_matches_activation(db, make_user, monkeypatch):
    old_plan, _ = await _make_plan(db, "standard", Decimal("300.00"), 30)
    new_plan, _ = await _make_plan(db, "premium", Decimal("300.00"), 30)
    selected_period = PlanPeriod(plan_id=new_plan.id, duration_days=60, price=Decimal("900.00"))
    db.add(selected_period)
    await db.commit()
    await db.refresh(selected_period)

    user = await make_user(
        telegram_id=920000004,
        subscription_status="active",
        current_plan_name=old_plan.name,
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=12, hours=12),
        remnawave_numeric_id=9204,
    )

    quote = await user_service.quote_subscription_purchase(db, user, new_plan, selected_period, 0)
    assert quote.mode == "switch"
    assert quote.converted_days == 8
    assert quote.converted_days == user_service.compute_plan_switch_days(
        old_plan, 12, selected_period.price, selected_period.duration_days
    )
    assert _serialize_quote(quote)["converted_days"] == 8

    captured = {}

    async def fake_update_user(**kwargs):
        captured.update(kwargs)
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    payment = Payment(
        user_id=user.id,
        plan_id=new_plan.id,
        plan_period_id=selected_period.id,
        amount=quote.total,
        currency="RUB",
        provider="balance",
        status="pending",
        payment_type="subscription",
        payment_method="balance",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    activation_started = datetime.now(timezone.utc)
    updated_user = await user_service.complete_subscription_payment(db, payment, confirmation_method="balance")

    assert updated_user is not None
    assert "expire_at" in captured
    activated_duration = captured["expire_at"] - activation_started
    assert abs(activated_duration.total_seconds() - timedelta(days=68).total_seconds()) < 5


async def test_switch_quote_never_serializes_fractional_or_negative_days(db, make_user):
    old_plan, _ = await _make_plan(db, "old", Decimal("333.33"), 31)
    new_plan, new_period = await _make_plan(db, "new", Decimal("999.99"), 47)
    user = await make_user(
        telegram_id=920000005,
        subscription_status="active",
        current_plan_name=old_plan.name,
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=1, seconds=1),
    )

    quote = await user_service.quote_subscription_purchase(db, user, new_plan, new_period, 0)

    assert type(quote.converted_days) is int
    assert quote.converted_days >= 0
