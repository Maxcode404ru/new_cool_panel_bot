from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.config import settings
from app.models import AccountMergeChallenge, AdminBalanceAdjustment, SubscriptionProvisioning, User
from app.schemas.user import UserCreate
from app.services import account_merge, remnawave, remnawave_profiles, user_service
from app.tasks import backup_worker


async def _fake_create(**kwargs):
    numeric_id = kwargs.get("_numeric_id", 700)
    return {
        "id": numeric_id,
        "username": kwargs["username"],
        "shortUuid": kwargs.get("short_uuid") or f"short-{kwargs['username']}",
        "subscriptionUrl": f"https://sub.example.test/get/{kwargs.get('short_uuid') or 'generated'}",
        "status": kwargs["status"],
        "expireAt": kwargs["expire_at"].isoformat(),
        "vlessUuid": kwargs.get("vless_uuid"),
        "trojanPassword": kwargs.get("trojan_password"),
        "ssPassword": kwargs.get("ss_password"),
        "activeInternalSquads": kwargs.get("active_internal_squads") or [],
        "trafficLimitBytes": kwargs.get("traffic_limit_bytes"),
        "hwidDeviceLimit": kwargs.get("hwid_device_limit"),
        "trafficLimitStrategy": kwargs.get("traffic_limit_strategy", "NO_RESET"),
    }


async def test_registration_immediately_creates_disabled_minimal_profile(db, monkeypatch):
    calls = []

    async def fake_create(**kwargs):
        calls.append(kwargs)
        result = await _fake_create(**kwargs)
        result.update({
            "id": 901,
            "username": kwargs["username"],
            "shortUuid": "abc123",
            "vlessUuid": "11111111-1111-4111-8111-111111111111",
            "trojanPassword": "trojan-secret",
            "ssPassword": "ss-secret",
            "subscriptionUrl": "https://sub.example.test/get/abc123",
            "status": "DISABLED",
            "activeInternalSquads": [],
            "trafficLimitStrategy": "NO_RESET",
        })
        return result

    monkeypatch.setattr(remnawave, "create_user", fake_create)
    user, created = await user_service.get_or_create_user(
        db, UserCreate(telegram_id=991001, username="new_user"),
    )

    assert created is True
    assert len(calls) == 1
    call = calls[0]
    assert call["username"] == f"ttx{user.id}"
    assert call["telegram_id"] == 991001
    assert call["status"] == "DISABLED"
    assert call["active_internal_squads"] == []
    assert call["traffic_limit_strategy"] == "NO_RESET"
    assert call["expire_at"] == remnawave_profiles.NO_PLAN_PROFILE_EXPIRE_AT
    assert "traffic_limit_bytes" not in call
    assert "hwid_device_limit" not in call
    assert user.remnawave_numeric_id == 901
    assert user.remnawave_username == f"ttx{user.id}"
    assert user.remnawave_short_uuid == "abc123"
    assert user.subscription_url == "https://sub.example.test/get/abc123"
    assert user.subscription_status == "inactive"
    assert user.subscription_expires_at is None
    assert user.traffic_limit_bytes is None
    snapshot = user.remnawave_profile_snapshot
    assert snapshot["short_uuid"] == "abc123"
    assert snapshot["vless_uuid"] == "11111111-1111-4111-8111-111111111111"
    assert snapshot["trojan_password"] == "trojan-secret"
    assert snapshot["ss_password"] == "ss-secret"
    assert snapshot["status"] == "DISABLED"


async def test_registration_panel_outage_still_creates_db_user(db, monkeypatch, caplog):
    async def unavailable(**kwargs):
        raise remnawave.RemnawaveUnavailable("panel down")

    monkeypatch.setattr(remnawave, "create_user", unavailable)
    user, created = await user_service.get_or_create_user(db, UserCreate(telegram_id=991002))

    assert created is True
    assert user.remnawave_numeric_id is None
    assert user.subscription_status == "inactive"
    assert user.subscription_expires_at is None
    assert "panel down" not in caplog.text


async def test_existing_plan_purchase_preserves_snapshot_and_shares_credentials_on_recreate(
    db, make_user, monkeypatch,
):
    from decimal import Decimal
    from app.models import Plan

    plan = Plan(
        name="pro-lifecycle", short_name="pro", price=Decimal("100.00"), duration_days=30,
        plan_type="periodic", name_ru="Pro", name_en="Pro", device_limit_default=3,
        traffic_limit_bytes=1024, squad_ids=[],
    )
    db.add(plan)
    await db.commit()
    user = await make_user(telegram_id=991003)

    calls = []

    async def create_profile(**kwargs):
        calls.append(kwargs)
        return await _fake_create(**kwargs)

    async def update_missing(**kwargs):
        raise remnawave.RemnawaveNotFound("gone")

    monkeypatch.setattr(remnawave, "create_user", create_profile)
    monkeypatch.setattr(remnawave, "update_user", update_missing)
    user.remnawave_profile_snapshot = {
        "username": "ttxold", "short_uuid": "keep-me",
        "vless_uuid": "22222222-2222-4222-8222-222222222222",
        "trojan_password": "old-trojan", "ss_password": "old-ss",
        "status": "DISABLED",
    }
    await db.commit()
    await user_service.provision_remnawave(
        db, user, expire_at=datetime.now(timezone.utc) + timedelta(days=30),
        traffic_limit_bytes=plan.traffic_limit_bytes, plan=plan,
    )

    assert calls
    kwargs = calls[0]
    assert kwargs["short_uuid"] == "keep-me"
    assert kwargs["vless_uuid"] == "22222222-2222-4222-8222-222222222222"
    assert kwargs["trojan_password"] == "old-trojan"
    assert kwargs["ss_password"] == "old-ss"


async def test_restore_recreates_missing_profiles_in_ascending_id_order(db, monkeypatch):
    now = datetime.now(timezone.utc)
    future = now + timedelta(days=30)
    users = [
        User(
            id=1, telegram_id=991101, referral_code="RESTORE001", subscription_status="active",
            subscription_expires_at=future,
            remnawave_profile_snapshot={
                "username": "ttx1", "short_uuid": "sub-path-1",
                "vless_uuid": "33333333-3333-4333-8333-333333333333",
                "trojan_password": "trojan-1", "ss_password": "ss-1",
                "status": "ACTIVE", "expire_at": future.isoformat(),
                "active_internal_squads": ["squad-a"],
                "hwid_device_limit": 4, "traffic_limit_bytes": 2048,
                "traffic_limit_strategy": "MONTH", "tag": "PAID",
                "description": "original description",
            },
        ),
        User(
            id=2, telegram_id=991102, referral_code="RESTORE002",
            remnawave_profile_snapshot={
                "username": "ttx2", "short_uuid": "sub-path-2", "status": "DISABLED",
                "expire_at": remnawave_profiles.NO_PLAN_PROFILE_EXPIRE_AT.isoformat(),
                "active_internal_squads": [],
            },
        ),
        User(id=3, telegram_id=991103, referral_code="RESTORE003"),
        User(
            id=10, telegram_id=991110, referral_code="RESTORE010", subscription_status="active",
            subscription_expires_at=future,
        ),
        User(
            id=4, telegram_id=991104, referral_code="RESTORE004",
            merged_into_user_id=1,
        ),
    ]
    db.add_all(users)
    await db.commit()

    calls = []

    async def fake_create(**kwargs):
        calls.append((kwargs["username"], kwargs))
        result = await _fake_create(**kwargs)
        result.update({
            "id": 500 + len(calls),
            "username": kwargs["username"],
            "shortUuid": kwargs.get("short_uuid") or f"generated-{len(calls)}",
            "subscriptionUrl": f"https://sub.example.test/get/{kwargs.get('short_uuid') or len(calls)}",
            "status": kwargs["status"],
        })
        return result

    monkeypatch.setattr(remnawave, "create_user", fake_create)
    created = await remnawave_profiles.restore_missing_profiles(
        db, panel_index={"id": {}, "username": {}, "short_uuid": {}},
    )

    assert created == 4
    assert [name for name, _ in calls] == ["ttx1", "ttx2", "ttx3", "ttx10"]
    first = calls[0][1]
    assert first["short_uuid"] == "sub-path-1"
    assert first["vless_uuid"] == "33333333-3333-4333-8333-333333333333"
    assert first["trojan_password"] == "trojan-1"
    assert first["ss_password"] == "ss-1"
    assert first["active_internal_squads"] == ["squad-a"]
    assert first["hwid_device_limit"] == 4
    assert first["traffic_limit_bytes"] == 2048
    assert first["traffic_limit_strategy"] == "MONTH"
    assert first["description"] == "original description"
    assert first["tag"] == "PAID"
    second = calls[1][1]
    assert second["status"] == "DISABLED"
    assert second["active_internal_squads"] == []
    assert second["short_uuid"] == "sub-path-2"
    third = calls[2][1]
    assert third["status"] == "DISABLED"
    assert third["active_internal_squads"] == []
    assert "traffic_limit_bytes" not in third and "hwid_device_limit" not in third
    fourth = calls[3][1]
    assert fourth["status"] == "ACTIVE"

    await db.refresh(users[0])
    assert users[0].remnawave_numeric_id == 501
    assert users[0].remnawave_short_uuid == "sub-path-1"
    await db.refresh(users[1])
    assert users[1].remnawave_numeric_id == 502
    merged = await db.get(User, 4)
    assert merged.remnawave_numeric_id is None


async def test_restore_adopts_existing_remote_profile_by_username_or_short_uuid(db, make_user, monkeypatch):
    user = await make_user(telegram_id=991120, remnawave_numeric_id=999, remnawave_short_uuid="saved-key")
    remote = {
        "id": 55, "username": f"ttx{user.id}", "telegramId": 991120,
        "shortUuid": "saved-key",
        "subscriptionUrl": "https://sub.example.test/get/saved-key", "status": "DISABLED",
        "expireAt": remnawave_profiles.NO_PLAN_PROFILE_EXPIRE_AT.isoformat(),
    }
    calls = []

    async def fake_create(**kwargs):
        calls.append(kwargs)
        raise AssertionError("existing profile must be adopted, not created")

    monkeypatch.setattr(remnawave, "create_user", fake_create)
    created = await remnawave_profiles.restore_missing_profiles(
        db, panel_index={"id": {}, "username": {remote["username"]: remote}, "short_uuid": {}},
    )
    assert created == 0 and calls == []
    await db.refresh(user)
    assert user.remnawave_numeric_id == 55
    assert user.remnawave_short_uuid == "saved-key"
    assert user.subscription_url == "https://sub.example.test/get/saved-key"


async def test_backup_sync_pulls_subscription_path_and_credentials(db, make_user, monkeypatch):
    user = await make_user(telegram_id=991130, remnawave_numeric_id=8801)
    raw = {
        "id": 8801, "username": f"ttx{user.id}", "telegramId": 991130,
        "shortUuid": "backup-short", "subscriptionUrl": "https://sub.example.test/get/backup-short",
        "vlessUuid": "44444444-4444-4444-8444-444444444444",
        "trojanPassword": "backup-trojan", "ssPassword": "backup-ss",
        "status": "DISABLED", "expireAt": remnawave_profiles.NO_PLAN_PROFILE_EXPIRE_AT.isoformat(),
        "activeInternalSquads": [], "description": "desc",
    }

    async def fake_iter_all_users(size=500):
        yield [raw]

    monkeypatch.setattr(remnawave, "iter_all_users", fake_iter_all_users)
    updated = await remnawave_profiles.sync_remnawave_profiles_for_backup(db)
    assert updated == 1
    await db.refresh(user)
    assert user.remnawave_short_uuid == "backup-short"
    assert user.subscription_url == "https://sub.example.test/get/backup-short"
    assert user.subscription_status == "inactive"
    assert user.subscription_expires_at is None
    snapshot = user.remnawave_profile_snapshot
    assert snapshot["short_uuid"] == "backup-short"
    assert snapshot["vless_uuid"] == "44444444-4444-4444-8444-444444444444"
    assert snapshot["trojan_password"] == "backup-trojan"
    assert snapshot["ss_password"] == "backup-ss"


async def test_backup_worker_syncs_before_dump_and_keeps_backup_on_sync_failure(
    tmp_path, monkeypatch,
):
    recovery = tmp_path / "backups"
    logs = tmp_path / "logs"
    staging = tmp_path / "staging"
    staging.mkdir()
    logs.mkdir()
    monkeypatch.setattr(backup_worker, "RECOVERY_DIR", recovery)
    monkeypatch.setattr(backup_worker, "LOG_DIR", logs)
    monkeypatch.setattr(backup_worker, "LOG_ARCHIVE_DIR", logs / "archive")
    monkeypatch.setattr(backup_worker, "STAGING_DIR", staging)

    async def configuration():
        return backup_worker.Configuration(3, 6, False, False, "", "password", ())

    monkeypatch.setattr(backup_worker, "_configuration", configuration)
    order = []

    async def sync_profiles(_db):
        order.append("sync")
        return 7

    def create_backup(**kwargs):
        order.append("dump")
        kwargs["destination"].write_bytes(b"synthetic")

    monkeypatch.setattr(remnawave_profiles, "sync_remnawave_profiles_for_backup", sync_profiles)
    monkeypatch.setattr(backup_worker, "create_recovery_backup", create_backup)
    filename, results = await backup_worker._execute("9" * 32, "recovery")
    assert order == ["sync", "dump"]
    assert results["remnawave_sync"] == {"ok": True, "profiles": 7}
    assert (recovery / filename).read_bytes() == b"synthetic"

    async def failing_sync(_db):
        order.append("sync-failed")
        raise RuntimeError("panel down")

    order.clear()
    monkeypatch.setattr(remnawave_profiles, "sync_remnawave_profiles_for_backup", failing_sync)
    filename, results = await backup_worker._execute("8" * 32, "recovery")
    assert order == ["sync-failed", "dump"]
    assert results["remnawave_sync"] == {"ok": False, "error": "RuntimeError"}
    assert (recovery / filename).exists()


async def test_admin_delete_removes_remnawave_profile_and_local_user(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    async def quiet(*args, **kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", quiet)
    admin = await make_user(telegram_id=991140)
    target = await make_user(telegram_id=991141, remnawave_numeric_id=4477)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    deleted = []

    async def fake_delete(remnawave_id):
        deleted.append(remnawave_id)
        return True

    monkeypatch.setattr(remnawave, "delete_user", fake_delete)
    response = await client.delete(f"/api/admin/users/{target.id}", headers=cabinet_auth(admin))
    assert response.status_code == 200
    assert deleted == [4477]
    assert await db.get(User, target.id) is None


async def test_merge_allows_default_profile_and_queues_secondary_remote_cleanup(
    db, make_user, monkeypatch,
):
    deleted = []

    async def fake_delete(remnawave_id):
        deleted.append(remnawave_id)
        return True

    monkeypatch.setattr(remnawave, "delete_user", fake_delete)
    canonical = await make_user(telegram_id=991150, remnawave_numeric_id=61, remnawave_short_uuid="canon")
    secondary = await make_user(remnawave_numeric_id=62, remnawave_short_uuid="second")
    token = await account_merge.create_merge_challenge(db, canonical, secondary, "discord")
    await account_merge.execute_merge(db, token, caller_user_id=canonical.id)

    await db.refresh(canonical)
    await db.refresh(secondary)
    assert canonical.merged_into_user_id is None
    assert secondary.merged_into_user_id == canonical.id
    assert secondary.remnawave_numeric_id is None
    assert secondary.remnawave_short_uuid is None
    assert secondary.subscription_url is None
    assert deleted == []
    from app.models import RemnawaveProfileCleanupJob
    from sqlalchemy import select

    job = await db.scalar(select(RemnawaveProfileCleanupJob))
    assert job is not None
    assert job.remnawave_profile_id == 62
    assert job.status == "pending"


async def test_restore_preserves_limited_expired_and_forces_planless_disabled(db, make_user):
    future = datetime.now(timezone.utc) + timedelta(days=30)
    limited = await make_user(
        telegram_id=991160, current_plan_name="limited-plan",
        subscription_status="active", subscription_expires_at=future,
    )
    limited.remnawave_profile_snapshot = {
        "username": f"ttx{limited.id}", "status": "LIMITED",
        "expire_at": future.isoformat(), "active_internal_squads": ["squad-a"],
    }
    await db.commit()
    kwargs = await remnawave_profiles.build_restore_create_kwargs(db, limited)
    assert kwargs["status"] == "LIMITED"
    assert kwargs["active_internal_squads"] == ["squad-a"]

    expired = await make_user(
        telegram_id=991161, current_plan_name="expired-plan",
        subscription_status="expired", subscription_expires_at=future - timedelta(days=10),
    )
    expired.remnawave_profile_snapshot = {
        "username": f"ttx{expired.id}", "status": "EXPIRED",
        "expire_at": (future - timedelta(days=10)).isoformat(),
        "active_internal_squads": ["squad-b"],
    }
    await db.commit()
    kwargs = await remnawave_profiles.build_restore_create_kwargs(db, expired)
    assert kwargs["status"] == "EXPIRED"

    planless = await make_user(telegram_id=991162, subscription_status="active")
    planless.remnawave_profile_snapshot = {
        "username": f"ttx{planless.id}", "status": "ACTIVE",
        "expire_at": future.isoformat(), "active_internal_squads": ["squad-a"],
        "hwid_device_limit": 4, "traffic_limit_bytes": 2048,
    }
    await db.commit()
    kwargs = await remnawave_profiles.build_restore_create_kwargs(db, planless)
    assert kwargs["status"] == "DISABLED"
    assert kwargs["active_internal_squads"] == []


async def test_restore_rejects_unowned_username_and_short_uuid_matches(db, make_user, monkeypatch):
    user = await make_user(telegram_id=991170)
    username = f"ttx{user.id}"
    unowned = {
        "id": 66, "username": username, "telegramId": 999999, "shortUuid": "stolen-key",
        "subscriptionUrl": "https://sub.example.test/get/stolen-key", "status": "ACTIVE",
        "expireAt": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
    }

    async def fake_create(**kwargs):
        raise remnawave.RemnawaveUsernameTaken("taken")

    async def fake_find(username_arg):
        assert username_arg == username
        return unowned

    monkeypatch.setattr(remnawave, "create_user", fake_create)
    monkeypatch.setattr(remnawave, "find_user_by_username", fake_find)
    created = await remnawave_profiles.restore_missing_profiles(
        db,
        panel_index={"id": {}, "username": {username: unowned}, "short_uuid": {"stolen-key": unowned}},
    )

    assert created == 0
    await db.refresh(user)
    assert user.remnawave_numeric_id is None
    assert user.subscription_url is None
    assert user.remnawave_profile_snapshot is None


async def test_backup_sync_skips_remote_profile_with_conflicting_contact(db, make_user, monkeypatch):
    user = await make_user(telegram_id=991171, remnawave_numeric_id=8802)
    raw = {
        "id": 8802, "username": f"ttx{user.id}", "telegramId": 123456,
        "shortUuid": "wrong-short", "subscriptionUrl": "https://sub.example.test/get/wrong-short",
        "status": "ACTIVE",
    }

    async def fake_iter_all_users(size=500):
        yield [raw]

    monkeypatch.setattr(remnawave, "iter_all_users", fake_iter_all_users)
    updated = await remnawave_profiles.sync_remnawave_profiles_for_backup(db)
    assert updated == 0
    await db.refresh(user)
    assert user.remnawave_short_uuid is None
    assert user.subscription_url is None
    assert user.remnawave_profile_snapshot is None


async def test_restore_skips_user_with_open_subscription_delivery_intent(db, make_user, monkeypatch):
    user = await make_user(telegram_id=991172)
    db.add(SubscriptionProvisioning(
        user_id=user.id, status="prepared", baseline={}, entitlement={}, request_snapshot={},
    ))
    await db.commit()
    calls = []

    async def fake_create(**kwargs):
        calls.append(kwargs)
        raise AssertionError("restore must not create while a delivery intent is open")

    monkeypatch.setattr(remnawave, "create_user", fake_create)
    created = await remnawave_profiles.restore_missing_profiles(
        db, panel_index={"id": {}, "username": {}, "short_uuid": {}},
    )
    assert created == 0 and calls == []


async def test_paid_panel_delivery_adopts_owned_profile_on_username_collision(monkeypatch):
    from app.services.user.provisioning import RemnawavePush, send_remnawave_push

    expire_at = datetime.now(timezone.utc) + timedelta(days=30)
    existing = {
        "id": 700, "username": "ttx77", "telegramId": 991173, "shortUuid": "keep-key",
        "subscriptionUrl": "https://sub.example.test/get/keep-key",
        "status": "DISABLED", "expireAt": expire_at.isoformat(),
        "activeInternalSquads": [], "hwidDeviceLimit": 0,
    }
    calls = []

    async def fake_create(**kwargs):
        raise remnawave.RemnawaveUsernameTaken("taken")

    async def fake_find(username):
        assert username == "ttx77"
        return existing

    async def fake_update(**kwargs):
        calls.append(kwargs)
        return {**existing, "status": kwargs["status"], "expireAt": kwargs["expire_at"].isoformat(),
                "activeInternalSquads": kwargs.get("active_internal_squads", []),
                "hwidDeviceLimit": kwargs.get("hwid_device_limit"),
                "trafficLimitBytes": kwargs.get("traffic_limit_bytes")}

    monkeypatch.setattr(remnawave, "create_user", fake_create)
    monkeypatch.setattr(remnawave, "find_user_by_username", fake_find)
    monkeypatch.setattr(remnawave, "update_user", fake_update)
    push = RemnawavePush(
        username="ttx77", telegram_id=991173, email=None, expire_at=expire_at,
        traffic_limit_bytes=1024,
        fields={
            "traffic_limit_strategy": "NO_RESET", "hwid_device_limit": 3,
            "active_internal_squads": ["squad-a"], "description": "desc", "tag": "PAID",
        },
        plan=None, short_uuid="keep-key", status="ACTIVE",
    )
    result = await send_remnawave_push(
        SimpleNamespace(id=77, remnawave_numeric_id=None, telegram_id=991173, is_banned=False),
        push,
    )
    assert result.rw_user["id"] == 700
    assert calls and calls[0]["remnawave_id"] == 700
    assert calls[0]["status"] == "ACTIVE"
    assert calls[0]["active_internal_squads"] == ["squad-a"]


async def test_paid_panel_delivery_rejects_unowned_profile_collision(monkeypatch):
    from app.services.user.provisioning import RemnawavePush, send_remnawave_push

    expire_at = datetime.now(timezone.utc) + timedelta(days=30)
    existing = {
        "id": 701, "username": "ttx78", "telegramId": 999999, "shortUuid": "other-key",
        "status": "DISABLED",
    }
    update_calls = []

    async def fake_create(**kwargs):
        raise remnawave.RemnawaveUsernameTaken("taken")

    async def fake_find(username):
        return existing

    async def fake_update(**kwargs):
        update_calls.append(kwargs)
        return existing

    monkeypatch.setattr(remnawave, "create_user", fake_create)
    monkeypatch.setattr(remnawave, "find_user_by_username", fake_find)
    monkeypatch.setattr(remnawave, "update_user", fake_update)
    push = RemnawavePush(
        username="ttx78", telegram_id=991174, email=None, expire_at=expire_at,
        traffic_limit_bytes=None, fields={}, plan=None, short_uuid="keep-key", status="ACTIVE",
    )
    with pytest.raises(remnawave.RemnawaveUsernameTaken):
        await send_remnawave_push(
            SimpleNamespace(id=78, remnawave_numeric_id=None, telegram_id=991174, is_banned=False),
            push,
        )
    assert update_calls == []


async def test_external_registration_links_verified_email_before_initial_profile(db, monkeypatch):
    from app.services.external_auth.providers import NormalizedIdentity

    calls = []

    async def fake_create(**kwargs):
        calls.append(kwargs)
        return await _fake_create(**kwargs)

    monkeypatch.setattr(remnawave, "create_user", fake_create)
    identity = NormalizedIdentity(
        provider="google", provider_subject="oidc-subject-verified",
        email="verified@example.test", email_verified=True, display_name="Verified",
    )
    user = await user_service.create_user_from_external_identity(db, identity)

    assert len(calls) == 1
    assert calls[0]["email"] == "verified@example.test"
    assert calls[0]["telegram_id"] is None
    assert calls[0]["status"] == "DISABLED"
    assert user.remnawave_profile_snapshot["email"] == "verified@example.test"


async def test_admin_delivery_inspection_redacts_vpn_credentials(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    async def quiet(*args, **kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", quiet)
    admin = await make_user(telegram_id=991180)
    target = await make_user(telegram_id=991181)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    snapshot = {
        "kind": "push",
        "username": f"ttx{target.id}",
        "telegram_id": target.telegram_id,
        "vless_uuid": "11111111-1111-4111-8111-111111111111",
        "trojan_password": "secret-trojan",
        "ss_password": "secret-ss",
    }
    pending = {
        **snapshot,
        "trojan_password": "pending-trojan",
        "ss_password": "pending-ss",
    }
    intent = SubscriptionProvisioning(
        user_id=target.id,
        status="reconciliation_required",
        baseline={"_pending_request_snapshot": pending},
        entitlement={},
        request_snapshot=snapshot,
    )
    db.add(intent)
    await db.commit()
    await db.refresh(intent)

    response = await client.get(
        "/api/admin/invoice-reconciliations/subscription-deliveries",
        headers=cabinet_auth(admin),
    )
    assert response.status_code == 200, response.text
    item = next(row for row in response.json() if row["id"] == intent.id)
    for key in ("vless_uuid", "trojan_password", "ss_password"):
        assert key not in item["request_snapshot"]
        assert key not in item["pending_request_snapshot"]
    assert item["request_snapshot"]["username"] == snapshot["username"]
    assert item["pending_request_snapshot"]["username"] == snapshot["username"]

    await db.refresh(intent)
    assert intent.request_snapshot["trojan_password"] == "secret-trojan"
    assert intent.baseline["_pending_request_snapshot"]["ss_password"] == "pending-ss"
