from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import DeviceAlias, RemnawaveUserDevice
from app.services import remnawave
from app.tasks import inactive_device_cleanup


_NOW = datetime(2026, 10, 27, 12, 0, tzinfo=timezone.utc)


def _active_user_values(now, *, remnawave_numeric_id, **overrides):
    values = {
        "remnawave_numeric_id": remnawave_numeric_id,
        "subscription_status": "active",
        "subscription_expires_at": now + timedelta(days=15),
        "current_plan_name": "pro",
        "is_banned": False,
        "merged_into_user_id": None,
    }
    values.update(overrides)
    return values


def _device(hwid, updated_at, *, created_at=None):
    device = {"hwid": hwid}
    if updated_at is not ...:
        device["updatedAt"] = updated_at
    if created_at is not None:
        device["createdAt"] = created_at
    return device


async def _add_local_device(db, user, hwid, updated_at):
    db.add_all(
        [
            DeviceAlias(user_id=user.id, hwid=hwid, alias=f"Alias {hwid}"),
            RemnawaveUserDevice(
                remnawave_user_id=user.remnawave_numeric_id,
                hwid=hwid,
                created_at=updated_at - timedelta(days=1),
                updated_at=updated_at,
            ),
        ]
    )
    await db.commit()


async def _has_local_device(db, user, hwid, *, remnawave_id=None):
    alias_id = await db.scalar(
        select(DeviceAlias.id).where(DeviceAlias.user_id == user.id, DeviceAlias.hwid == hwid)
    )
    device_id = await db.scalar(
        select(RemnawaveUserDevice.id).where(
            RemnawaveUserDevice.remnawave_user_id
            == (remnawave_id if remnawave_id is not None else user.remnawave_numeric_id),
            RemnawaveUserDevice.hwid == hwid,
        )
    )
    return alias_id is not None, device_id is not None


async def test_cleanup_deletes_only_strictly_old_aware_remnawave_timestamps(
    db, make_user, monkeypatch
):
    user = await make_user(
        telegram_id=810300001,
        **_active_user_values(_NOW, remnawave_numeric_id=93001),
    )
    cutoff = _NOW - timedelta(days=30)
    devices = [
        _device("older", (cutoff - timedelta(microseconds=1)).isoformat()),
        _device("exactly-30-days", cutoff.isoformat()),
        _device("recent", (cutoff + timedelta(microseconds=1)).isoformat()),
        _device("missing", ..., created_at=(_NOW - timedelta(days=90)).isoformat()),
        _device("null", None, created_at=(_NOW - timedelta(days=90)).isoformat()),
        _device("malformed", "not-a-timestamp", created_at=(_NOW - timedelta(days=90)).isoformat()),
        _device("naive", (_NOW - timedelta(days=31)).replace(tzinfo=None).isoformat()),
        _device("future", (_NOW + timedelta(days=1)).isoformat()),
    ]
    get_calls = []
    delete_calls = []

    async def get_devices(remnawave_id, *, fresh=False):
        assert not db.in_transaction()
        assert fresh is True
        get_calls.append(remnawave_id)
        return devices

    async def delete_device(remnawave_id, hwid):
        assert not db.in_transaction()
        delete_calls.append((remnawave_id, hwid))

    monkeypatch.setattr(remnawave, "get_user_hwid_devices", get_devices)
    monkeypatch.setattr(remnawave, "delete_user_hwid_device", delete_device)

    removed = await inactive_device_cleanup.remove_inactive_devices(db, _NOW)

    assert removed == 1
    assert get_calls == [93001, 93001]
    assert delete_calls == [(93001, "older")]
    assert user.subscription_status == "active"


async def test_cleanup_does_not_fetch_inactive_or_ineligible_users(db, make_user, monkeypatch):
    target = await make_user(
        telegram_id=810300010,
        **_active_user_values(_NOW, remnawave_numeric_id=93100),
    )
    merge_target = await make_user(telegram_id=810300011)
    users = [
        target,
        await make_user(
            telegram_id=810300012,
            **_active_user_values(_NOW, remnawave_numeric_id=93101, subscription_status="inactive"),
        ),
        await make_user(
            telegram_id=810300013,
            **_active_user_values(_NOW, remnawave_numeric_id=93102, subscription_status="expired"),
        ),
        await make_user(
            telegram_id=810300014,
            **_active_user_values(_NOW, remnawave_numeric_id=93103, current_plan_name=None),
        ),
        await make_user(
            telegram_id=810300015,
            **_active_user_values(_NOW, remnawave_numeric_id=93104, subscription_expires_at=None),
        ),
        await make_user(
            telegram_id=810300016,
            **_active_user_values(
                _NOW,
                remnawave_numeric_id=93105,
                subscription_expires_at=_NOW - timedelta(seconds=1),
            ),
        ),
        await make_user(
            telegram_id=810300017,
            **_active_user_values(_NOW, remnawave_numeric_id=93106, is_banned=True),
        ),
        await make_user(
            telegram_id=810300018,
            **_active_user_values(
                _NOW,
                remnawave_numeric_id=93107,
                merged_into_user_id=merge_target.id,
            ),
        ),
        await make_user(
            telegram_id=810300019,
            **_active_user_values(_NOW, remnawave_numeric_id=None),
        ),
    ]
    fetched = []

    async def get_devices(remnawave_id, *, fresh=False):
        assert not db.in_transaction()
        assert fresh is True
        fetched.append(remnawave_id)
        return []

    monkeypatch.setattr(remnawave, "get_user_hwid_devices", get_devices)

    assert await inactive_device_cleanup.remove_inactive_devices(db, _NOW) == 0
    assert fetched == [target.remnawave_numeric_id]
    assert len(users) == 9


async def test_cleanup_forgets_local_device_and_is_repeat_safe_without_changing_entitlements(
    db, make_user, monkeypatch
):
    user = await make_user(
        telegram_id=810300020,
        balance=Decimal("125.50"),
        device_addon_count=2,
        device_addon_expires_at=_NOW + timedelta(days=10),
        **_active_user_values(_NOW, remnawave_numeric_id=93200),
    )
    stale_at = _NOW - timedelta(days=31)
    await _add_local_device(db, user, "stale-device", stale_at)
    device_state = [_device("stale-device", stale_at.isoformat())]
    fetched = []
    deleted = []

    async def get_devices(remnawave_id, *, fresh=False):
        assert not db.in_transaction()
        assert fresh is True
        fetched.append(remnawave_id)
        return list(device_state)

    async def delete_device(remnawave_id, hwid):
        assert not db.in_transaction()
        deleted.append((remnawave_id, hwid))
        device_state.clear()

    monkeypatch.setattr(remnawave, "get_user_hwid_devices", get_devices)
    monkeypatch.setattr(remnawave, "delete_user_hwid_device", delete_device)
    original_entitlements = (
        user.balance,
        user.subscription_status,
        user.current_plan_name,
        user.subscription_expires_at,
        user.device_addon_count,
        user.device_addon_expires_at,
    )

    assert await inactive_device_cleanup.remove_inactive_devices(db, _NOW) == 1
    assert await _has_local_device(db, user, "stale-device") == (False, False)
    await db.refresh(user)
    assert (
        user.balance,
        user.subscription_status,
        user.current_plan_name,
        user.subscription_expires_at,
        user.device_addon_count,
        user.device_addon_expires_at,
    ) == original_entitlements
    assert await inactive_device_cleanup.remove_inactive_devices(db, _NOW) == 0
    assert deleted == [(93200, "stale-device")]
    assert fetched == [93200, 93200, 93200]


async def test_cleanup_handles_a204_and_failed_delete_without_losing_local_state_or_stopping_others(
    db, make_user, monkeypatch
):
    absent = await make_user(
        telegram_id=810300030,
        **_active_user_values(_NOW, remnawave_numeric_id=93300),
    )
    failed = await make_user(
        telegram_id=810300031,
        **_active_user_values(_NOW, remnawave_numeric_id=93301),
    )
    later = await make_user(
        telegram_id=810300032,
        **_active_user_values(_NOW, remnawave_numeric_id=93302),
    )
    stale_at = _NOW - timedelta(days=31)
    for user, hwid in (
        (absent, "already-gone"),
        (failed, "failed"),
        (failed, "failed-later"),
        (later, "later"),
    ):
        await _add_local_device(db, user, hwid, stale_at)
    devices = {
        93300: [_device("already-gone", stale_at.isoformat())],
        93301: [
            _device("failed", stale_at.isoformat()),
            _device("failed-later", stale_at.isoformat()),
        ],
        93302: [_device("later", stale_at.isoformat())],
    }
    deleted = []

    async def get_devices(remnawave_id, *, fresh=False):
        assert not db.in_transaction()
        assert fresh is True
        return devices[remnawave_id]

    async def delete_device(remnawave_id, hwid):
        assert not db.in_transaction()
        deleted.append((remnawave_id, hwid))
        if remnawave_id == 93300:
            raise remnawave.RemnawaveDeviceNotFound("404/A204")
        if hwid == "failed":
            raise remnawave.RemnawaveError("provider failure")

    monkeypatch.setattr(remnawave, "get_user_hwid_devices", get_devices)
    monkeypatch.setattr(remnawave, "delete_user_hwid_device", delete_device)

    assert await inactive_device_cleanup.remove_inactive_devices(db, _NOW) == 3
    assert await _has_local_device(db, absent, "already-gone") == (False, False)
    assert await _has_local_device(db, failed, "failed") == (True, True)
    assert await _has_local_device(db, failed, "failed-later") == (False, False)
    assert await _has_local_device(db, later, "later") == (False, False)
    assert deleted == [
        (93300, "already-gone"),
        (93301, "failed"),
        (93301, "failed-later"),
        (93302, "later"),
    ]


async def test_cleanup_stops_on_remnawave_unavailable_and_preserves_local_state(
    db, make_user, monkeypatch
):
    first = await make_user(
        telegram_id=810300040,
        **_active_user_values(_NOW, remnawave_numeric_id=93400),
    )
    second = await make_user(
        telegram_id=810300041,
        **_active_user_values(_NOW, remnawave_numeric_id=93401),
    )
    stale_at = _NOW - timedelta(days=31)
    await _add_local_device(db, first, "first", stale_at)
    await _add_local_device(db, second, "second", stale_at)
    calls = []

    async def get_devices(remnawave_id, *, fresh=False):
        assert not db.in_transaction()
        assert fresh is True
        calls.append(remnawave_id)
        if len(calls) == 2:
            raise remnawave.RemnawaveUnavailable("panel is down", kind="network")
        return [_device("first", stale_at.isoformat())]

    async def delete_device(remnawave_id, hwid):
        pytest.fail("unavailable fresh confirmation must prevent deletion")

    monkeypatch.setattr(remnawave, "get_user_hwid_devices", get_devices)
    monkeypatch.setattr(remnawave, "delete_user_hwid_device", delete_device)

    assert await inactive_device_cleanup.remove_inactive_devices(db, _NOW) == 0
    assert calls == [93400, 93400]
    assert await _has_local_device(db, first, "first") == (True, True)
    assert await _has_local_device(db, second, "second") == (True, True)


async def test_cleanup_rechecks_activity_after_fresh_device_read(
    db, make_user, monkeypatch
):
    user = await make_user(
        telegram_id=810300050,
        **_active_user_values(_NOW, remnawave_numeric_id=93500),
    )
    stale_at = _NOW - timedelta(days=31)
    await _add_local_device(db, user, "recently-used", stale_at)
    calls = 0
    deleted = []

    async def get_devices(remnawave_id, *, fresh=False):
        nonlocal calls
        assert not db.in_transaction()
        assert fresh is True
        calls += 1
        if calls == 1:
            return [_device("recently-used", stale_at.isoformat())]
        return [_device("recently-used", (_NOW - timedelta(days=1)).isoformat())]

    async def delete_device(remnawave_id, hwid):
        assert not db.in_transaction()
        deleted.append((remnawave_id, hwid))

    monkeypatch.setattr(remnawave, "get_user_hwid_devices", get_devices)
    monkeypatch.setattr(remnawave, "delete_user_hwid_device", delete_device)

    assert await inactive_device_cleanup.remove_inactive_devices(db, _NOW) == 0
    assert calls == 2
    assert deleted == []
    assert await _has_local_device(db, user, "recently-used") == (True, True)


@pytest.mark.parametrize("change", ["inactive", "expired", "mapping"])
async def test_cleanup_skips_delete_if_subscription_changes_before_delete(
    db, make_user, monkeypatch, change
):
    user = await make_user(
        telegram_id=810300060,
        **_active_user_values(_NOW, remnawave_numeric_id=93600),
    )
    stale_at = _NOW - timedelta(days=31)
    await _add_local_device(db, user, "stale", stale_at)
    calls = 0
    deleted = []

    async def get_devices(remnawave_id, *, fresh=False):
        nonlocal calls
        assert not db.in_transaction()
        assert fresh is True
        calls += 1
        if calls == 2:
            if change == "inactive":
                user.subscription_status = "inactive"
            elif change == "expired":
                user.subscription_expires_at = _NOW - timedelta(seconds=1)
            else:
                user.remnawave_numeric_id = 93601
            await db.commit()
        return [_device("stale", stale_at.isoformat())]

    async def delete_device(remnawave_id, hwid):
        deleted.append((remnawave_id, hwid))

    monkeypatch.setattr(remnawave, "get_user_hwid_devices", get_devices)
    monkeypatch.setattr(remnawave, "delete_user_hwid_device", delete_device)

    assert await inactive_device_cleanup.remove_inactive_devices(db, _NOW) == 0
    assert deleted == []
    assert await _has_local_device(db, user, "stale", remnawave_id=93600) == (True, True)


async def test_cleanup_keyset_pages_all_active_users(db, make_user, monkeypatch):
    users = [
        await make_user(
            telegram_id=810300070 + offset,
            **_active_user_values(_NOW, remnawave_numeric_id=93700 + offset),
        )
        for offset in range(3)
    ]
    monkeypatch.setattr(inactive_device_cleanup, "USER_PAGE_SIZE", 2)
    fetched = []

    async def get_devices(remnawave_id, *, fresh=False):
        assert not db.in_transaction()
        assert fresh is True
        fetched.append(remnawave_id)
        return []

    monkeypatch.setattr(remnawave, "get_user_hwid_devices", get_devices)

    assert await inactive_device_cleanup.remove_inactive_devices(db, _NOW) == 0
    assert fetched == [user.remnawave_numeric_id for user in users]


async def test_cleanup_wrapper_shares_remnawave_sync_lock(monkeypatch):
    calls = []

    async def singleton(name, callback, *args, **kwargs):
        calls.append((name, callback, args, kwargs))

    monkeypatch.setattr(inactive_device_cleanup, "run_singleton", singleton)

    await inactive_device_cleanup.run_inactive_device_cleanup()

    assert calls == [
        (
            "scheduler:remnawave_sync",
            inactive_device_cleanup._run_cleanup,
            (),
            {},
        )
    ]
