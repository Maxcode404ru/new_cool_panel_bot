from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models import Payment, Plan, PlanPeriod
from app.services import user_service


def _rw_response(**overrides) -> dict:
    base = {
        "id": 7001,
        "username": "7001",
        "shortUuid": "planless-key",
        "subscriptionUrl": "https://sub.example.com/get/planless-key",
        "status": "ACTIVE",
        "expireAt": "2099-01-01T00:00:00+00:00",
        "trafficLimitBytes": None,
        "userTraffic": {},
    }
    base.update(overrides)
    return base


async def _make_plan_and_period(db) -> tuple[Plan, PlanPeriod]:
    plan = Plan(
        name="standard",
        short_name="standard",
        price=Decimal("300.00"),
        duration_days=30,
        plan_type="periodic",
        name_ru="Standard",
        name_en="Standard",
        traffic_limit_bytes=1024**4,
        device_limit_default=5,
    )
    db.add(plan)
    await db.flush()
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=plan.price)
    db.add(period)
    await db.commit()
    await db.refresh(plan)
    await db.refresh(period)
    return plan, period


@pytest.mark.parametrize("subscription_status", ["active", "expired"])
async def test_first_plan_purchase_replaces_planless_migration_limits(
    db, make_user, monkeypatch, subscription_status
):
    plan, period = await _make_plan_and_period(db)
    now = datetime.now(timezone.utc)
    user = await make_user(
        telegram_id=940100001,
        remnawave_numeric_id=7001,
        subscription_status=subscription_status,
        subscription_expires_at=now + (
            timedelta(days=30) if subscription_status == "active" else -timedelta(days=30)
        ),
        traffic_limit_override_bytes=30 * 1024**3,
        traffic_limit_override_permanent=True,
        device_limit_override=30,
        device_limit_override_permanent=True,
    )

    captured = {}

    async def fake_update_user(**kwargs):
        captured.update(kwargs)
        return _rw_response(
            expireAt=kwargs["expire_at"].isoformat(),
            trafficLimitBytes=kwargs["traffic_limit_bytes"],
            hwidDeviceLimit=kwargs["hwid_device_limit"],
        )

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    payment = Payment(
        user_id=user.id,
        plan_id=plan.id,
        plan_period_id=period.id,
        amount=period.price,
        currency="RUB",
        provider="balance",
        status="pending",
        payment_type="subscription",
        payment_method="balance",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    updated_user = await user_service.complete_subscription_payment(
        db, payment, confirmation_method="balance"
    )

    assert updated_user is not None
    assert updated_user.current_plan_name == plan.name
    assert updated_user.traffic_limit_override_bytes is None
    assert updated_user.traffic_limit_override_permanent is False
    assert updated_user.device_limit_override is None
    assert updated_user.device_limit_override_permanent is False
    assert updated_user.traffic_limit_bytes == plan.traffic_limit_bytes
    assert captured["traffic_limit_bytes"] == plan.traffic_limit_bytes
    assert captured["hwid_device_limit"] == plan.device_limit_default
