from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import LegacyProviderIdentity, MigrationItem, MigrationSession, Plan
from app.services.bedolaga_migration import runner


def _rw_response(**overrides) -> dict:
    base = {
        "id": 555, "username": "twx_test", "shortUuid": "abc123",
        "subscriptionUrl": "https://sub.example.com/get/abc123",
        "status": "ACTIVE", "expireAt": "2027-01-01T00:00:00+00:00", "trafficLimitBytes": None,
        "userTraffic": {},
    }
    base.update(overrides)
    return base


def _patch_remnawave_create(monkeypatch, response=None):
    async def fake_create_user(**kwargs):
        if response is not None:
            return response
        return _rw_response(username=kwargs.get("username", "twx_test"))
    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)


def _patch_remnawave_find_by_username(monkeypatch, result=None):
    async def fake_find(username):
        return result
    monkeypatch.setattr("app.services.remnawave.find_user_by_username", fake_find)


async def _make_session(db, config=None) -> MigrationSession:
    session = MigrationSession(
        file_sha256="a" * 64, status="running", stage="execute_users",
        migration_started_at=datetime.now(timezone.utc), config=config or {},
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


async def _make_plan(db) -> Plan:
    plan = Plan(
        name="pro", short_name="pro", price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru="Pro", name_en="Pro", device_limit_default=3,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    return plan


def _subscription_snapshot(**overrides) -> dict:
    future = (datetime.now(timezone.utc) + timedelta(days=180)).isoformat()
    base = {
        "id": 100, "status": "active", "is_trial": False, "start_date": None, "end_date": future,
        "device_limit": 3, "tariff_id": 10, "autopay_enabled": False, "autopay_period_days": None,
        "short_uuid_key": "abc123", "effective_active": True, "effective_expired": False,
    }
    base.update(overrides)
    return base


def _item(session_id, source_user_id, snapshot, **overrides) -> MigrationItem:
    defaults = dict(session_id=session_id, source_user_id=source_user_id, status="pending", snapshot=snapshot)
    defaults.update(overrides)
    return MigrationItem(**defaults)


async def test_create_telegram_user_with_no_subscription(db, monkeypatch):
    session = await _make_session(db)
    item = _item(session.id, 1, {
        "telegram_id": 900000001, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 12345, "referred_by_id": None,
        "email_verified_provider": None, "source_subscription": None,
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "successful"
    assert item.target_user_id is not None
    from app.models import User
    target = await db.get(User, item.target_user_id)
    assert target.telegram_id == 900000001
    assert target.balance == Decimal("123.45")


async def test_create_non_telegram_user_writes_legacy_identity(db):
    session = await _make_session(db)
    item = _item(session.id, 2, {
        "telegram_id": None, "google_id": None, "yandex_id": None, "discord_id": "72672444",
        "balance_kopeks": 0, "referred_by_id": None,
        "email": "vkvity101@gmail.com", "email_verified_provider": "discord",
        "source_subscription": None,
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "successful"
    from app.models import User
    target = await db.get(User, item.target_user_id)
    assert target.telegram_id is None

    result = await db.execute(select(LegacyProviderIdentity).where(LegacyProviderIdentity.user_id == target.id))
    rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].provider == "discord"
    assert rows[0].email == "vkvity101@gmail.com"
    assert rows[0].email_verified is True


async def test_legacy_identity_duplicate_across_two_source_users_is_a_conflict(db):
    session = await _make_session(db)
    item1 = _item(session.id, 10, {
        "telegram_id": None, "discord_id": "same-legacy-subject", "balance_kopeks": 0,
        "referred_by_id": None, "email_verified_provider": None, "source_subscription": None,
    })
    item2 = _item(session.id, 11, {
        "telegram_id": None, "discord_id": "same-legacy-subject", "balance_kopeks": 0,
        "referred_by_id": None, "email_verified_provider": None, "source_subscription": None,
    })
    db.add_all([item1, item2])
    await db.commit()
    await db.refresh(item1)
    await db.refresh(item2)

    await runner.execute_item(db, session, item1)
    assert item1.status == "successful"

    await runner.execute_item(db, session, item2)
    assert item2.status == "conflict"
    assert item2.error_code == "legacy_provider_identity_duplicate"


async def test_resumed_item_rewriting_same_legacy_identity_is_idempotent(db):
    session = await _make_session(db)
    item = _item(session.id, 20, {
        "telegram_id": None, "discord_id": "resumable-subject", "balance_kopeks": 0,
        "referred_by_id": None, "email_verified_provider": None, "source_subscription": None,
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)
    assert item.status == "successful"

    item.status = "pending"
    await db.commit()
    await runner.execute_item(db, session, item)
    assert item.status == "successful"


async def test_skip_action_makes_no_changes(db):
    session = await _make_session(db)
    item = _item(session.id, 30, {"telegram_id": 900000030, "balance_kopeks": 5000, "source_subscription": None}, existing_user_action="skip")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "skipped"
    assert item.target_user_id is None


async def test_sync_existing_user_replaces_balance_not_adds(db, make_user):
    existing = await make_user(telegram_id=900000040, balance=Decimal("50.00"))
    session = await _make_session(db)
    item = _item(session.id, 40, {
        "telegram_id": 900000040, "balance_kopeks": 20000, "referred_by_id": None,
        "email_verified_provider": None, "source_subscription": None,
    }, target_user_id=existing.id, existing_user_action="sync")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "merged"
    await db.refresh(existing)
    assert existing.balance == Decimal("200.00")


async def test_unmapped_tariff_continues_migration_with_no_plan(db, monkeypatch):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)

    session = await _make_session(db, config={"tariff_mapping": {}})
    item = _item(session.id, 50, {
        "telegram_id": 900000050, "balance_kopeks": 0, "referred_by_id": None,
        "email_verified_provider": None, "source_subscription": _subscription_snapshot(tariff_id=999),
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "successful"
    assert item.error_code is None
    from app.models import User
    target = await db.get(User, item.target_user_id)
    assert target.current_plan_name is None
    assert target.current_plan_period_id is None
    assert target.autopay_enabled is False
    assert target.remnawave_numeric_id is not None
    assert target.planless_migration_pending is True
    assert target.device_limit_override_source == "migration"


async def test_unmapped_tariff_dangling_plan_reference_still_blocks(db):
    session = await _make_session(db, config={"tariff_mapping": {"999": {"plan_id": 999999}}})
    item = _item(session.id, 51, {
        "telegram_id": 900000051, "balance_kopeks": 0, "referred_by_id": None,
        "email_verified_provider": None, "source_subscription": _subscription_snapshot(tariff_id=999),
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "conflict"
    assert item.error_code == "tariff_mapped_to_missing_plan"


async def test_autopay_without_resolved_period_is_disabled_not_blocking(db, monkeypatch):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})

    item = _item(session.id, 60, {
        "telegram_id": 900000060, "balance_kopeks": 0, "referred_by_id": None,
        "email_verified_provider": None, "source_subscription": _subscription_snapshot(tariff_id=10, autopay_enabled=True),
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "successful"
    assert item.error_code is None
    from app.models import User
    target = await db.get(User, item.target_user_id)
    assert target.current_plan_name == plan.name
    assert target.current_plan_period_id is None
    assert target.autopay_enabled is False


async def test_full_provisioning_success_with_mocked_remnawave(db, monkeypatch):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 70, {
        "telegram_id": 900000070, "balance_kopeks": 100000, "referred_by_id": None,
        "email_verified_provider": None, "source_subscription": _subscription_snapshot(tariff_id=10),
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "successful"
    from app.models import User
    target = await db.get(User, item.target_user_id)
    assert target.remnawave_numeric_id == 555
    assert target.remnawave_short_uuid == "abc123"
    assert target.device_limit_override is None
    assert target.device_limit_override_source is None
    assert target.device_addon_count == 0


async def test_short_uuid_owned_by_other_profile_is_a_blocking_conflict_not_silent_fallback(db, monkeypatch):
    from app.services import remnawave as remnawave_module

    async def fake_create_user(**kwargs):
        raise remnawave_module.RemnawaveShortUuidTaken("A020 conflict")

    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)
    _patch_remnawave_find_by_username(monkeypatch, None)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 80, {
        "telegram_id": 900000080, "balance_kopeks": 0, "referred_by_id": None,
        "email_verified_provider": None, "source_subscription": _subscription_snapshot(tariff_id=10),
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "conflict"
    assert item.error_code == "source_short_uuid_owned_by_other_user"
    from app.models import User
    target = await db.get(User, item.target_user_id)
    assert target.remnawave_numeric_id is None


async def test_user_without_identity_provisions_with_fallback_email(db, monkeypatch):
    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 90, {
        "telegram_id": None, "discord_id": None, "google_id": None, "yandex_id": None,
        "balance_kopeks": 5000, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=10),
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)

    _patch_remnawave_create(monkeypatch)
    await runner.execute_item(db, session, item)

    assert item.status == "successful"
    assert item.warning_codes == []
    from app.models import User
    target = await db.get(User, item.target_user_id)
    assert target.balance == Decimal("50.00")
    assert target.remnawave_numeric_id == 555


async def test_long_remnawave_error_message_does_not_crash_recording_the_failure(db, monkeypatch):
    long_message = (
        'update_user [400]: {"statusCode":400,"message":"Validation failed",'
        '"errors":[{"code":"custom","path":["expireAt"],"message":'
        '"Expiration date cannot be in the past"}]}'
    )
    assert len(long_message) > 64

    from app.services import remnawave as remnawave_module

    async def fake_create_user(**kwargs):
        raise remnawave_module.RemnawaveError(long_message)

    monkeypatch.setattr(remnawave_module, "create_user", fake_create_user)
    _patch_remnawave_find_by_username(monkeypatch, None)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 91, {
        "telegram_id": 900000091, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=10),
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "failed"
    assert long_message in item.error_code


async def test_existing_target_short_uuid_is_migrated_to_source_when_free(db, monkeypatch, make_user):
    from app.services import remnawave as remnawave_module

    existing = await make_user(telegram_id=900000095, remnawave_numeric_id=777, remnawave_short_uuid="already-live-key")
    deleted_ids = []

    async def fake_get_user_by_id(user_id):
        assert user_id == 777
        return _rw_response(id=777, shortUuid="already-live-key")

    async def fake_find_by_short_uuid(short_uuid):
        assert short_uuid == "different-source-key"
        return None

    async def fake_delete_user_for_cleanup(user_id):
        deleted_ids.append(user_id)
        return "deleted"

    async def fake_create_user(**kwargs):
        assert kwargs.get("short_uuid") == "different-source-key"
        return _rw_response(id=778, shortUuid="different-source-key")

    monkeypatch.setattr(remnawave_module, "get_user_by_id", fake_get_user_by_id)
    monkeypatch.setattr(remnawave_module, "find_user_by_short_uuid", fake_find_by_short_uuid)
    monkeypatch.setattr(remnawave_module, "delete_user_for_cleanup", fake_delete_user_for_cleanup)
    monkeypatch.setattr(remnawave_module, "create_user", fake_create_user)
    _patch_remnawave_find_by_username(monkeypatch, None)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 95, {
        "telegram_id": 900000095, "balance_kopeks": 0, "referred_by_id": None,
        "email_verified_provider": None, "source_subscription": _subscription_snapshot(tariff_id=10, short_uuid_key="different-source-key"),
    }, target_user_id=existing.id, existing_user_action="sync")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "merged"
    assert deleted_ids == [777]
    await db.refresh(existing)
    assert existing.remnawave_short_uuid == "different-source-key"
    assert existing.remnawave_numeric_id == 778


async def test_existing_target_short_uuid_already_matches_source_is_a_no_op(db, monkeypatch, make_user):
    from app.services import remnawave as remnawave_module

    existing = await make_user(telegram_id=900000096, remnawave_numeric_id=777, remnawave_short_uuid="same-key")

    async def fake_get_user_by_id(user_id):
        return _rw_response(id=777, shortUuid="same-key")

    async def fake_update_user(**kwargs):
        return _rw_response(id=777, shortUuid="same-key")

    async def fail_if_called(*args, **kwargs):
        raise AssertionError("no delete/create/ownership-scan should happen when the key already matches")

    monkeypatch.setattr(remnawave_module, "get_user_by_id", fake_get_user_by_id)
    monkeypatch.setattr(remnawave_module, "update_user", fake_update_user)
    monkeypatch.setattr(remnawave_module, "delete_user_for_cleanup", fail_if_called)
    monkeypatch.setattr(remnawave_module, "create_user", fail_if_called)
    monkeypatch.setattr(remnawave_module, "find_user_by_short_uuid", fail_if_called)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 96, {
        "telegram_id": 900000096, "balance_kopeks": 0, "referred_by_id": None,
        "email_verified_provider": None, "source_subscription": _subscription_snapshot(tariff_id=10, short_uuid_key="same-key"),
    }, target_user_id=existing.id, existing_user_action="sync")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "merged"
    await db.refresh(existing)
    assert existing.remnawave_numeric_id == 777


async def test_referrals_pass_assigns_structural_edge(db):
    session = await _make_session(db)
    referrer_item = _item(session.id, 1, {"telegram_id": 900000101, "balance_kopeks": 0, "referred_by_id": None, "source_subscription": None}, status="successful")
    db.add(referrer_item)
    await db.commit()
    await db.refresh(referrer_item)
    from app.services import user_service
    from app.schemas.user import UserCreate
    referrer_user, _ = await user_service.get_or_create_user(db, UserCreate(telegram_id=900000101))
    referrer_item.target_user_id = referrer_user.id
    await db.commit()

    referred_item = _item(session.id, 2, {"telegram_id": 900000102, "balance_kopeks": 0, "referred_by_id": 1, "source_subscription": None}, status="successful")
    db.add(referred_item)
    await db.commit()
    await db.refresh(referred_item)
    referred_user, _ = await user_service.get_or_create_user(db, UserCreate(telegram_id=900000102))
    referred_item.target_user_id = referred_user.id
    await db.commit()

    await runner.run_referrals_pass(db, session)

    await db.refresh(referred_user)
    assert referred_user.referred_by_id == referrer_user.id
    assert referred_user.was_referred is True


async def test_referrals_pass_is_idempotent_on_rerun(db):
    session = await _make_session(db)
    from app.services import user_service
    from app.schemas.user import UserCreate

    referrer_user, _ = await user_service.get_or_create_user(db, UserCreate(telegram_id=900000201))
    referred_user, _ = await user_service.get_or_create_user(db, UserCreate(telegram_id=900000202))

    referrer_item = _item(session.id, 1, {"referred_by_id": None, "source_subscription": None}, status="successful", target_user_id=referrer_user.id)
    referred_item = _item(session.id, 2, {"referred_by_id": 1, "source_subscription": None}, status="successful", target_user_id=referred_user.id)
    db.add_all([referrer_item, referred_item])
    await db.commit()

    await runner.run_referrals_pass(db, session)
    await runner.run_referrals_pass(db, session)

    await db.refresh(referred_user)
    assert referred_user.referred_by_id == referrer_user.id


async def test_ambiguous_panel_provisioning_fails_item_instead_of_marking_successful(db, monkeypatch):
    from app.services import remnawave as remnawave_module

    async def unavailable(*args, **kwargs):
        raise remnawave_module.RemnawaveUnavailable("panel timeout")

    monkeypatch.setattr(runner.user_service, "provision_remnawave", unavailable)
    monkeypatch.setattr(runner, "_REMNAWAVE_MIGRATION_RETRY_DELAYS_SECONDS", [])
    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 71, {
        "telegram_id": 900000071, "balance_kopeks": 100000, "referred_by_id": None,
        "email_verified_provider": None, "source_subscription": _subscription_snapshot(tariff_id=10),
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)

    assert item.status == "failed"
    assert (item.error_code or "").startswith("remnawave_unavailable_after_retries")


async def test_existing_profile_squad_rejection_fails_item_and_restores_target(db, make_user, monkeypatch):
    from app.services import remnawave as remnawave_module

    plan = await _make_plan(db)
    old_expiry = datetime.now(timezone.utc) + timedelta(days=5)
    addon_expiry = datetime.now(timezone.utc) + timedelta(days=5)
    target = await make_user(
        telegram_id=900000072, remnawave_numeric_id=888,
        remnawave_username="ttxvpn_900000072",
        remnawave_short_uuid="abc123",
        subscription_url="https://sub.example.com/old",
        balance=Decimal("50.00"),
        subscription_status="active", subscription_expires_at=old_expiry,
        current_plan_name="legacy", current_plan_period_id=None,
        autopay_enabled=True, planless_migration_pending=False,
        device_limit_override=7, device_limit_override_permanent=True,
        device_limit_override_source="admin",
        device_addon_count=2, device_addon_expires_at=addon_expiry,
        traffic_limit_override_bytes=1234, traffic_limit_override_permanent=True,
        traffic_limit_override_source="admin",
    )
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 72, {
        "telegram_id": 900000072, "google_id": "legacy-google-72",
        "email": "old@example.com", "email_verified_provider": "google",
        "balance_kopeks": 12345, "referred_by_id": None,
        "source_subscription": _subscription_snapshot(
            tariff_id=10, short_uuid_key="abc123", device_limit=5, autopay_enabled=False,
        ),
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)
    original_snapshot = dict(item.snapshot)

    async def get_user(remnawave_id):
        return _rw_response(id=888, shortUuid="abc123", status="ACTIVE")

    async def rejected(**kwargs):
        raise remnawave_module.RemnawaveSquadNotFound("missing squad")

    async def quiet(*args, **kwargs):
        return None

    monkeypatch.setattr("app.services.remnawave.get_user_by_id", get_user)
    monkeypatch.setattr("app.services.remnawave.update_user", rejected)
    monkeypatch.setattr("app.services.user.provisioning._auto_disable_plan_for_squad_failure", quiet)
    await runner.execute_item(db, session, item)
    await db.refresh(target)

    assert item.status == "failed"
    assert (item.error_code or "").startswith("remnawave_error")
    assert target.balance == Decimal("50.00")
    assert target.subscription_status == "active"
    assert target.subscription_expires_at == old_expiry
    assert target.current_plan_name == "legacy"
    assert target.current_plan_period_id is None
    assert target.autopay_enabled is True
    assert target.planless_migration_pending is False
    assert target.device_limit_override == 7
    assert target.device_limit_override_permanent is True
    assert target.device_limit_override_source == "admin"
    assert target.device_addon_count == 2
    assert target.device_addon_expires_at == addon_expiry
    assert target.traffic_limit_override_bytes == 1234
    assert target.traffic_limit_override_source == "admin"
    assert target.remnawave_numeric_id == 888
    identities = (await db.scalars(select(LegacyProviderIdentity).where(
        LegacyProviderIdentity.user_id == target.id,
    ))).all()
    assert identities == []
    assert item.snapshot == original_snapshot
    assert item.target_user_id is None


async def test_ambiguous_migration_admin_retry_rejection_restores_target_baseline(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.config import settings
    from app.models import Payment, SubscriptionProvisioning, SubscriptionSegment, User
    from app.services import panel_delivery, user_service
    from app.services import remnawave as remnawave_module
    from app.services.subscription_segments import snapshot_segments_raw

    monkeypatch.setattr(runner, "_REMNAWAVE_MIGRATION_RETRY_DELAYS_SECONDS", [0, 0])
    plan = await _make_plan(db)
    admin = await make_user(telegram_id=900000073)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    now = datetime.now(timezone.utc)
    old_expiry = now + timedelta(days=5)
    target = await make_user(
        telegram_id=900000074, remnawave_numeric_id=950,
        remnawave_username="ttxvpn_900000074", remnawave_short_uuid="abcdef",
        subscription_url="https://sub.example.com/get/abcdef",
        balance=Decimal("50.00"), subscription_status="active",
        subscription_expires_at=old_expiry, current_plan_name="legacy",
        current_plan_period_id=None, autopay_enabled=True,
        planless_migration_pending=False,
        device_limit_override=6, device_limit_override_permanent=True,
        device_limit_override_source="admin", device_addon_count=1,
        device_addon_expires_at=old_expiry,
        subscription_segments_accounted_at=now - timedelta(hours=1),
    )
    db.add(SubscriptionSegment(
        user_id=target.id, position=0, remaining_seconds=5 * 86400, origin="personal",
    ))
    await db.commit()
    await db.refresh(target)
    segments_before = await snapshot_segments_raw(db, target.id)
    expected_username = user_service.build_remnawave_username(target)

    session = await _make_session(
        db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}},
    )
    item = _item(session.id, 73, {
        "telegram_id": 900000074, "google_id": "migration-google-73",
        "email": "migration@example.com", "email_verified_provider": "google",
        "balance_kopeks": 100000, "referred_by_id": None,
        "source_subscription": _subscription_snapshot(
            tariff_id=10, short_uuid_key=None, autopay_enabled=False,
        ),
    }, target_user_id=target.id, existing_user_action="sync")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    calls = {"update": 0}

    async def update_user(**kwargs):
        calls["update"] += 1
        if calls["update"] == 1:
            raise remnawave_module.RemnawaveUnavailable("panel timeout")
        raise remnawave_module.RemnawaveError("confirmed validation failure")

    async def find_user(username):
        assert username == expected_username
        return {
            "id": 950, "username": expected_username, "shortUuid": "abcdef",
            "subscriptionUrl": "https://sub.example.com/get/abcdef",
        }

    monkeypatch.setattr(remnawave_module, "update_user", update_user)
    monkeypatch.setattr(remnawave_module, "find_user_by_username", find_user)

    await runner.execute_item(db, session, item)
    assert item.status == "failed"
    assert (item.error_code or "").startswith("remnawave_reconciliation_required")
    intent = await db.scalar(select(SubscriptionProvisioning).where(
        SubscriptionProvisioning.user_id == target.id,
        SubscriptionProvisioning.status == "reconciliation_required",
    ))
    assert intent is not None
    assert calls["update"] == 1
    await db.refresh(target)
    assert target.balance == Decimal("1000.00")
    assert target.current_plan_name == plan.name

    response = await client.post(
        f"/api/admin/invoice-reconciliations/subscription-deliveries/{intent.id}/resolve",
        headers=cabinet_auth(admin),
        json={"action": "retry", "confirmed_remote_state": True},
    )
    assert response.status_code == 200, response.text
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    with pytest.raises(remnawave_module.RemnawaveError):
        await panel_delivery.dispatch_panel_delivery(intent.id, session_factory=factory)
    assert calls["update"] == 2

    await db.refresh(target)
    latest_intent = await db.scalar(select(SubscriptionProvisioning).where(
        SubscriptionProvisioning.id == intent.id,
    ).execution_options(populate_existing=True))
    assert latest_intent.status == "failed"
    assert target.balance == Decimal("50.00")
    assert target.current_plan_name == "legacy"
    assert target.current_plan_period_id is None
    assert target.subscription_status == "active"
    assert target.subscription_expires_at == old_expiry
    assert target.autopay_enabled is True
    assert target.planless_migration_pending is False
    assert target.device_limit_override == 6
    assert target.device_limit_override_source == "admin"
    assert target.device_addon_count == 1
    assert target.device_addon_expires_at == old_expiry
    assert target.subscription_segments_accounted_at == now - timedelta(hours=1)
    assert await snapshot_segments_raw(db, target.id) == segments_before
    identity_rows = (await db.scalars(select(LegacyProviderIdentity).where(
        LegacyProviderIdentity.user_id == target.id,
    ))).all()
    assert identity_rows == []
