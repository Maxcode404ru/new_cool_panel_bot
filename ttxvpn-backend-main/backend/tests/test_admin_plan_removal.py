from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.config import settings
from app.models import Payment, Plan, PlanPeriod, RemnawaveSquad
from app.services import remnawave, user_service
from app.services.user import subscriptions

SQUAD_UUID = "5b0f9d6e-2c77-4d0a-9b8f-7c1c1f2a9e01"


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    async def _quiet(*args, **kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _quiet)
    monkeypatch.setattr("app.services.notify._send", _quiet)


async def _plan(db) -> tuple[Plan, PlanPeriod]:
    plan = Plan(
        name="removal-plan", short_name="R", price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru="Тариф", name_en="Plan", device_limit_default=3,
        squad_ids=[SQUAD_UUID],
    )
    db.add(plan)
    await db.flush()
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal("299.00"))
    db.add(period)
    await db.commit()
    return plan, period


async def _subscribed_user(db, make_user, plan: Plan):
    return await make_user(
        telegram_id=905001,
        current_plan_name=plan.name,
        subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
        remnawave_numeric_id=77,
        device_addon_count=2,
        device_addon_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
    )


def _capture_update(monkeypatch):
    calls = []

    async def _update_user(**kwargs):
        calls.append(kwargs)
        return {
            "id": kwargs["remnawave_id"], "status": "ACTIVE",
            "expireAt": kwargs["expire_at"].isoformat(), "activeInternalSquads": [],
        }

    monkeypatch.setattr(remnawave, "update_user", _update_user)
    return calls


async def test_admin_plan_removal_clears_squads_and_shows_no_plan(
    db, client, make_user, cabinet_auth, monkeypatch
):
    plan, _ = await _plan(db)
    db.add(RemnawaveSquad(uuid=SQUAD_UUID, name="Shared"))
    await db.commit()
    admin = await make_user(telegram_id=905000)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    user = await _subscribed_user(db, make_user, plan)
    calls = _capture_update(monkeypatch)

    async def _no_devices(*args, **kwargs):
        return []

    monkeypatch.setattr(remnawave, "get_user_hwid_devices", _no_devices)
    before = datetime.now(timezone.utc)

    response = await client.post(
        f"/api/admin/users/{user.id}/subscription/disable", headers=cabinet_auth(admin)
    )

    assert response.status_code == 200, response.text
    card = response.json()
    assert card["current_plan_name"] is None
    assert card["subscription_status"] == "inactive"
    assert len(calls) == 1
    assert calls[0]["remnawave_id"] == 77
    assert calls[0]["active_internal_squads"] == []
    sentinel = calls[0]["expire_at"]
    assert before + timedelta(seconds=55) <= sentinel <= datetime.now(timezone.utc) + timedelta(seconds=65)

    await db.refresh(user)
    await db.refresh(plan)
    assert user.remnawave_numeric_id == 77
    assert user.subscription_state_locked is True
    assert user.device_addon_count == 0 and user.device_addon_expires_at is None
    assert plan.squad_ids == [SQUAD_UUID]
    assert await db.get(RemnawaveSquad, SQUAD_UUID) is not None


async def test_remnawave_pull_keeps_removed_plan_state(db, make_user, monkeypatch):
    plan, _ = await _plan(db)
    user = await _subscribed_user(db, make_user, plan)
    _capture_update(monkeypatch)
    await subscriptions.remove_user_plan(db, user)

    user_service._apply_remnawave_data(user, {
        "status": "ACTIVE",
        "expireAt": (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat(),
    })

    assert user.subscription_status == "inactive"
    assert user.subscription_expires_at is None


async def test_purchase_after_plan_removal_starts_from_purchase_time(db, make_user, monkeypatch):
    plan, period = await _plan(db)
    user = await _subscribed_user(db, make_user, plan)
    _capture_update(monkeypatch)
    user = await subscriptions.remove_user_plan(db, user)

    quote = await user_service.quote_subscription_purchase(db, user, plan, period, 0)
    assert quote.mode == "fresh"

    provisioned = {}

    async def _provision(db, user, expire_at, **kwargs):
        provisioned["expire_at"] = expire_at
        provisioned["clear"] = kwargs.get("clear_non_permanent_overrides")
        return user

    monkeypatch.setattr(subscriptions, "provision_remnawave", _provision)
    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=Decimal("299.00"),
        currency="RUB", provider="platega", payment_type="subscription", status="pending",
    )
    db.add(payment)
    await db.commit()
    started = datetime.now(timezone.utc)

    await subscriptions.complete_subscription_payment(db, payment, "webhook")

    expected = started + timedelta(days=30)
    assert expected - timedelta(seconds=5) <= provisioned["expire_at"] <= expected + timedelta(seconds=5)
    assert provisioned["clear"] is True


async def test_plan_removal_without_panel_profile_updates_local_state(db, make_user, monkeypatch):
    plan, _ = await _plan(db)
    user = await _subscribed_user(db, make_user, plan)

    async def _missing(**kwargs):
        raise remnawave.RemnawaveNotFound("gone")

    monkeypatch.setattr(remnawave, "update_user", _missing)

    user = await subscriptions.remove_user_plan(db, user)

    assert user.current_plan_name is None
    assert user.subscription_status == "inactive"


async def test_plan_removal_reports_unavailable_panel(db, client, make_user, cabinet_auth, monkeypatch):
    plan, _ = await _plan(db)
    admin = await make_user(telegram_id=905000)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    user = await _subscribed_user(db, make_user, plan)

    async def _down(**kwargs):
        raise remnawave.RemnawaveUnavailable("down")

    monkeypatch.setattr(remnawave, "update_user", _down)

    response = await client.post(
        f"/api/admin/users/{user.id}/subscription/disable", headers=cabinet_auth(admin)
    )

    assert response.status_code == 502
    await db.refresh(user)
    assert user.current_plan_name == plan.name
