import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.exc import DBAPIError, TimeoutError as SQLAlchemyTimeoutError

from app.config import settings
from app.models import Plan, PlanSyncJob, User
from app.models.remnawave_sync_stage import RemnawavePanelUserStage, RemnawaveSyncRun
from app.models.remnawave_user_device import RemnawaveUserDevice
from app.models.remnawave_user_ip import RemnawaveUserIp
from app.services import remnawave, user_service
from app.tasks import remnawave_sync
from app.tasks.remnawave_sync import _bulk_pull, _push_plan_drift


def _rw_user(**overrides) -> dict:
    base = {
        "id": 1, "username": "1", "shortUuid": "abc123", "subscriptionUrl": "https://sub.example.com/get/abc123",
        "status": "ACTIVE", "expireAt": "2099-01-01T00:00:00+00:00", "trafficLimitBytes": None, "userTraffic": {},
    }
    base.update(overrides)
    return base


def _patch_bulk(monkeypatch, users: list[dict]) -> None:
    async def fake_get_all_users_batch(size=500, start=0):
        return users

    monkeypatch.setattr("app.services.remnawave.get_all_users_batch", fake_get_all_users_batch)


async def _stage_panel_users(db, users: list[dict]):
    run_id = uuid4()
    db.add(RemnawaveSyncRun(id=run_id))
    await db.flush()
    db.add_all([
        RemnawavePanelUserStage(
            run_id=run_id,
            remnawave_user_id=user["id"],
            payload=remnawave_sync._compact_panel_user(user),
        )
        for user in users
    ])
    await db.commit()
    return run_id


async def test_locked_migrated_active_user_expiry_stable_across_sync(db, make_user, monkeypatch):
    true_expiry = datetime.now(timezone.utc) + timedelta(days=180)
    user = await make_user(
        telegram_id=910100001, remnawave_numeric_id=501, subscription_status="active",
        subscription_expires_at=true_expiry, subscription_state_locked=True,
    )

    _patch_bulk(monkeypatch, [_rw_user(
        id=501, username=str(user.id),
        status="ACTIVE", expireAt=(datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
    )])

    await _bulk_pull(db)
    await db.refresh(user)

    assert user.subscription_status == "active"
    assert abs((user.subscription_expires_at - true_expiry).total_seconds()) < 1


async def test_migrated_historical_expired_user_stable_across_sync(db, make_user, monkeypatch):
    true_expiry = datetime.now(timezone.utc) - timedelta(days=400)
    user = await make_user(
        telegram_id=910100002, remnawave_numeric_id=502, subscription_status="expired",
        subscription_expires_at=true_expiry, subscription_state_locked=False,
    )

    _patch_bulk(monkeypatch, [_rw_user(
        id=502, username=str(user.id), status="EXPIRED", expireAt=true_expiry.isoformat(),
    )])

    await _bulk_pull(db)
    await db.refresh(user)

    assert user.subscription_status == "expired"
    assert abs((user.subscription_expires_at - true_expiry).total_seconds()) < 1


async def test_non_migrated_user_sync_behavior_unchanged(db, make_user, monkeypatch):
    old_expiry = datetime.now(timezone.utc) - timedelta(days=1)
    user = await make_user(
        telegram_id=910100003, remnawave_numeric_id=503, subscription_status="active",
        subscription_expires_at=old_expiry,
    )
    assert user.subscription_state_locked is False

    new_expiry = datetime.now(timezone.utc) + timedelta(days=30)
    _patch_bulk(monkeypatch, [_rw_user(id=503, username=str(user.id), status="ACTIVE", expireAt=new_expiry.isoformat())])

    await _bulk_pull(db)
    await db.refresh(user)

    assert user.subscription_status == "active"
    assert abs((user.subscription_expires_at - new_expiry).total_seconds()) < 1


async def test_banned_disabled_profile_keeps_a_live_subscription_status(db, make_user, monkeypatch):
    expiry = datetime.now(timezone.utc) + timedelta(days=10)
    user = await make_user(
        telegram_id=910100020, remnawave_numeric_id=520, is_banned=True,
        subscription_status="active", subscription_expires_at=expiry,
    )

    _patch_bulk(monkeypatch, [_rw_user(
        id=520, username=str(user.id), status="DISABLED", expireAt=expiry.isoformat(),
    )])

    await _bulk_pull(db)
    await db.refresh(user)

    assert user.subscription_status == "active"
    assert user.is_banned is True
    assert abs((user.subscription_expires_at - expiry).total_seconds()) < 1


async def test_banned_disabled_profile_becomes_expired_after_the_term(db, make_user, monkeypatch):
    expiry = datetime.now(timezone.utc) - timedelta(days=1)
    user = await make_user(
        telegram_id=910100021, remnawave_numeric_id=521, is_banned=True,
        subscription_status="active", subscription_expires_at=expiry,
    )

    _patch_bulk(monkeypatch, [_rw_user(
        id=521, username=str(user.id), status="DISABLED", expireAt=expiry.isoformat(),
    )])

    await _bulk_pull(db)
    await db.refresh(user)

    assert user.subscription_status == "expired"
    assert user.is_banned is True
    assert abs((user.subscription_expires_at - expiry).total_seconds()) < 1


async def test_locked_user_traffic_and_short_uuid_still_sync_normally(db, make_user, monkeypatch):
    user = await make_user(
        telegram_id=910100004, remnawave_numeric_id=504, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
        subscription_state_locked=True, remnawave_short_uuid="old-key", traffic_used_bytes=0,
    )

    _patch_bulk(monkeypatch, [_rw_user(
        id=504, username=str(user.id), shortUuid="new-key", trafficLimitBytes=10 * 1024**3,
        userTraffic={"usedTrafficBytes": 5 * 1024**3},
    )])

    await _bulk_pull(db)
    await db.refresh(user)

    assert user.remnawave_short_uuid == "new-key"
    assert user.traffic_limit_bytes == 10 * 1024**3
    assert user.traffic_used_bytes == 5 * 1024**3


async def test_genuine_renewal_clears_the_lock(db, make_user, monkeypatch):
    from app.services import user_service

    user = await make_user(
        telegram_id=910100005, remnawave_numeric_id=505, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) - timedelta(days=100),
        subscription_state_locked=True,
    )

    new_expiry = datetime.now(timezone.utc) + timedelta(days=30)

    async def fake_update_user(**kwargs):
        return _rw_user(id=505, username=str(user.id), status="ACTIVE", expireAt=new_expiry.isoformat())

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    await user_service.provision_remnawave(
        db=db, user=user, expire_at=new_expiry, clear_non_permanent_overrides=True,
    )

    assert user.subscription_state_locked is False
    assert user.subscription_status == "active"
    assert abs((user.subscription_expires_at - new_expiry).total_seconds()) < 1


async def test_push_plan_drift_never_restores_addon_inflated_device_limit(db, make_user, monkeypatch):
    plan = Plan(
        name="pro", short_name="pro", price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru="Pro", name_en="Pro", device_limit_default=3,
    )
    db.add(plan)
    await db.commit()

    user = await make_user(
        telegram_id=910100006, remnawave_numeric_id=506, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
        current_plan_name="pro", device_limit_override=3, device_addon_count=0,
    )

    rw_by_id = {506: _rw_user(id=506, username=str(user.id), hwidDeviceLimit=5, activeInternalSquads=[])}

    async def fake_update_user(**kwargs):
        return _rw_user(id=506, username=str(user.id), hwidDeviceLimit=kwargs["hwid_device_limit"])

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    run_id = await _stage_panel_users(db, list(rw_by_id.values()))
    updated = await _push_plan_drift(db, run_id)
    await db.refresh(user)

    assert updated == 1
    assert user.device_limit_override == 3
    assert user.device_addon_count == 0


def test_build_remnawave_description_omits_missing_identity_parts():
    with_username = User(telegram_id=123456, username="@alice")
    assert user_service.build_remnawave_description(with_username, "Premium") == "123456 | alice | Premium"

    without_username = User(telegram_id=None, username=None)
    assert user_service.build_remnawave_description(without_username, "Premium") == "Premium"

    without_telegram_id = User(telegram_id=None, username="alice")
    assert user_service.build_remnawave_description(without_telegram_id, "Premium") == "alice | Premium"


async def test_hourly_description_sync_marks_matching_profile_without_patch(db, make_user, monkeypatch):
    plan = Plan(
        name="pro", short_name="pro", price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru="Premium", name_en="Premium", device_limit_default=3,
    )
    db.add(plan)
    await db.commit()

    user = await make_user(
        telegram_id=910100007, username="alice", remnawave_numeric_id=507,
        subscription_status="expired", current_plan_name=plan.name,
    )
    description = user_service.build_remnawave_description(user, plan.name_ru)
    calls = []

    async def fail_if_called(**kwargs):
        calls.append(kwargs)
        raise AssertionError("matching Remnawave description must not be patched")

    monkeypatch.setattr("app.services.remnawave.update_user", fail_if_called)
    remote = _rw_user(id=507, description=description, status="EXPIRED")
    run_id = await _stage_panel_users(db, [remote])

    assert await _push_plan_drift(db, run_id) == 0
    await db.refresh(user)
    assert user.remnawave_description == description
    assert user.remnawave_description_synced is True

    assert await _push_plan_drift(db, run_id) == 0
    assert calls == []


async def test_hourly_description_sync_updates_username_and_tariff_once(db, make_user, monkeypatch):
    plan = Plan(
        name="pro", short_name="pro", price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru="Premium", name_en="Premium", device_limit_default=3,
    )
    next_plan = Plan(
        name="pro_plus", short_name="pro_plus", price=Decimal("499.00"), duration_days=30,
        plan_type="periodic", name_ru="Premium Plus", name_en="Premium Plus", device_limit_default=3,
    )
    db.add_all([plan, next_plan])
    await db.commit()

    user = await make_user(
        telegram_id=910100008, username="alice", remnawave_numeric_id=508,
        subscription_status="expired", current_plan_name=plan.name,
    )
    old_description = user_service.build_remnawave_description(user, plan.name_ru)
    user.remnawave_description = old_description
    user.remnawave_description_synced = True
    await db.commit()
    remote = _rw_user(id=508, description=old_description, status="EXPIRED")
    run_id = await _stage_panel_users(db, [remote])
    patches = []

    async def fake_update_user(**kwargs):
        patches.append(kwargs)
        remote["description"] = kwargs["description"]
        return _rw_user(id=508, description=kwargs["description"], status="EXPIRED")

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    user.username = "@bob"
    assert await _push_plan_drift(db, run_id) == 1
    new_description = "910100008 | bob | Premium"
    assert patches == [{"remnawave_id": 508, "description": new_description}]
    await db.refresh(user)
    assert user.remnawave_description == new_description
    assert user.remnawave_description_synced is True

    user.current_plan_name = next_plan.name
    run_id = await _stage_panel_users(db, [remote])
    assert await _push_plan_drift(db, run_id) == 1
    next_description = "910100008 | bob | Premium Plus"
    assert patches[-1] == {"remnawave_id": 508, "description": next_description}
    assert len(patches) == 2
    await db.refresh(user)
    assert user.remnawave_description == next_description
    assert user.remnawave_description_synced is True
    run_id = await _stage_panel_users(db, [remote])
    assert await _push_plan_drift(db, run_id) == 0
    assert len(patches) == 2


async def test_hourly_description_sync_keeps_unsynced_state_after_provider_failure(db, make_user, monkeypatch):
    plan = Plan(
        name="pro", short_name="pro", price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru="Premium", name_en="Premium", device_limit_default=3,
    )
    db.add(plan)
    await db.commit()
    user = await make_user(
        telegram_id=910100009, username="alice", remnawave_numeric_id=509,
        subscription_status="expired", current_plan_name=plan.name,
    )
    old_description = user_service.build_remnawave_description(user, plan.name_ru)
    user.remnawave_description = old_description
    user.remnawave_description_synced = True
    await db.commit()

    async def fail_update_user(**kwargs):
        raise remnawave.RemnawaveUnavailable("panel unavailable")

    monkeypatch.setattr("app.services.remnawave.update_user", fail_update_user)
    user.username = "bob"

    run_id = await _stage_panel_users(db, [_rw_user(id=509, description=old_description)])
    assert await _push_plan_drift(db, run_id) == 0
    await db.refresh(user)
    assert user.remnawave_description == old_description
    assert user.remnawave_description_synced is False


SQUAD_KEPT = "00000000-0000-4000-8000-0000000000a1"
SQUAD_DELETED = "00000000-0000-4000-8000-0000000000a2"


async def _plan_with_squads(db, squad_ids: list[str]) -> Plan:
    plan = Plan(
        name="squads", short_name="squads", price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru="Squads", name_en="Squads", device_limit_default=3,
        squad_ids=squad_ids,
    )
    db.add(plan)
    await db.commit()
    return plan


def _patch_panel_squads(monkeypatch, squad_uuids: list[str]) -> list[int]:
    calls: list[int] = []

    async def fake_get_internal_squads():
        calls.append(1)
        return [{"uuid": squad_uuid, "name": squad_uuid} for squad_uuid in squad_uuids]

    monkeypatch.setattr("app.services.remnawave.get_internal_squads", fake_get_internal_squads)
    return calls


async def test_plan_drift_skips_plan_whose_squad_was_deleted_on_the_panel(db, make_user, monkeypatch, caplog):
    plan = await _plan_with_squads(db, [SQUAD_KEPT, SQUAD_DELETED])
    users = [
        await make_user(
            telegram_id=910100020 + offset, remnawave_numeric_id=520 + offset,
            subscription_status="active", current_plan_name=plan.name,
        )
        for offset in range(2)
    ]
    squad_calls = _patch_panel_squads(monkeypatch, [SQUAD_KEPT])

    async def fail_if_called(**kwargs):
        raise AssertionError("a push with a deleted squad must not be sent")

    monkeypatch.setattr("app.services.remnawave.update_user", fail_if_called)
    run_id = await _stage_panel_users(db, [
        _rw_user(id=user.remnawave_numeric_id, activeInternalSquads=[{"uuid": SQUAD_KEPT}])
        for user in users
    ])

    with caplog.at_level("ERROR", logger="app.tasks.remnawave_sync"):
        assert await _push_plan_drift(db, run_id) == 0

    assert squad_calls == [1]
    errors = [record.getMessage() for record in caplog.records if record.levelname == "ERROR"]
    assert errors == [
        f"Plan-drift push skipped for 2 active users of plan 'squads' (id={plan.id}): squads {SQUAD_DELETED} "
        "do not exist on the Remnawave panel; replace them in the plan squads of the admin panel"
    ]
    for user in users:
        await db.refresh(user)
        assert user.plan_config_revision == 0


async def test_plan_drift_pushes_squads_that_exist_on_the_panel(db, make_user, monkeypatch):
    plan = await _plan_with_squads(db, [SQUAD_KEPT, SQUAD_DELETED])
    user = await make_user(
        telegram_id=910100030, remnawave_numeric_id=530,
        subscription_status="active", current_plan_name=plan.name,
    )
    squad_calls = _patch_panel_squads(monkeypatch, [SQUAD_KEPT, SQUAD_DELETED])
    patches = []

    async def fake_update_user(**kwargs):
        patches.append(kwargs)
        return _rw_user(id=530, trafficLimitBytes=None)

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)
    run_id = await _stage_panel_users(db, [_rw_user(id=530, activeInternalSquads=[{"uuid": SQUAD_KEPT}])])

    assert await _push_plan_drift(db, run_id) == 1
    assert squad_calls == [1]
    assert patches[0]["active_internal_squads"] == [SQUAD_KEPT, SQUAD_DELETED]


async def _unlimited_plan(db, name: str) -> Plan:
    plan = Plan(
        name=name, short_name=name, price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru=name.capitalize(), name_en=name.capitalize(),
        device_limit_default=3, traffic_limit_bytes=None,
    )
    db.add(plan)
    await db.commit()
    return plan


async def test_plan_drift_treats_panel_zero_traffic_limit_as_unlimited(db, make_user, monkeypatch):
    plan = await _unlimited_plan(db, "unlimited")
    user = await make_user(
        telegram_id=910100033, username="unlimited", remnawave_numeric_id=533,
        subscription_status="active", current_plan_name=plan.name,
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
    )
    description = user_service.build_remnawave_description(user, plan.name_ru)

    async def fail_if_called(**kwargs):
        raise AssertionError("a matching unlimited profile must not be patched")

    monkeypatch.setattr("app.services.remnawave.update_user", fail_if_called)
    run_id = await _stage_panel_users(db, [_rw_user(
        id=533, username=str(user.id), status="ACTIVE", description=description,
        trafficLimitBytes=0, hwidDeviceLimit=3, activeInternalSquads=[],
        trafficLimitStrategy="NO_RESET", tag="PAID",
    )])

    assert await _push_plan_drift(db, run_id) == 0
    await db.refresh(user)
    assert user.plan_config_revision == plan.config_revision


async def test_plan_drift_clears_a_traffic_limit_with_zero_not_null(db, make_user, monkeypatch):
    plan = await _unlimited_plan(db, "unlimited")
    user = await make_user(
        telegram_id=910100034, remnawave_numeric_id=534,
        subscription_status="active", current_plan_name=plan.name,
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
    )
    patches = []

    async def fake_update_user(**kwargs):
        patches.append(kwargs)
        return _rw_user(id=534, username=str(user.id), trafficLimitBytes=0, hwidDeviceLimit=3)

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)
    run_id = await _stage_panel_users(db, [_rw_user(
        id=534, username=str(user.id), status="ACTIVE",
        trafficLimitBytes=1099511627776, hwidDeviceLimit=3, activeInternalSquads=[],
        trafficLimitStrategy="NO_RESET", tag="PAID",
    )])

    assert await _push_plan_drift(db, run_id) == 1
    assert patches[0]["traffic_limit_bytes"] is None
    assert patches[0]["clear_traffic_limit"] is True
    await db.refresh(user)
    assert user.traffic_limit_bytes is None
    assert user.plan_config_revision == plan.config_revision


async def test_plan_drift_survives_duplicate_plan_names(db, make_user, monkeypatch):
    await db.execute(text("DROP INDEX uq_plans_name"))
    duplicate_first = Plan(
        name="dupe", short_name="dupe", price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru="Dupe", name_en="Dupe",
        device_limit_default=3, traffic_limit_bytes=None,
    )
    duplicate_second = Plan(
        name="dupe", short_name="dupe", price=Decimal("399.00"), duration_days=30,
        plan_type="periodic", name_ru="Dupe", name_en="Dupe",
        device_limit_default=5, traffic_limit_bytes=None,
    )
    try:
        db.add_all([duplicate_first, duplicate_second])
        await db.commit()
        user = await make_user(
            telegram_id=910100035, remnawave_numeric_id=535,
            subscription_status="active", current_plan_name="dupe",
            subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
        )
        patches = []

        async def fake_update_user(**kwargs):
            patches.append(kwargs)
            return _rw_user(id=535, username=str(user.id), trafficLimitBytes=0, hwidDeviceLimit=3)

        monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)
        run_id = await _stage_panel_users(db, [_rw_user(
            id=535, username=str(user.id), status="ACTIVE",
            trafficLimitBytes=0, hwidDeviceLimit=5, activeInternalSquads=[],
            trafficLimitStrategy="NO_RESET", tag="PAID",
        )])

        assert await _push_plan_drift(db, run_id) == 1
        assert patches[0]["hwid_device_limit"] == 3
    finally:
        await db.rollback()
        await db.execute(delete(Plan).where(Plan.name == "dupe"))
        await db.execute(text("CREATE UNIQUE INDEX uq_plans_name ON plans (name)"))
        await db.commit()


async def test_plan_drift_keeps_description_sync_for_inactive_users_of_a_broken_plan(db, make_user, monkeypatch):
    plan = await _plan_with_squads(db, [SQUAD_DELETED])
    user = await make_user(
        telegram_id=910100031, username="alice", remnawave_numeric_id=531,
        subscription_status="expired", current_plan_name=plan.name,
    )
    squad_calls = _patch_panel_squads(monkeypatch, [])
    patches = []

    async def fake_update_user(**kwargs):
        patches.append(kwargs)
        return _rw_user(id=531, status="EXPIRED", description=kwargs["description"])

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)
    run_id = await _stage_panel_users(db, [_rw_user(id=531, status="EXPIRED", description="stale")])

    assert await _push_plan_drift(db, run_id) == 1
    assert squad_calls == []
    assert patches == [{"remnawave_id": 531, "description": "910100031 | alice | Squads"}]


async def test_plan_drift_step_stops_when_the_panel_squad_list_is_unavailable(db, make_user, monkeypatch):
    plan = await _plan_with_squads(db, [SQUAD_KEPT])
    await make_user(
        telegram_id=910100032, remnawave_numeric_id=532,
        subscription_status="active", current_plan_name=plan.name,
    )

    async def unavailable():
        raise remnawave.RemnawaveUnavailable("panel unavailable")

    async def fail_if_called(**kwargs):
        raise AssertionError("no push may be sent without the panel squad list")

    monkeypatch.setattr("app.services.remnawave.get_internal_squads", unavailable)
    monkeypatch.setattr("app.services.remnawave.update_user", fail_if_called)
    run_id = await _stage_panel_users(db, [_rw_user(id=532, activeInternalSquads=[])])

    with pytest.raises(remnawave.RemnawaveUnavailable):
        await _push_plan_drift(db, run_id)


def _patch_squad_notifications(monkeypatch) -> list[tuple]:
    sent: list[tuple] = []

    async def fake_notify(plan_name, removed, kept):
        sent.append((plan_name, removed, kept))

    monkeypatch.setattr(remnawave_sync.notify, "notify_plan_squads_removed", fake_notify)
    return sent


async def test_prune_removes_deleted_squads_from_plan_and_enqueues_sync(db, monkeypatch):
    plan = await _plan_with_squads(db, [SQUAD_DELETED, SQUAD_KEPT])
    _patch_panel_squads(monkeypatch, [SQUAD_KEPT])
    sent = _patch_squad_notifications(monkeypatch)

    assert await remnawave_sync._prune_missing_plan_squads(db) == 1

    await db.refresh(plan)
    assert plan.squad_ids == [SQUAD_KEPT]
    assert plan.config_revision == 2
    job = await db.scalar(select(PlanSyncJob).where(PlanSyncJob.plan_id == plan.id))
    assert job is not None and job.status == "pending" and job.target_revision == 2
    assert sent == [("squads", [SQUAD_DELETED], [SQUAD_KEPT])]

    assert await remnawave_sync._prune_missing_plan_squads(db) == 0
    assert len(sent) == 1


async def test_prune_keeps_plan_whose_squads_are_all_missing(db, monkeypatch, caplog):
    plan = await _plan_with_squads(db, [SQUAD_DELETED])
    _patch_panel_squads(monkeypatch, [SQUAD_KEPT])
    sent = _patch_squad_notifications(monkeypatch)

    with caplog.at_level("ERROR", logger="app.tasks.remnawave_sync"):
        assert await remnawave_sync._prune_missing_plan_squads(db) == 0

    await db.refresh(plan)
    assert plan.squad_ids == [SQUAD_DELETED]
    assert plan.config_revision == 1
    assert sent == []
    assert f"Plan 'squads' (id={plan.id}) keeps squads {SQUAD_DELETED} missing on the Remnawave panel" in caplog.text


async def test_prune_ignores_an_empty_panel_squad_list(db, monkeypatch):
    plan = await _plan_with_squads(db, [SQUAD_KEPT])
    _patch_panel_squads(monkeypatch, [])
    sent = _patch_squad_notifications(monkeypatch)

    assert await remnawave_sync._prune_missing_plan_squads(db) == 0

    await db.refresh(plan)
    assert plan.squad_ids == [SQUAD_KEPT]
    assert plan.config_revision == 1
    assert sent == []


async def test_prune_leaves_plans_with_existing_squads_unchanged(db, monkeypatch):
    plan = await _plan_with_squads(db, [SQUAD_KEPT])
    _patch_panel_squads(monkeypatch, [SQUAD_KEPT, SQUAD_DELETED])
    sent = _patch_squad_notifications(monkeypatch)

    assert await remnawave_sync._prune_missing_plan_squads(db) == 0

    await db.refresh(plan)
    assert plan.config_revision == 1
    assert await db.scalar(select(PlanSyncJob).where(PlanSyncJob.plan_id == plan.id)) is None
    assert sent == []


async def test_run_sync_opens_circuit_when_plan_squads_check_cannot_reach_panel(monkeypatch, caplog):
    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    async def unavailable(_db):
        raise remnawave._unavailable(httpx.ConnectError(""))

    async def fail_if_called(*args, **kwargs):
        raise AssertionError("the sync must stop after the plan squads check")

    async def probe():
        return None

    monkeypatch.setattr(remnawave_sync, "AsyncSessionFactory", lambda: FakeSession())
    monkeypatch.setattr(remnawave_sync, "_prune_missing_plan_squads", unavailable)
    monkeypatch.setattr(remnawave_sync, "_gap_fill_provisioning", fail_if_called)
    monkeypatch.setattr(remnawave_sync, "_create_sync_run", fail_if_called)
    monkeypatch.setattr(remnawave_sync, "_recovery_probe_loop", probe)
    monkeypatch.setattr(remnawave_sync, "_remnawave_circuit_open", False)
    monkeypatch.setattr(remnawave_sync, "_sync_in_progress", False)

    try:
        with caplog.at_level("WARNING", logger="app.tasks.remnawave_sync"):
            await remnawave_sync.run_remnawave_sync()
    finally:
        await remnawave_sync.stop_recovery_probe()

    assert "Remnawave circuit opened: step=plan squads check kind=connect" in caplog.text


async def test_provision_remnawave_persists_description_after_success(db, make_user, monkeypatch):
    plan = Plan(
        name="pro", short_name="pro", price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru="Premium", name_en="Premium", device_limit_default=3,
    )
    db.add(plan)
    await db.commit()
    user = await make_user(telegram_id=910100010, username="@alice")
    captured = {}

    async def fake_create_user(**kwargs):
        captured.update(kwargs)
        return _rw_user(id=510, description=kwargs["description"], username=kwargs["username"])

    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)
    await user_service.provision_remnawave(
        db=db, user=user, expire_at=datetime.now(timezone.utc) + timedelta(days=30), plan=plan,
    )

    expected = "910100010 | alice | Premium"
    assert captured["description"] == expected
    assert user.remnawave_description == expected
    assert user.remnawave_description_synced is True


async def test_node_sync_skips_busy_database_pool(monkeypatch):
    async def fake_get_all_nodes():
        return []

    class FailingSession:
        exited = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            self.exited = True

        async def execute(self, statement):
            raise SQLAlchemyTimeoutError("pool exhausted")

    session = FailingSession()
    monkeypatch.setattr(remnawave_sync.remnawave, "get_all_nodes", fake_get_all_nodes)
    monkeypatch.setattr(remnawave_sync, "AsyncSessionFactory", lambda: session)

    await remnawave_sync.run_remnawave_node_sync()

    assert session.exited is True


async def test_session_sync_preserves_cache_when_a_node_does_not_return_data(db, monkeypatch):
    existing = RemnawaveUserIp(
        remnawave_user_id=7001,
        ip="198.51.100.10",
        last_seen=datetime.now(timezone.utc),
    )
    db.add(existing)
    await db.commit()

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    async def fake_get_all_nodes():
        return [{"uuid": "node-1", "name": "node-1", "isConnected": True, "isDisabled": False}]

    async def fake_trigger(_uuid):
        return "job-1"

    async def fake_poll(_job_id, client=None):
        return {"isFailed": True}

    monkeypatch.setattr(remnawave_sync.remnawave, "_client", lambda: FakeClient())
    monkeypatch.setattr(remnawave_sync.remnawave, "get_all_nodes", fake_get_all_nodes)
    monkeypatch.setattr(remnawave_sync.remnawave, "trigger_fetch_node_connections", fake_trigger)
    monkeypatch.setattr(remnawave_sync.remnawave, "get_node_connections_result", fake_poll)
    monkeypatch.setattr(settings, "remnawave_session_sync_concurrency", 1)

    try:
        assert await remnawave_sync._sync_sessions(db) is False
    finally:
        await remnawave_sync.stop_recovery_probe()

    rows = (await db.execute(select(RemnawaveUserIp))).scalars().all()
    assert [(row.remnawave_user_id, row.ip) for row in rows] == [(7001, "198.51.100.10")]


# ─── Session sync: job polling ──────────────────────────────────────────────


class _FakePollClient:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None


def _node(uuid: str, *, connected: bool = True, disabled: bool = False) -> dict:
    return {"uuid": uuid, "name": f"{uuid}.example", "isConnected": connected, "isDisabled": disabled}


def _completed_job(user_id: int, ip: str) -> dict:
    return {
        "isCompleted": True,
        "isFailed": False,
        "result": {
            "success": True,
            "nodeUuid": "unused",
            "users": [{"userId": user_id, "ips": [{"ip": ip, "lastSeen": "2026-10-11T00:00:00Z"}]}],
        },
    }


def _patch_session_sync(monkeypatch, nodes: list[dict], poll) -> list[str]:
    triggered: list[str] = []

    async def fake_get_all_nodes():
        return nodes

    async def fake_trigger(node_uuid):
        triggered.append(node_uuid)
        return f"job-{node_uuid}"

    monkeypatch.setattr(remnawave_sync.remnawave, "_client", lambda: _FakePollClient())
    monkeypatch.setattr(remnawave_sync.remnawave, "get_all_nodes", fake_get_all_nodes)
    monkeypatch.setattr(remnawave_sync.remnawave, "trigger_fetch_node_connections", fake_trigger)
    monkeypatch.setattr(remnawave_sync.remnawave, "get_node_connections_result", poll)
    monkeypatch.setattr(settings, "remnawave_session_sync_concurrency", 2)
    return triggered


async def test_session_sync_polls_results_by_job_id_and_skips_offline_nodes(db, monkeypatch):
    polled: list[str] = []

    async def fake_poll(job_id, client=None):
        polled.append(job_id)
        return _completed_job(42, "203.0.113.7")

    triggered = _patch_session_sync(
        monkeypatch,
        [_node("node-a"), _node("node-b", connected=False), _node("node-c", disabled=True)],
        fake_poll,
    )

    assert await remnawave_sync._sync_sessions(db) is True

    assert triggered == ["node-a"]
    assert polled == ["job-node-a"]
    rows = (await db.execute(select(RemnawaveUserIp))).scalars().all()
    assert [(row.remnawave_user_id, row.ip) for row in rows] == [(42, "203.0.113.7")]


async def test_session_sync_stages_duplicate_ips_with_latest_last_seen(db, monkeypatch):
    async def fake_poll(job_id, client=None):
        last_seen = "2026-10-11T00:00:00Z" if job_id == "job-node-a" else "2026-10-12T00:00:00Z"
        return {
            "isCompleted": True,
            "isFailed": False,
            "result": {
                "success": True,
                "users": [{
                    "userId": 42,
                    "ips": [{"ip": "203.0.113.7", "lastSeen": last_seen}],
                }],
            },
        }

    _patch_session_sync(monkeypatch, [_node("node-a"), _node("node-b")], fake_poll)

    assert await remnawave_sync._sync_sessions(db) is True

    rows = (await db.execute(select(RemnawaveUserIp))).scalars().all()
    assert len(rows) == 1
    assert rows[0].remnawave_user_id == 42
    assert rows[0].ip == "203.0.113.7"
    assert rows[0].last_seen == datetime(2026, 10, 12, tzinfo=timezone.utc)


def _track_bounded_sync_queues(monkeypatch):
    queue_type = asyncio.Queue
    bounded_queues = []
    queue_full = asyncio.Event()
    fatal_put_blocked = asyncio.Event()

    class TrackingQueue(queue_type):
        def __init__(self, maxsize=0):
            super().__init__(maxsize=maxsize)
            if maxsize:
                bounded_queues.append(self)

        async def put(self, item):
            if self.full():
                queue_full.set()
                if isinstance(item, tuple) and item[0] == "fatal":
                    fatal_put_blocked.set()
            await super().put(item)

    monkeypatch.setattr(remnawave_sync.asyncio, "Queue", TrackingQueue)
    return bounded_queues, queue_full, fatal_put_blocked


def _large_connection_job(size: int = 3500) -> dict:
    return {
        "isCompleted": True,
        "isFailed": False,
        "result": {
            "success": True,
            "users": [{
                "userId": 42,
                "ips": [
                    {"ip": f"2001:db8::{index:x}", "lastSeen": "2026-10-11T00:00:00Z"}
                    for index in range(size)
                ],
            }],
        },
    }


async def _assert_sync_run_clean(db):
    runs = (await db.scalars(select(RemnawaveSyncRun.id))).all()
    assert runs == []


async def test_session_sync_cancels_workers_when_bounded_queue_is_full(db, monkeypatch):
    old_cache = RemnawaveUserIp(
        remnawave_user_id=7001,
        ip="198.51.100.10",
        last_seen=datetime.now(timezone.utc),
    )
    db.add(old_cache)
    await db.commit()

    original_sleep = asyncio.sleep

    async def no_sleep(_delay):
        await original_sleep(0)

    async def fake_poll(job_id, client=None):
        return _large_connection_job()

    _patch_session_sync(
        monkeypatch,
        [_node("node-a"), _node("node-b")],
        fake_poll,
    )
    monkeypatch.setattr(remnawave_sync.asyncio, "sleep", no_sleep)

    bounded_queues, queue_full, _ = _track_bounded_sync_queues(monkeypatch)
    stage_started = asyncio.Event()
    hold_stage = asyncio.Event()

    async def blocked_stage(_db, _run_id, _rows):
        stage_started.set()
        await hold_stage.wait()

    monkeypatch.setattr(remnawave_sync, "_stage_ip_batch", blocked_stage)
    sync_task = asyncio.create_task(remnawave_sync._sync_sessions(db))
    await asyncio.wait_for(stage_started.wait(), timeout=2)
    await asyncio.wait_for(queue_full.wait(), timeout=2)

    assert len(bounded_queues) == 1
    assert bounded_queues[0].qsize() == bounded_queues[0].maxsize
    sync_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(sync_task, timeout=2)

    await _assert_sync_run_clean(db)
    rows = (await db.execute(select(RemnawaveUserIp))).scalars().all()
    assert [(row.remnawave_user_id, row.ip) for row in rows] == [(7001, "198.51.100.10")]


async def test_session_sync_drains_saturated_queue_before_propagating_node_failure(db, monkeypatch):
    old_cache = RemnawaveUserIp(
        remnawave_user_id=7001,
        ip="198.51.100.10",
        last_seen=datetime.now(timezone.utc),
    )
    db.add(old_cache)
    await db.commit()

    node_b_failure_allowed = asyncio.Event()
    stage_started = asyncio.Event()
    hold_stage = asyncio.Event()
    original_sleep = asyncio.sleep

    async def no_sleep(_delay):
        await original_sleep(0)

    async def fake_poll(job_id, client=None):
        if job_id == "job-node-a":
            return _large_connection_job()
        await node_b_failure_allowed.wait()
        raise remnawave.RemnawaveUnavailable("node unavailable")

    _patch_session_sync(
        monkeypatch,
        [_node("node-a"), _node("node-b")],
        fake_poll,
    )
    monkeypatch.setattr(remnawave_sync.asyncio, "sleep", no_sleep)
    bounded_queues, queue_full, fatal_put_blocked = _track_bounded_sync_queues(monkeypatch)

    async def blocked_stage(_db, _run_id, _rows):
        stage_started.set()
        await hold_stage.wait()

    monkeypatch.setattr(remnawave_sync, "_stage_ip_batch", blocked_stage)
    sync_task = asyncio.create_task(remnawave_sync._sync_sessions(db))
    await asyncio.wait_for(stage_started.wait(), timeout=2)
    await asyncio.wait_for(queue_full.wait(), timeout=2)
    assert bounded_queues[0].qsize() == bounded_queues[0].maxsize

    node_b_failure_allowed.set()
    await asyncio.wait_for(fatal_put_blocked.wait(), timeout=2)
    hold_stage.set()
    with pytest.raises(remnawave.RemnawaveUnavailable):
        await asyncio.wait_for(sync_task, timeout=2)

    await _assert_sync_run_clean(db)
    rows = (await db.execute(select(RemnawaveUserIp))).scalars().all()
    assert [(row.remnawave_user_id, row.ip) for row in rows] == [(7001, "198.51.100.10")]


async def test_hwid_sync_publishes_only_a_complete_paged_snapshot(db, monkeypatch):
    existing = RemnawaveUserDevice(
        remnawave_user_id=7001,
        hwid="old-device",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    db.add(existing)
    await db.commit()

    devices = [
        {
            "userId": 7002,
            "hwid": f"new-device-{index}",
            "createdAt": "2026-10-20T00:00:00Z",
            "updatedAt": "2026-10-20T00:00:00Z",
        }
        for index in range(remnawave_sync.HWID_PAGE_SIZE + 1)
    ]
    calls: list[int] = []

    async def fake_page(start, size):
        calls.append(start)
        assert size == remnawave_sync.HWID_PAGE_SIZE
        return devices[start : start + size], len(devices)

    monkeypatch.setattr(remnawave_sync.remnawave, "get_all_hwid_devices_page", fake_page)

    await remnawave_sync._sync_hwid_devices(db)

    rows = (await db.execute(select(RemnawaveUserDevice))).scalars().all()
    hwids = {row.hwid for row in rows}
    assert calls == [0, remnawave_sync.HWID_PAGE_SIZE]
    assert len(rows) == remnawave_sync.HWID_PAGE_SIZE + 1
    assert "new-device-0" in hwids
    assert f"new-device-{remnawave_sync.HWID_PAGE_SIZE}" in hwids


async def test_hwid_sync_preserves_live_cache_when_a_page_is_incomplete(db, monkeypatch):
    existing = RemnawaveUserDevice(
        remnawave_user_id=7001,
        hwid="old-device",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    db.add(existing)
    await db.commit()

    async def fake_page(start, size):
        return [
            {
                "userId": 7002,
                "hwid": "partial-device",
                "createdAt": "2026-10-20T00:00:00Z",
                "updatedAt": "2026-10-20T00:00:00Z",
            }
        ], 2

    monkeypatch.setattr(remnawave_sync.remnawave, "get_all_hwid_devices_page", fake_page)

    with pytest.raises(remnawave_sync.IncompleteRemnawaveSnapshot):
        await remnawave_sync._sync_hwid_devices(db)

    rows = (await db.execute(select(RemnawaveUserDevice))).scalars().all()
    assert [(row.remnawave_user_id, row.hwid) for row in rows] == [(7001, "old-device")]


async def test_cache_publish_preserves_live_rows_after_unlogged_stage_loss(db):
    observed_at = datetime.now(timezone.utc)
    db.add_all([
        RemnawaveUserDevice(
            remnawave_user_id=7001,
            hwid="old-device",
            created_at=observed_at,
            updated_at=observed_at,
        ),
        RemnawaveUserIp(
            remnawave_user_id=7001,
            ip="198.51.100.10",
            last_seen=observed_at,
        ),
    ])
    await db.commit()

    run_id = await remnawave_sync._create_sync_run(db)
    await db.execute(delete(RemnawaveSyncRun).where(RemnawaveSyncRun.id == run_id))
    await db.commit()

    with pytest.raises(remnawave_sync.IncompleteRemnawaveSnapshot):
        await remnawave_sync._publish_hwid_devices(db, run_id)
    await db.rollback()
    with pytest.raises(remnawave_sync.IncompleteRemnawaveSnapshot):
        await remnawave_sync._publish_ip_cache(db, run_id)

    devices = (await db.execute(select(RemnawaveUserDevice))).scalars().all()
    ips = (await db.execute(select(RemnawaveUserIp))).scalars().all()
    assert [(row.remnawave_user_id, row.hwid) for row in devices] == [(7001, "old-device")]
    assert [(row.remnawave_user_id, row.ip) for row in ips] == [(7001, "198.51.100.10")]


async def test_valid_empty_stage_snapshot_clears_live_caches(db):
    observed_at = datetime.now(timezone.utc)
    db.add_all([
        RemnawaveUserDevice(
            remnawave_user_id=7001,
            hwid="old-device",
            created_at=observed_at,
            updated_at=observed_at,
        ),
        RemnawaveUserIp(
            remnawave_user_id=7001,
            ip="198.51.100.10",
            last_seen=observed_at,
        ),
    ])
    await db.commit()
    run_id = await remnawave_sync._create_sync_run(db)

    await remnawave_sync._publish_hwid_devices(db, run_id)
    await remnawave_sync._publish_ip_cache(db, run_id)

    assert (await db.execute(select(RemnawaveUserDevice))).scalars().all() == []
    assert (await db.execute(select(RemnawaveUserIp))).scalars().all() == []
    await remnawave_sync._cleanup_sync_run(db, run_id)


async def test_sync_staging_database_errors_do_not_log_bind_payloads(monkeypatch, caplog):
    secret = "https://panel.example.test/?token=do-not-log"

    class DriverError(Exception):
        sqlstate = "23505"

    database_error = DBAPIError(
        "INSERT INTO remnawave_panel_user_stage (payload) VALUES ($1)",
        {"payload": secret},
        DriverError(secret),
    )

    async def fail_cleanup(_db, _run_id):
        raise database_error

    monkeypatch.setattr(remnawave_sync, "_cleanup_sync_run", fail_cleanup)

    with caplog.at_level("ERROR", logger="app.tasks.remnawave_sync"):
        await remnawave_sync._cleanup_owned_sync_run(None, uuid4())

    assert "DBAPIError SQLSTATE=23505" in caplog.text
    assert "do-not-log" not in caplog.text
    assert "INSERT INTO remnawave_panel_user_stage" not in caplog.text


async def test_session_sync_job_failures_keep_circuit_closed(db, monkeypatch, caplog):
    async def fake_poll(job_id, client=None):
        if job_id == "job-node-a":
            raise remnawave.RemnawaveJobNotFound("get_node_connections_result [404]: A218")
        return {"isCompleted": False, "isFailed": True, "result": None}

    _patch_session_sync(monkeypatch, [_node("node-a"), _node("node-b")], fake_poll)
    opened: list[str] = []

    async def fake_open(step, exc):
        opened.append(step)

    monkeypatch.setattr(remnawave_sync, "_open_remnawave_circuit", fake_open)

    with caplog.at_level("WARNING", logger="app.tasks.remnawave_sync"):
        assert await remnawave_sync._sync_sessions(db) is False

    assert opened == []
    assert "0/2 connected nodes returned data (failed=1, not_found=1)" in caplog.text


async def test_session_sync_reports_timeout_with_job_id(db, monkeypatch, caplog):
    async def fake_poll(job_id, client=None):
        return {"isCompleted": False, "isFailed": False, "result": None}

    clock = iter(range(0, 1000, 30))
    monkeypatch.setattr(remnawave_sync, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    monkeypatch.setattr(settings, "remnawave_ip_job_poll_timeout_seconds", 60)
    _patch_session_sync(monkeypatch, [_node("node-a")], fake_poll)

    with caplog.at_level("WARNING", logger="app.tasks.remnawave_sync"):
        assert await remnawave_sync._sync_sessions(db) is False

    assert "job job-node-a for node node-a.example did not complete within 60 seconds" in caplog.text
    assert "timeout=1" in caplog.text


async def test_session_sync_propagates_panel_unavailability(db, monkeypatch):
    async def fake_poll(job_id, client=None):
        raise remnawave.RemnawaveUnavailable("get_node_connections_result [503]")

    _patch_session_sync(monkeypatch, [_node("node-a")], fake_poll)
    opened: list[str] = []

    async def fake_open(step, exc):
        opened.append(step)

    monkeypatch.setattr(remnawave_sync, "_open_remnawave_circuit", fake_open)

    with pytest.raises(remnawave.RemnawaveUnavailable):
        await remnawave_sync._sync_sessions(db)
    assert opened == []


async def test_run_sync_opens_circuit_with_step_and_kind_on_trigger_timeout(monkeypatch, caplog):
    steps: list[str] = []

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    def record(name):
        async def _step(*args, **kwargs):
            steps.append(name)
            return 0
        return _step

    async def fake_create_sync_run(_db, *, cleanup_stale=False):
        return uuid4()

    async def fake_snapshot(_db, _run_id):
        return 1

    async def fake_cleanup(_db, _run_id):
        return None

    async def failing_sessions(_db, _run_id=None):
        raise remnawave._unavailable(httpx.ReadTimeout(""))

    monkeypatch.setattr(remnawave_sync, "AsyncSessionFactory", lambda: FakeSession())
    monkeypatch.setattr(remnawave_sync, "_prune_missing_plan_squads", record("plan_squads"))
    monkeypatch.setattr(remnawave_sync, "_gap_fill_provisioning", record("gap_fill"))
    monkeypatch.setattr(remnawave_sync, "_database_clock", record("clock"))
    monkeypatch.setattr(remnawave_sync, "_create_sync_run", fake_create_sync_run)
    monkeypatch.setattr(remnawave_sync, "_stage_panel_snapshot", fake_snapshot)
    monkeypatch.setattr(remnawave_sync, "_apply_panel_snapshot", record("bulk_apply"))
    monkeypatch.setattr(remnawave_sync, "_push_plan_drift", record("plan_drift"))
    monkeypatch.setattr(remnawave_sync, "_enforce_ban_status", record("ban"))
    monkeypatch.setattr(remnawave_sync, "_cleanup_sync_run", fake_cleanup)
    monkeypatch.setattr(remnawave_sync, "_sync_squads", record("squads"))
    monkeypatch.setattr(remnawave_sync, "_sync_hwid_devices", record("hwid"))
    monkeypatch.setattr(remnawave_sync, "_sync_system_stats", record("stats"))
    monkeypatch.setattr(remnawave_sync, "_sync_sessions", failing_sessions)
    monkeypatch.setattr(remnawave_sync, "_recovery_probe_loop", record("probe"))
    monkeypatch.setattr(settings, "remnawave_session_sync_enabled", True)
    monkeypatch.setattr(remnawave_sync, "_remnawave_circuit_open", False)
    monkeypatch.setattr(remnawave_sync, "_sync_in_progress", False)

    try:
        with caplog.at_level("INFO", logger="app.tasks.remnawave_sync"):
            await remnawave_sync.run_remnawave_sync()
    finally:
        await remnawave_sync.stop_recovery_probe()

    assert "Remnawave circuit opened: step=session sync kind=timeout error=ReadTimeout" in caplog.text
    assert "Hourly Remnawave sync complete" not in caplog.text


async def test_non_get_transport_failure_is_logged_with_kind(monkeypatch, caplog):
    async def failing_post(path, **kwargs):
        raise httpx.ConnectTimeout("")

    with caplog.at_level("WARNING", logger="app.services.remnawave"):
        with pytest.raises(httpx.ConnectTimeout):
            await remnawave._request_once(failing_post, "POST", "/connections/by-node/node-a")

    assert "Remnawave request failed: method=POST path=/connections/by-node/node-a" in caplog.text
    assert "kind=timeout attempts=1" in caplog.text
    error = remnawave._unavailable(httpx.ConnectTimeout(""))
    assert (str(error), error.kind) == ("ConnectTimeout", "timeout")


async def test_node_connections_result_uses_job_id_path_and_maps_missing_job(monkeypatch):
    requested: list[str] = []

    class FakeClient:
        async def get(self, path):
            requested.append(path)
            return httpx.Response(404, json={"errorCode": "A218", "message": "Job result fetch failed or job not found"})

    with pytest.raises(remnawave.RemnawaveJobNotFound):
        await remnawave.get_node_connections_result("job-77", client=FakeClient())
    assert requested == ["/connections/by-node/job-77"]


async def test_node_connections_job_creation_failure_is_not_an_outage(monkeypatch):
    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, path):
            return httpx.Response(500, json={"errorCode": "A217", "message": "Job creation failed"})

    monkeypatch.setattr(remnawave, "_client", lambda: FakeClient())

    with pytest.raises(remnawave.RemnawaveError) as exc_info:
        await remnawave.trigger_fetch_node_connections("node-a")
    assert not isinstance(exc_info.value, remnawave.RemnawaveUnavailable)


# ─── Bulk pull: snapshot application ────────────────────────────────────────


async def test_bulk_pull_skips_rows_locked_by_another_transaction(db, make_user, monkeypatch):
    locked = await make_user(telegram_id=910200001, remnawave_numeric_id=601, traffic_used_bytes=1)
    free = await make_user(telegram_id=910200002, remnawave_numeric_id=602, traffic_used_bytes=1)
    _patch_bulk(monkeypatch, [
        _rw_user(id=601, shortUuid="a601", userTraffic={"usedTrafficBytes": 5000}),
        _rw_user(id=602, shortUuid="a602", userTraffic={"usedTrafficBytes": 7000}),
    ])

    other_factory = async_sessionmaker(db.bind, expire_on_commit=False, class_=AsyncSession)
    async with other_factory() as other:
        await other.execute(select(User).where(User.id == locked.id).with_for_update())
        await asyncio.wait_for(_bulk_pull(db), timeout=10)
        await other.rollback()

    await db.refresh(locked)
    await db.refresh(free)
    assert locked.traffic_used_bytes == 1
    assert free.traffic_used_bytes == 7000

    await _bulk_pull(db)
    await db.refresh(locked)
    assert locked.traffic_used_bytes == 5000


async def test_bulk_pull_keeps_local_changes_made_after_the_snapshot(db, make_user, monkeypatch):
    user = await make_user(
        telegram_id=910200003, remnawave_numeric_id=603, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=30),
    )
    renewed_until = datetime.now(timezone.utc) + timedelta(days=60)
    snapshot = [_rw_user(id=603, shortUuid="a603", expireAt=(datetime.now(timezone.utc) + timedelta(days=30)).isoformat())]

    async def fake_iter_all_users(size=1000):
        user.subscription_expires_at = renewed_until
        await db.commit()
        yield snapshot

    monkeypatch.setattr(remnawave_sync.remnawave, "iter_all_users", fake_iter_all_users)

    await _bulk_pull(db)
    await db.refresh(user)

    assert abs((user.subscription_expires_at - renewed_until).total_seconds()) < 1


async def test_bulk_pull_keeps_renewal_from_a_transaction_started_before_the_snapshot(db, make_user, monkeypatch):
    user = await make_user(
        telegram_id=910200004, remnawave_numeric_id=604, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=30),
    )
    renewed_until = datetime.now(timezone.utc) + timedelta(days=60)
    snapshot = [_rw_user(id=604, shortUuid="a604", expireAt=(datetime.now(timezone.utc) + timedelta(days=30)).isoformat())]

    other_factory = async_sessionmaker(db.bind, expire_on_commit=False, class_=AsyncSession)
    async with other_factory() as payment_db:
        paying_user = await payment_db.get(User, user.id)

        async def fake_iter_all_users(size=1000):
            paying_user.subscription_expires_at = renewed_until
            await payment_db.commit()
            yield snapshot

        monkeypatch.setattr(remnawave_sync.remnawave, "iter_all_users", fake_iter_all_users)
        await _bulk_pull(db)

    await db.refresh(user)
    assert abs((user.subscription_expires_at - renewed_until).total_seconds()) < 1


async def test_sync_continues_after_bulk_pull_database_failure(monkeypatch, caplog):
    steps: list[str] = []

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def rollback(self):
            steps.append("rollback")

    async def fake_clock(_db):
        return datetime.now(timezone.utc)

    async def fake_create_sync_run(_db, *, cleanup_stale=False):
        steps.append("create_run")
        return uuid4()

    async def fake_cleanup(_db, _run_id):
        steps.append("cleanup")

    async def fake_snapshot(_db, _run_id):
        steps.append("stage")
        return 1

    async def failing_apply(_db, _run_id, _started_at):
        raise RuntimeError("deadlock detected")

    def record(name):
        async def _step(*args, **kwargs):
            steps.append(name)
            return 0
        return _step

    monkeypatch.setattr(remnawave_sync, "AsyncSessionFactory", lambda: FakeSession())
    monkeypatch.setattr(remnawave_sync, "_prune_missing_plan_squads", record("plan_squads"))
    monkeypatch.setattr(remnawave_sync, "_gap_fill_provisioning", record("gap_fill"))
    monkeypatch.setattr(remnawave_sync, "_database_clock", fake_clock)
    monkeypatch.setattr(remnawave_sync, "_create_sync_run", fake_create_sync_run)
    monkeypatch.setattr(remnawave_sync, "_cleanup_sync_run", fake_cleanup)
    monkeypatch.setattr(remnawave_sync, "_stage_panel_snapshot", fake_snapshot)
    monkeypatch.setattr(remnawave_sync, "_apply_panel_snapshot", failing_apply)
    monkeypatch.setattr(remnawave_sync, "_push_plan_drift", record("plan_drift"))
    monkeypatch.setattr(remnawave_sync, "_enforce_ban_status", record("ban"))
    monkeypatch.setattr(remnawave_sync, "_sync_squads", record("squads"))
    monkeypatch.setattr(remnawave_sync, "_sync_hwid_devices", record("hwid"))
    monkeypatch.setattr(remnawave_sync, "_sync_system_stats", record("stats"))
    monkeypatch.setattr(remnawave_sync, "_sync_sessions", record("sessions"))
    monkeypatch.setattr(settings, "remnawave_session_sync_enabled", True)
    monkeypatch.setattr(remnawave_sync, "_remnawave_circuit_open", False)
    monkeypatch.setattr(remnawave_sync, "_sync_in_progress", False)

    with caplog.at_level("ERROR", logger="app.tasks.remnawave_sync"):
        await remnawave_sync.run_remnawave_sync()

    assert steps == [
        "plan_squads", "gap_fill", "create_run", "stage", "rollback", "plan_drift", "ban",
        "squads", "hwid", "stats", "sessions", "cleanup",
    ]
    assert "continuing with the fetched panel snapshot" in caplog.text
