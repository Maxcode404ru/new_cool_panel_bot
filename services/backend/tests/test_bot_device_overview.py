from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.api.v1 import users
from app.models import DeviceAlias, Plan
from app.services import remnawave


async def _make_plan(db) -> Plan:
    plan = Plan(
        name="pro", short_name="pro", price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru="Premium", name_en="Premium", device_limit_default=3,
        device_limit_max=5,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    return plan


async def test_bot_device_overview_returns_zero_for_user_without_remnawave_profile(db, make_user):
    await make_user(telegram_id=920100001)

    result = await users.get_user_devices(920100001, db)

    assert result.device_limit == 0
    assert result.device_limit_max is None
    assert result.device_addon_count == 0
    assert result.device_addon_pending_count is None
    assert result.devices == []


async def test_bot_device_overview_returns_effective_limit_addons_aliases_and_devices(
    db, make_user, monkeypatch
):
    plan = await _make_plan(db)
    user = await make_user(
        telegram_id=920100002, remnawave_numeric_id=9202, subscription_status="active",
        current_plan_name=plan.name, device_addon_count=2,
        device_addon_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
        device_addon_pending_count=1,
    )
    db.add(DeviceAlias(user_id=user.id, hwid="hwid-1", alias="Phone"))
    await db.commit()
    requested_ids = []

    async def fake_get_devices(remnawave_id):
        requested_ids.append(remnawave_id)
        return [
            {
                "hwid": "hwid-1", "createdAt": "2026-09-08T10:00:00+00:00",
                "deviceModel": "iPhone", "updatedAt": "2026-09-08T11:00:00+00:00",
            },
            {
                "hwid": "hwid-2", "createdAt": "2026-09-08T10:05:00+00:00",
                "deviceModel": None,
            },
        ]

    monkeypatch.setattr(users.remnawave, "get_user_hwid_devices", fake_get_devices)

    result = await users.get_user_devices(920100002, db)

    assert requested_ids == [9202]
    assert result.device_limit == 5
    assert result.device_limit_max == 5
    assert result.device_addon_count == 2
    assert result.device_addon_pending_count == 1
    assert len(result.devices) == 2
    assert result.devices[0].model == "iPhone"
    assert result.devices[0].alias == "Phone"
    assert result.devices[0].connected_at == datetime(2026, 9, 8, 10, tzinfo=timezone.utc)
    assert result.devices[0].updated_at == datetime(2026, 9, 8, 11, tzinfo=timezone.utc)
    assert result.devices[1].alias is None
    assert result.devices[1].updated_at is None


async def test_bot_device_overview_maps_remnawave_failure_to_safe_502(db, make_user, monkeypatch):
    user = await make_user(telegram_id=920100003, remnawave_numeric_id=9203)

    async def fail_get_devices(_remnawave_id):
        raise remnawave.RemnawaveUnavailable("provider details must not reach the client")

    monkeypatch.setattr(users.remnawave, "get_user_hwid_devices", fail_get_devices)

    with pytest.raises(HTTPException) as exc_info:
        await users.get_user_devices(user.telegram_id, db)

    assert exc_info.value.status_code == 502
    assert exc_info.value.detail == "Remnawave unavailable"


async def test_bot_device_overview_maps_dns_failure_to_retryable_503(db, make_user, monkeypatch):
    user = await make_user(telegram_id=920100004, remnawave_numeric_id=9204)

    async def fail_get_devices(_remnawave_id):
        raise remnawave.RemnawaveUnavailable("DNS is temporarily unavailable", kind="dns")

    monkeypatch.setattr(users.remnawave, "get_user_hwid_devices", fail_get_devices)

    with pytest.raises(HTTPException) as exc_info:
        await users.get_user_devices(user.telegram_id, db)

    assert exc_info.value.status_code == 503
    assert exc_info.value.headers == {"Retry-After": "5"}


async def test_bot_device_overview_returns_404_for_unknown_user(db):
    with pytest.raises(HTTPException) as exc_info:
        await users.get_user_devices(920199999, db)

    assert exc_info.value.status_code == 404
