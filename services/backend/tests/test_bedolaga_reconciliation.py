from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import LegacyProviderIdentity, Plan, PlanPeriod, User
from app.services import user_service
from app.services.bedolaga_migration import runner
from tests.test_bedolaga_runner import (
    _item,
    _make_plan,
    _make_session,
    _patch_remnawave_create,
    _patch_remnawave_find_by_username,
    _rw_response,
    _subscription_snapshot,
)


_MATCHING_END_DATE = "2027-01-01T00:00:00+00:00"


def _matching_rw_response(username: str, **overrides) -> dict:
    return _rw_response(username=username, hwidDeviceLimit=3, expireAt=_MATCHING_END_DATE, **overrides)


async def _expected_username(db, item) -> str:
    target = await db.get(User, item.target_user_id)
    return user_service.build_remnawave_username(target)


def _patch_remnawave_get_by_id(monkeypatch, response=None, exc=None):
    async def fake_get_user_by_id(user_id):
        if exc is not None:
            raise exc
        return response or _rw_response()
    monkeypatch.setattr("app.services.remnawave.get_user_by_id", fake_get_user_by_id)


async def _make_successful_item(db, monkeypatch, source_user_id=1, **snapshot_overrides):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    snapshot = {
        "telegram_id": 900100000 + source_user_id, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 100000, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=10, end_date=_MATCHING_END_DATE),
    }
    snapshot.update(snapshot_overrides)
    item = _item(session.id, source_user_id, snapshot)
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)
    assert item.status == "successful"
    await db.refresh(session)
    return session, item, plan


async def test_happy_path_has_no_reconciliation_failures(db, monkeypatch):
    session, item, plan = await _make_successful_item(db, monkeypatch)
    _patch_remnawave_get_by_id(monkeypatch, _matching_rw_response(await _expected_username(db, item)))

    await runner.run_reconciliation(db, session)

    assert session.reconciliation_failures == []
    assert session.status == "completed"


async def test_reconciliation_uses_persisted_username_not_current_generator(db, monkeypatch):
    session, item, plan = await _make_successful_item(db, monkeypatch)
    target = await db.get(User, item.target_user_id)
    old_scheme_username = f"ttxvpn_{target.telegram_id}"
    assert old_scheme_username != user_service.build_remnawave_username(target)
    target.remnawave_username = old_scheme_username
    await db.commit()

    _patch_remnawave_get_by_id(monkeypatch, _matching_rw_response(old_scheme_username))

    await runner.run_reconciliation(db, session)

    assert session.reconciliation_failures == []
    assert session.status == "completed"


async def test_balance_mismatch_is_caught(db, monkeypatch):
    session, item, plan = await _make_successful_item(db, monkeypatch)
    _patch_remnawave_get_by_id(monkeypatch, _rw_response(username="ttxvpn_900100001"))

    target = await db.get(User, item.target_user_id)
    target.balance = Decimal("1.00")
    await db.commit()

    await runner.run_reconciliation(db, session)

    reasons = [f["reason"] for f in session.reconciliation_failures]
    assert "balance_mismatch" in reasons
    assert session.status == "completed_with_errors"


async def test_plan_mismatch_is_caught(db, monkeypatch):
    session, item, plan = await _make_successful_item(db, monkeypatch)
    _patch_remnawave_get_by_id(monkeypatch, _rw_response(username="ttxvpn_900100001"))

    target = await db.get(User, item.target_user_id)
    target.current_plan_name = "some-other-plan"
    await db.commit()

    await runner.run_reconciliation(db, session)

    reasons = [f["reason"] for f in session.reconciliation_failures]
    assert "plan_mismatch" in reasons


async def test_plan_period_mismatch_is_caught(db, monkeypatch):
    plan = await _make_plan(db)
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal("299.00"))
    db.add(period)
    await db.commit()
    await db.refresh(period)

    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id, "period_id": period.id}}})
    item = _item(session.id, 2, {
        "telegram_id": 900100002, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=10),
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)
    await runner.execute_item(db, session, item)
    assert item.status == "successful"
    await db.refresh(session)

    target = await db.get(User, item.target_user_id)
    assert target.current_plan_period_id == period.id
    target.current_plan_period_id = None
    await db.commit()

    _patch_remnawave_get_by_id(monkeypatch, _rw_response(username="ttxvpn_900100002"))
    await runner.run_reconciliation(db, session)

    reasons = [f["reason"] for f in session.reconciliation_failures]
    assert "plan_period_mismatch" in reasons


@pytest.mark.parametrize("own_plan", [True, False])
async def test_renewal_period_stored_after_a_periodless_migration(db, monkeypatch, own_plan):
    plan = await _make_plan(db)
    other = Plan(
        name="other-plan", price=Decimal("99.00"), duration_days=30, plan_type="periodic",
        name_ru="Другой", name_en="Other",
    )
    db.add(other)
    await db.flush()
    period = PlanPeriod(plan_id=(plan.id if own_plan else other.id), duration_days=30, price=Decimal("299.00"))
    db.add(period)
    await db.commit()
    await db.refresh(period)

    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 3, {
        "telegram_id": 900100003, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=10),
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)
    await runner.execute_item(db, session, item)
    assert item.status == "successful"
    await db.refresh(session)

    target = await db.get(User, item.target_user_id)
    assert target.current_plan_period_id is None
    target.current_plan_period_id = period.id
    await db.commit()

    _patch_remnawave_get_by_id(monkeypatch, _rw_response(username="ttxvpn_900100003"))
    await runner.run_reconciliation(db, session)

    reasons = [f["reason"] for f in session.reconciliation_failures]
    assert ("plan_period_mismatch" in reasons) is not own_plan


async def test_device_limit_mismatch_is_caught(db, monkeypatch):
    session, item, plan = await _make_successful_item(db, monkeypatch)
    _patch_remnawave_get_by_id(monkeypatch, _rw_response(username="ttxvpn_900100001"))

    target = await db.get(User, item.target_user_id)
    assert target.device_limit_override is None
    target.device_limit_override = 99
    await db.commit()

    await runner.run_reconciliation(db, session)

    reasons = [f["reason"] for f in session.reconciliation_failures]
    assert "device_limit_mismatch" in reasons


async def test_mapped_plan_device_addon_mismatch_is_caught(db, monkeypatch):
    session, item, plan = await _make_successful_item(db, monkeypatch)
    _patch_remnawave_get_by_id(monkeypatch, _rw_response(username="ttxvpn_900100001"))

    target = await db.get(User, item.target_user_id)
    assert target.device_limit_override is None
    assert target.device_addon_count == 0
    target.device_addon_count = 2
    target.device_addon_expires_at = datetime.now(timezone.utc) + timedelta(days=10)
    await db.commit()

    await runner.run_reconciliation(db, session)

    reasons = [f["reason"] for f in session.reconciliation_failures]
    assert "device_limit_mismatch" in reasons


async def test_autopay_mismatch_is_caught(db, monkeypatch):
    session, item, plan = await _make_successful_item(db, monkeypatch)
    _patch_remnawave_get_by_id(monkeypatch, _rw_response(username="ttxvpn_900100001"))

    target = await db.get(User, item.target_user_id)
    target.autopay_enabled = not bool(item.snapshot["source_subscription"]["autopay_enabled"])
    await db.commit()

    await runner.run_reconciliation(db, session)

    reasons = [f["reason"] for f in session.reconciliation_failures]
    assert "autopay_mismatch" in reasons


async def test_referral_mismatch_is_caught(db, monkeypatch):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)
    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})

    referrer_item = _item(session.id, 10, {
        "telegram_id": 900100010, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None, "source_subscription": None,
    })
    referred_item = _item(session.id, 11, {
        "telegram_id": 900100011, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": 10, "email_verified_provider": None, "source_subscription": None,
    })
    db.add_all([referrer_item, referred_item])
    await db.commit()
    await db.refresh(referrer_item)
    await db.refresh(referred_item)

    await runner.execute_item(db, session, referrer_item)
    await runner.execute_item(db, session, referred_item)
    await runner.run_referrals_pass(db, session)
    await db.refresh(referred_item)

    referred_target = await db.get(User, referred_item.target_user_id)
    assert referred_target.referred_by_id == referrer_item.target_user_id
    referred_target.referred_by_id = None
    await db.commit()

    await runner.run_reconciliation(db, session)

    reasons_by_item = {}
    for f in session.reconciliation_failures:
        reasons_by_item.setdefault(f["item_id"], []).append(f["reason"])
    assert "referral_mismatch" in reasons_by_item.get(referred_item.id, [])


async def test_legacy_identity_mismatch_is_caught(db, monkeypatch, make_user):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)
    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 20, {
        "telegram_id": None, "google_id": None, "yandex_id": None, "discord_id": "legacy-subject-1",
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None, "source_subscription": None,
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)
    await runner.execute_item(db, session, item)
    assert item.status == "successful"
    await db.refresh(session)

    result = (await db.execute(
        select(LegacyProviderIdentity).where(LegacyProviderIdentity.user_id == item.target_user_id)
    )).scalars().all()
    assert len(result) == 1
    someone_else = await make_user()
    result[0].user_id = someone_else.id
    await db.commit()

    await runner.run_reconciliation(db, session)

    reasons = [f["reason"] for f in session.reconciliation_failures]
    assert "legacy_identity_mismatch:discord" in reasons


async def test_remnawave_expiry_mismatch_is_caught(db, monkeypatch):
    session, item, plan = await _make_successful_item(db, monkeypatch)
    wrong_expiry = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    _patch_remnawave_get_by_id(monkeypatch, _rw_response(username="ttxvpn_900100001", expireAt=wrong_expiry))

    await runner.run_reconciliation(db, session)

    reasons = [f["reason"] for f in session.reconciliation_failures]
    assert "remnawave_expiry_mismatch" in reasons


async def test_remnawave_device_limit_mismatch_is_caught(db, monkeypatch):
    session, item, plan = await _make_successful_item(db, monkeypatch)
    _patch_remnawave_get_by_id(monkeypatch, _rw_response(username="ttxvpn_900100001", hwidDeviceLimit=1))

    await runner.run_reconciliation(db, session)

    reasons = [f["reason"] for f in session.reconciliation_failures]
    assert "remnawave_device_limit_mismatch" in reasons


async def test_short_uuid_normal_fresh_create_matches_source(db, monkeypatch):
    session, item, plan = await _make_successful_item(db, monkeypatch)
    assert item.snapshot["_short_uuid_expectation"] == "source"
    _patch_remnawave_get_by_id(monkeypatch, _rw_response(username="ttxvpn_900100001", shortUuid="abc123"))

    await runner.run_reconciliation(db, session)

    reasons = [f["reason"] for f in session.reconciliation_failures]
    assert "remnawave_short_uuid_mismatch" not in reasons


async def test_short_uuid_taken_is_a_blocking_conflict_never_a_silent_fallback(db, monkeypatch):
    from app.services import remnawave as remnawave_module

    async def fake_create_user(**kwargs):
        raise remnawave_module.RemnawaveShortUuidTaken("taken")

    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)
    _patch_remnawave_find_by_username(monkeypatch, None)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 30, {
        "telegram_id": 900100030, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=10, short_uuid_key="source-key-now-taken"),
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)
    await runner.execute_item(db, session, item)
    assert item.status == "conflict"
    assert item.error_code == "source_short_uuid_owned_by_other_user"

    await db.refresh(session)
    await runner.run_reconciliation(db, session)
    assert session.reconciliation_failures == []


async def test_short_uuid_existing_target_key_is_migrated_to_source_and_reconciles_clean(db, monkeypatch):
    from app.services import remnawave as remnawave_module

    existing_target = User(
        telegram_id=900100040, referral_code="RECONCILE1",
        remnawave_numeric_id=777, remnawave_short_uuid="targets-own-real-key",
    )
    db.add(existing_target)
    await db.commit()
    await db.refresh(existing_target)

    async def fake_get_user_by_id(user_id):
        return _rw_response(id=777, username="ttxvpn_900100040", shortUuid="targets-own-real-key")

    async def fake_find_by_short_uuid(short_uuid):
        return None

    async def fake_delete_user_for_cleanup(user_id):
        return "deleted"

    async def fake_create_user(**kwargs):
        return _rw_response(id=778, username="ttxvpn_900100040", shortUuid="source-key-now-migrated")

    monkeypatch.setattr(remnawave_module, "get_user_by_id", fake_get_user_by_id)
    monkeypatch.setattr(remnawave_module, "find_user_by_short_uuid", fake_find_by_short_uuid)
    monkeypatch.setattr(remnawave_module, "delete_user_for_cleanup", fake_delete_user_for_cleanup)
    monkeypatch.setattr(remnawave_module, "create_user", fake_create_user)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 40, {
        "telegram_id": 900100040, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=10, short_uuid_key="source-key-now-migrated"),
    }, target_user_id=existing_target.id, existing_user_action="sync")
    db.add(item)
    await db.commit()
    await db.refresh(item)
    await runner.execute_item(db, session, item)
    assert item.status == "merged"
    assert item.snapshot["_short_uuid_expectation"] == "source"
    await db.refresh(session)

    await db.refresh(existing_target)
    assert existing_target.remnawave_short_uuid == "source-key-now-migrated"

    _patch_remnawave_get_by_id(monkeypatch, _rw_response(id=778, username="ttxvpn_900100040", shortUuid="source-key-now-migrated"))
    await runner.run_reconciliation(db, session)

    reasons = [f["reason"] for f in session.reconciliation_failures]
    assert "remnawave_short_uuid_mismatch" not in reasons


async def test_rerun_reconciliation_does_not_duplicate_failures(db, monkeypatch):
    session, item, plan = await _make_successful_item(db, monkeypatch)
    _patch_remnawave_get_by_id(monkeypatch, _rw_response(username="ttxvpn_900100001"))

    target = await db.get(User, item.target_user_id)
    target.balance = Decimal("1.00")
    await db.commit()

    await runner.run_reconciliation(db, session)
    first_run_failures = list(session.reconciliation_failures)
    assert len(first_run_failures) >= 1

    await runner.run_reconciliation(db, session)
    second_run_failures = list(session.reconciliation_failures)

    assert second_run_failures == first_run_failures


async def test_restart_during_reconcile_then_resume_gives_correct_final_result(db, monkeypatch):
    from app.main import _sweep_interrupted_bedolaga_sessions

    session, item, plan = await _make_successful_item(db, monkeypatch)
    _patch_remnawave_get_by_id(monkeypatch, _matching_rw_response(await _expected_username(db, item)))

    session.status = "reconciling"
    session.stage = "reconcile"
    await db.commit()

    await _sweep_interrupted_bedolaga_sessions(db)
    await db.refresh(session)
    assert session.status == "stopped"
    assert session.stage == "reconcile"

    await runner.run_reconciliation(db, session)
    await db.refresh(session)

    assert session.reconciliation_failures == []
    assert session.status == "completed"


async def test_already_expired_existing_user_reconciles_clean(db, monkeypatch):
    from app.models import User

    past_end_date = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat()
    existing = User(telegram_id=900100050, referral_code="RECONCILEEXP1", remnawave_numeric_id=777, remnawave_short_uuid="k")
    db.add(existing)
    await db.commit()
    await db.refresh(existing)
    expected_username = user_service.build_remnawave_username(existing)

    created = {}

    async def fake_get_user_by_id_initial(user_id):
        return _rw_response(id=777, shortUuid="k")

    async def fake_delete_user_for_cleanup(remnawave_id):
        return "deleted"

    async def fake_create_user(**kwargs):
        created.update(kwargs)
        return _rw_response(
            id=778, username=kwargs["username"], shortUuid=kwargs.get("short_uuid") or "k",
            status="ACTIVE", expireAt=kwargs["expire_at"].isoformat(),
        )

    monkeypatch.setattr("app.services.remnawave.get_user_by_id", fake_get_user_by_id_initial)
    monkeypatch.setattr("app.services.remnawave.delete_user_for_cleanup", fake_delete_user_for_cleanup)
    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 50, {
        "telegram_id": 900100050, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(
            tariff_id=10, short_uuid_key="k", end_date=past_end_date, effective_active=False, effective_expired=True,
        ),
    }, target_user_id=existing.id, existing_user_action="sync")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)
    assert item.status == "merged"
    await db.refresh(session)

    _patch_remnawave_get_by_id(monkeypatch, _rw_response(
        id=778, username=expected_username, shortUuid="k", status="EXPIRED", hwidDeviceLimit=3,
        expireAt=created["expire_at"].isoformat(),
    ))
    await runner.run_reconciliation(db, session)

    assert session.reconciliation_failures == []
    assert session.status == "completed"


async def test_reconciliation_recomputes_summary_counts_from_live_item_state(db, monkeypatch):
    from app.models import MigrationItem

    session, item, plan = await _make_successful_item(db, monkeypatch)
    _patch_remnawave_get_by_id(monkeypatch, _matching_rw_response(await _expected_username(db, item)))

    session.conflicts = 1
    session.successful = 1
    stray_resolved_item = MigrationItem(
        session_id=session.id, source_user_id=999, status="successful", target_user_id=item.target_user_id,
        snapshot={},
    )
    db.add(stray_resolved_item)
    await db.commit()

    await runner.run_reconciliation(db, session)
    await db.refresh(session)

    assert session.successful == 2
    assert session.conflicts == 0
    assert session.processed == session.successful + session.merged + session.skipped + session.conflicts + session.failed


async def test_completed_with_errors_when_an_unresolved_conflict_remains(db, monkeypatch):
    from app.models import MigrationItem

    session, item, plan = await _make_successful_item(db, monkeypatch)
    _patch_remnawave_get_by_id(monkeypatch, _matching_rw_response(await _expected_username(db, item)))

    unresolved = MigrationItem(
        session_id=session.id, source_user_id=998, status="conflict",
        error_code="source_short_uuid_owned_by_other_user", snapshot={},
    )
    db.add(unresolved)
    await db.commit()

    await runner.run_reconciliation(db, session)
    await db.refresh(session)

    assert session.reconciliation_failures == []
    assert session.conflicts == 1
    assert session.status == "completed_with_errors"
