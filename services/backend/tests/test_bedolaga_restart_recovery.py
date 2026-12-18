from datetime import datetime, timezone

from sqlalchemy import select

from app.main import _sweep_interrupted_bedolaga_sessions
from app.models import MigrationItem, MigrationSession, Plan, User
from app.services import user_service
from app.services.bedolaga_migration import runner
from tests.test_bedolaga_runner import (
    _patch_remnawave_find_by_username,
    _rw_response,
    _subscription_snapshot,
)


async def _make_session_in_state(db, status: str, stage: str) -> MigrationSession:
    session = MigrationSession(
        file_sha256="b" * 64, status=status, stage=stage,
        migration_started_at=datetime.now(timezone.utc), config={},
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


async def test_sweep_flips_running_to_stopped(db):
    running = await _make_session_in_state(db, "running", "execute_users")
    await _sweep_interrupted_bedolaga_sessions(db)
    await db.refresh(running)
    assert running.status == "stopped"
    assert running.stage == "execute_users"
    assert running.stopped_at is not None


async def test_sweep_flips_stop_requested_to_stopped(db):
    stop_requested = await _make_session_in_state(db, "stop_requested", "execute_users")
    await _sweep_interrupted_bedolaga_sessions(db)
    await db.refresh(stop_requested)
    assert stop_requested.status == "stopped"
    assert stop_requested.stage == "execute_users"
    assert stop_requested.stopped_at is not None


async def test_sweep_flips_reconciling_to_stopped(db):
    reconciling = await _make_session_in_state(db, "reconciling", "reconcile")
    await _sweep_interrupted_bedolaga_sessions(db)
    await db.refresh(reconciling)
    assert reconciling.status == "stopped"
    assert reconciling.stage == "reconcile"
    assert reconciling.stopped_at is not None


async def test_sweep_leaves_non_active_lock_sessions_untouched(db):
    ready = await _make_session_in_state(db, "ready", "configure")
    await _sweep_interrupted_bedolaga_sessions(db)
    await db.refresh(ready)
    assert ready.status == "ready"
    assert ready.stopped_at is None


async def test_sweep_resets_running_items_to_pending_only_for_swept_sessions(db):
    session = await _make_session_in_state(db, "running", "execute_users")
    other_session = await _make_session_in_state(db, "ready", "configure")

    running_item = MigrationItem(session_id=session.id, source_user_id=1, status="running", snapshot={})
    successful_item = MigrationItem(session_id=session.id, source_user_id=2, status="successful", snapshot={})
    other_running_item = MigrationItem(session_id=other_session.id, source_user_id=3, status="running", snapshot={})
    db.add_all([running_item, successful_item, other_running_item])
    await db.commit()

    await _sweep_interrupted_bedolaga_sessions(db)

    await db.refresh(running_item)
    await db.refresh(successful_item)
    await db.refresh(other_running_item)
    assert running_item.status == "pending"
    assert successful_item.status == "successful"
    assert other_running_item.status == "running"


async def test_sweep_is_a_noop_when_nothing_is_stuck(db):
    result_before = await db.execute(select(MigrationSession))
    assert result_before.scalars().all() == []

    await _sweep_interrupted_bedolaga_sessions(db)


async def test_resumed_item_finds_its_own_prior_remnawave_profile_via_username(db, monkeypatch):
    plan = Plan(
        name="pro2", short_name="pro2", price=100, duration_days=30,
        plan_type="periodic", name_ru="Pro2", name_en="Pro2", device_limit_default=3,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)

    target_user = User(telegram_id=900900001, referral_code="RESTARTREC1", remnawave_numeric_id=None)
    db.add(target_user)
    await db.commit()
    await db.refresh(target_user)

    already_created_remote = _rw_response(id=888, username="ttxvpn_900900001", shortUuid="remnawave-own-random-key")
    _patch_remnawave_find_by_username(monkeypatch, already_created_remote)

    create_calls = {"count": 0}

    async def fake_create_user(**kwargs):
        create_calls["count"] += 1
        return already_created_remote

    async def fake_update_user(**kwargs):
        assert kwargs.get("remnawave_id") == 888
        return _rw_response(id=888, expireAt=kwargs["expire_at"].isoformat() if kwargs.get("expire_at") else None)

    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    sub = _subscription_snapshot(short_uuid_key=None)
    session = await _make_session_in_state(db, "running", "execute_users")
    item = MigrationItem(session_id=session.id, source_user_id=1, status="running", snapshot={})
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner._provision_for_item(db, item, target_user, plan, None, sub, session.migration_started_at)

    await db.refresh(target_user)
    assert target_user.remnawave_numeric_id == 888
    assert create_calls["count"] == 0
    assert item.snapshot["_short_uuid_expectation"] == "pre_existing_target"


async def test_resumed_item_finds_prior_profile_by_persisted_username_after_generator_change(db, monkeypatch):
    target_user = User(
        telegram_id=900900002, referral_code="RESTARTREC2", remnawave_numeric_id=None,
        remnawave_username="ttxvpn_900900002",
    )
    db.add(target_user)
    await db.commit()
    await db.refresh(target_user)
    assert user_service.build_remnawave_username(target_user) != "ttxvpn_900900002"

    already_created_remote = _rw_response(id=889, username="ttxvpn_900900002", shortUuid="k")
    looked_up_usernames: list[str] = []

    async def fake_find(username):
        looked_up_usernames.append(username)
        return already_created_remote

    create_calls = {"count": 0}

    async def fake_create_user(**kwargs):
        create_calls["count"] += 1
        return already_created_remote

    async def fake_update_user(**kwargs):
        return _rw_response(id=889, expireAt=kwargs["expire_at"].isoformat() if kwargs.get("expire_at") else None)

    monkeypatch.setattr("app.services.remnawave.find_user_by_username", fake_find)
    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    sub = _subscription_snapshot(short_uuid_key=None)
    session = await _make_session_in_state(db, "running", "execute_users")
    item = MigrationItem(session_id=session.id, source_user_id=2, status="running", snapshot={})
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner._provision_for_item(db, item, target_user, None, None, sub, session.migration_started_at)

    assert looked_up_usernames == ["ttxvpn_900900002"]
    await db.refresh(target_user)
    assert target_user.remnawave_numeric_id == 889
    assert create_calls["count"] == 0


async def test_fresh_profile_uses_current_generator(db, monkeypatch):
    target_user = User(telegram_id=900900003, referral_code="RESTARTREC3", remnawave_numeric_id=None)
    db.add(target_user)
    await db.commit()
    await db.refresh(target_user)

    looked_up_usernames: list[str] = []

    async def fake_find(username):
        looked_up_usernames.append(username)
        return None

    async def fake_create_user(**kwargs):
        return _rw_response(id=890, username=kwargs["username"], shortUuid="k")

    monkeypatch.setattr("app.services.remnawave.find_user_by_username", fake_find)
    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)

    sub = _subscription_snapshot(short_uuid_key=None)
    session = await _make_session_in_state(db, "running", "execute_users")
    item = MigrationItem(session_id=session.id, source_user_id=3, status="running", snapshot={})
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner._provision_for_item(db, item, target_user, None, None, sub, session.migration_started_at)

    assert looked_up_usernames == [user_service.build_remnawave_username(target_user)]
    await db.refresh(target_user)
    assert target_user.remnawave_username == user_service.build_remnawave_username(target_user)


async def test_resumed_item_migrates_recovered_profile_onto_free_source_key(db, monkeypatch):
    from app.services import remnawave as remnawave_module

    plan = Plan(
        name="pro3", short_name="pro3", price=100, duration_days=30,
        plan_type="periodic", name_ru="Pro3", name_en="Pro3", device_limit_default=3,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)

    target_user = User(telegram_id=900900002, referral_code="RESTARTREC2", remnawave_numeric_id=None)
    db.add(target_user)
    await db.commit()
    await db.refresh(target_user)

    already_created_remote = _rw_response(id=888, username="ttxvpn_900900002", shortUuid="remnawave-own-random-key")
    _patch_remnawave_find_by_username(monkeypatch, already_created_remote)

    async def fake_get_user_by_id(user_id):
        assert user_id == 888
        return already_created_remote

    async def fake_find_by_short_uuid(short_uuid):
        assert short_uuid == "source-original-key"
        return None

    deleted_ids = []

    async def fake_delete_user_for_cleanup(user_id):
        deleted_ids.append(user_id)
        return "deleted"

    async def fake_create_user(**kwargs):
        assert kwargs.get("short_uuid") == "source-original-key"
        return _rw_response(id=889, username="ttxvpn_900900002", shortUuid="source-original-key")

    monkeypatch.setattr(remnawave_module, "get_user_by_id", fake_get_user_by_id)
    monkeypatch.setattr(remnawave_module, "find_user_by_short_uuid", fake_find_by_short_uuid)
    monkeypatch.setattr(remnawave_module, "delete_user_for_cleanup", fake_delete_user_for_cleanup)
    monkeypatch.setattr(remnawave_module, "create_user", fake_create_user)

    sub = _subscription_snapshot(short_uuid_key="source-original-key")
    session = await _make_session_in_state(db, "running", "execute_users")
    item = MigrationItem(session_id=session.id, source_user_id=1, status="running", snapshot={})
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner._provision_for_item(db, item, target_user, plan, None, sub, session.migration_started_at)

    await db.refresh(target_user)
    assert deleted_ids == [888]
    assert target_user.remnawave_numeric_id == 889
    assert target_user.remnawave_short_uuid == "source-original-key"
    assert item.snapshot["_short_uuid_expectation"] == "source"
