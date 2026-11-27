from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.models import User
from app.services import user_service
from app.services.bedolaga_migration import repair, runner
from tests.test_bedolaga_runner import (
    _item,
    _make_plan,
    _make_session,
    _patch_remnawave_create,
    _patch_remnawave_find_by_username,
    _subscription_snapshot,
)


async def _run_existing_user_with_addon(db, make_user, monkeypatch, telegram_id, source_user_id, addon_count):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)

    existing = await make_user(
        telegram_id=telegram_id, device_addon_count=addon_count,
        device_addon_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
    )
    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, source_user_id, {
        "telegram_id": telegram_id, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=10, device_limit=3),
    }, target_user_id=existing.id, existing_user_action="sync")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)
    await db.refresh(existing)
    return item, existing, plan


async def test_existing_user_addon_below_source_limit_source_wins(db, make_user, monkeypatch):
    item, target, plan = await _run_existing_user_with_addon(db, make_user, monkeypatch, 900300001, 1, addon_count=1)

    assert item.status == "merged"
    assert target.device_limit_override is None
    assert target.device_addon_count == 0
    assert user_service.compute_remnawave_fields(plan, target)["hwid_device_limit"] == 3


async def test_existing_user_addon_above_source_limit_source_wins(db, make_user, monkeypatch):
    item, target, plan = await _run_existing_user_with_addon(db, make_user, monkeypatch, 900300002, 2, addon_count=5)

    assert item.status == "merged"
    assert target.device_limit_override is None
    assert target.device_addon_count == 0
    assert user_service.compute_remnawave_fields(plan, target)["hwid_device_limit"] == 3


async def test_existing_user_addon_equal_source_limit_source_wins(db, make_user, monkeypatch):
    item, target, plan = await _run_existing_user_with_addon(db, make_user, monkeypatch, 900300004, 3, addon_count=3)

    assert item.status == "merged"
    assert target.device_limit_override is None
    assert target.device_addon_count == 0
    assert user_service.compute_remnawave_fields(plan, target)["hwid_device_limit"] == 3


async def test_mapped_plan_devices_above_plan_default_become_paid_addons(db, monkeypatch):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 3010, {
        "telegram_id": 900300010, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=10, device_limit=5, traffic_limit_gb=100),
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "successful"
    target = await db.get(User, item.target_user_id)
    assert target.device_limit_override is None
    assert target.device_addon_count == 2
    assert target.device_addon_expires_at == datetime.fromisoformat(
        item.snapshot["source_subscription"]["end_date"]
    )
    assert target.traffic_limit_override_bytes is None
    assert user_service.compute_remnawave_fields(plan, target)["hwid_device_limit"] == 5

    plan.device_limit_default = 4
    assert user_service.compute_remnawave_fields(plan, target)["hwid_device_limit"] == 6


async def test_sync_with_no_source_subscription_leaves_device_limit_untouched(db, make_user):
    existing = await make_user(
        telegram_id=900300003, balance=Decimal("100.00"),
        device_limit_override=7, device_limit_override_permanent=True,
    )
    session = await _make_session(db)
    item = _item(session.id, 3, {
        "telegram_id": 900300003, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 50000, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": None,
    }, target_user_id=existing.id, existing_user_action="sync")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "merged"
    target = await db.get(User, existing.id)
    assert target.device_limit_override == 7
    assert target.balance == Decimal("500.00")


async def test_repair_reopens_a_stuck_device_addon_conflict_and_source_wins(db, make_user, monkeypatch):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)

    existing = await make_user(
        telegram_id=900300005, device_addon_count=5,
        device_addon_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
    )
    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 3005, {
        "telegram_id": 900300005, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=10, device_limit=3),
    }, target_user_id=existing.id, existing_user_action="sync",
        status="conflict", error_code="existing_device_addon_exceeds_source_limit")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    reopened = await repair.reopen_items(db, session, [item.id])
    assert reopened == 1
    await db.refresh(item)
    assert item.status == "pending"

    await runner.execute_item(db, session, item)

    assert item.status == "merged"
    assert item.error_code is None
    target = await db.get(User, existing.id)
    assert target.device_limit_override is None
    assert target.device_addon_count == 0
