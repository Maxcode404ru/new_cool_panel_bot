from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.models import Plan, PlanPeriod
from app.services import user_service
from app.services.bedolaga_migration import runner
from app.services.bedolaga_migration.money import kopeks_to_rub
from tests.test_bedolaga_runner import (
    _item,
    _make_plan,
    _make_session,
    _patch_remnawave_create,
    _patch_remnawave_find_by_username,
    _rw_response,
    _subscription_snapshot,
)


# ─── _compute_expected_autopay ───────────────────────────────────────────────

async def _period(db, plan) -> PlanPeriod:
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal("299.00"))
    db.add(period)
    await db.commit()
    await db.refresh(period)
    return period


async def test_autopay_source_false_with_period_stays_false(db):
    plan = await _make_plan(db)
    period = await _period(db, plan)
    assert runner._compute_expected_autopay(False, period) is False


async def test_autopay_source_false_without_period_stays_false(db):
    assert runner._compute_expected_autopay(False, None) is False


async def test_autopay_source_true_with_period_becomes_true(db):
    plan = await _make_plan(db)
    period = await _period(db, plan)
    assert runner._compute_expected_autopay(True, period) is True


async def test_autopay_source_true_without_period_becomes_false(db):
    assert runner._compute_expected_autopay(True, None) is False


async def test_autopay_source_null_with_period_defaults_to_true(db):
    plan = await _make_plan(db)
    period = await _period(db, plan)
    assert runner._compute_expected_autopay(None, period) is True


async def test_autopay_source_null_without_period_defaults_to_false(db):
    assert runner._compute_expected_autopay(None, None) is False


# ─── _compute_target_expiry ──────────────────────────────────────────────────

def test_expiry_no_source_end_date_is_none():
    assert runner._compute_target_expiry({"end_date": None}, None, datetime.now(timezone.utc)) is None


def test_expiry_no_period_override_source_wins():
    source_end = datetime(2027, 5, 1, tzinfo=timezone.utc)
    sub = {"end_date": source_end.isoformat(), "effective_active": True}
    assert runner._compute_target_expiry(sub, None, datetime.now(timezone.utc)) == source_end


def test_expiry_period_override_replaces_duration_for_active_subscription():
    migration_started_at = datetime(2026, 8, 31, 12, 0, tzinfo=timezone.utc)
    source_end = datetime(2027, 5, 1, tzinfo=timezone.utc)
    sub = {"end_date": source_end.isoformat(), "effective_active": True}
    period = PlanPeriod(id=1, plan_id=1, duration_days=30, price=Decimal("0"))
    result = runner._compute_target_expiry(sub, period, migration_started_at)
    assert result == migration_started_at + timedelta(days=30)


def test_expiry_period_override_never_reactivates_an_expired_subscription():
    migration_started_at = datetime(2026, 8, 31, 12, 0, tzinfo=timezone.utc)
    source_end = datetime(2026, 1, 1, tzinfo=timezone.utc)
    sub = {"end_date": source_end.isoformat(), "effective_active": False}
    period = PlanPeriod(id=1, plan_id=1, duration_days=30, price=Decimal("0"))
    result = runner._compute_target_expiry(sub, period, migration_started_at)
    assert result == source_end


def test_expiry_uses_frozen_migration_started_at_not_live_now():
    migration_started_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
    source_end = datetime(2027, 5, 1, tzinfo=timezone.utc)
    sub = {"end_date": source_end.isoformat(), "effective_active": True}
    period = PlanPeriod(id=1, plan_id=1, duration_days=30, price=Decimal("0"))
    result = runner._compute_target_expiry(sub, period, migration_started_at)
    assert result == migration_started_at + timedelta(days=30)
    assert result != datetime.now(timezone.utc) + timedelta(days=30)


# ─── _compute_traffic_limit_bytes ────────────────────────────────────────────

def test_traffic_none_source_is_none():
    assert runner._compute_traffic_limit_bytes(None) is None


def test_traffic_zero_source_is_treated_as_no_limit():
    assert runner._compute_traffic_limit_bytes(0) is None


def test_traffic_gb_converts_to_bytes():
    assert runner._compute_traffic_limit_bytes(30) == 30 * 1024 ** 3


# ─── Existing-user source priority ───────────────────────────────────────────

async def test_existing_user_balance_is_replaced_by_source(db, make_user, monkeypatch):
    existing = await make_user(telegram_id=900300001, balance=Decimal("500.00"))
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 1, {
        "telegram_id": 900300001, "balance_kopeks": 12345, "referred_by_id": None,
        "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=10),
    }, target_user_id=existing.id, existing_user_action="sync")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)
    assert item.status == "merged"
    await db.refresh(existing)
    assert existing.balance == kopeks_to_rub(12345)


async def test_existing_user_expiry_is_replaced_by_source_when_no_period_mapped(db, make_user, monkeypatch):
    old_local_expiry = _rw_response(id=777, shortUuid="k", expireAt="2026-01-01T00:00:00+00:00")

    async def fake_update_user(**kwargs):
        return _rw_response(
            id=777, username="ttxvpn_900300002",
            expireAt=kwargs["expire_at"].isoformat() if kwargs.get("expire_at") else None,
        )

    async def fake_get_user_by_id(user_id):
        return old_local_expiry

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)
    monkeypatch.setattr("app.services.remnawave.get_user_by_id", fake_get_user_by_id)

    existing = await make_user(telegram_id=900300002, remnawave_numeric_id=777, remnawave_short_uuid="k")

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    source_end = "2027-09-15T00:00:00+00:00"
    item = _item(session.id, 2, {
        "telegram_id": 900300002, "balance_kopeks": 0, "referred_by_id": None,
        "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=10, end_date=source_end, short_uuid_key="k"),
    }, target_user_id=existing.id, existing_user_action="sync")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)
    assert item.status == "merged"
    await db.refresh(existing)
    assert existing.subscription_expires_at is not None
    assert existing.subscription_expires_at.isoformat().startswith("2027-09-15")
    assert existing.current_plan_period_id is None
    assert existing.autopay_enabled is False


async def test_existing_user_traffic_override_is_replaced_by_mapped_plan(db, make_user, monkeypatch):
    existing = await make_user(
        telegram_id=900300003, remnawave_numeric_id=777, remnawave_short_uuid="k",
        traffic_limit_override_bytes=5 * 1024 ** 3, traffic_limit_override_permanent=True,
    )

    async def fake_update_user(**kwargs):
        return _rw_response(id=777, username="ttxvpn_900300003", shortUuid="k", trafficLimitBytes=kwargs.get("traffic_limit_bytes"))

    async def fake_get_user_by_id(user_id):
        return _rw_response(id=777, shortUuid="k")

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)
    monkeypatch.setattr("app.services.remnawave.get_user_by_id", fake_get_user_by_id)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 3, {
        "telegram_id": 900300003, "balance_kopeks": 0, "referred_by_id": None,
        "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=10, short_uuid_key="k", traffic_limit_gb=30),
    }, target_user_id=existing.id, existing_user_action="sync")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)
    assert item.status == "merged"
    await db.refresh(existing)
    assert existing.traffic_limit_override_bytes is None
    assert existing.traffic_limit_override_source is None
    assert existing.traffic_limit_bytes == plan.traffic_limit_bytes


async def test_existing_user_already_expired_subscription_recreates_with_true_expiry(db, make_user, monkeypatch):
    past_end_date = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat()
    existing = await make_user(
        telegram_id=900300004, remnawave_numeric_id=777, remnawave_short_uuid="k",
        remnawave_username="ttxvpn_900300004",
    )
    deleted_ids = []
    created = {}

    async def fake_get_user_by_id(user_id):
        return _rw_response(id=777, shortUuid="k")

    async def fake_delete_user_for_cleanup(remnawave_id):
        deleted_ids.append(remnawave_id)
        return "deleted"

    async def fake_create_user(**kwargs):
        created.update(kwargs)
        return _rw_response(
            id=778, username=kwargs["username"], shortUuid=kwargs.get("short_uuid") or "k",
            status="ACTIVE", expireAt=kwargs["expire_at"].isoformat(),
        )

    monkeypatch.setattr("app.services.remnawave.get_user_by_id", fake_get_user_by_id)
    monkeypatch.setattr("app.services.remnawave.delete_user_for_cleanup", fake_delete_user_for_cleanup)
    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 4, {
        "telegram_id": 900300004, "balance_kopeks": 0, "referred_by_id": None,
        "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(
            tariff_id=10, short_uuid_key="k", end_date=past_end_date, effective_active=False, effective_expired=True,
        ),
    }, target_user_id=existing.id, existing_user_action="sync")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)
    assert item.status == "merged"

    assert deleted_ids == [777]
    assert "status" not in created
    assert created["expire_at"].isoformat().startswith(past_end_date[:10])
    assert created["short_uuid"] == "k"

    await db.refresh(existing)
    assert existing.remnawave_numeric_id == 778
    assert existing.remnawave_username == user_service.build_remnawave_username(existing)
    assert existing.subscription_status == "expired"
    assert existing.subscription_expires_at.isoformat().startswith(past_end_date[:10])
    assert existing.subscription_state_locked is False


async def test_fresh_create_already_expired_subscription_still_ends_up_expired_locally(db, monkeypatch):
    past_end_date = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat()
    captured = {}

    async def fake_create_user(**kwargs):
        captured.update(kwargs)
        return _rw_response(id=900, username="ttxvpn_900300005", shortUuid="fresh-key", status="ACTIVE", expireAt=kwargs["expire_at"].isoformat())

    _patch_remnawave_find_by_username(monkeypatch, None)
    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = _item(session.id, 5, {
        "telegram_id": 900300005, "balance_kopeks": 0, "referred_by_id": None,
        "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(
            tariff_id=10, short_uuid_key="fresh-key", end_date=past_end_date, effective_active=False, effective_expired=True,
        ),
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)
    assert item.status == "successful"

    assert "status" not in captured
    assert captured["expire_at"].isoformat().startswith(past_end_date[:10])

    from app.models import User
    target = await db.get(User, item.target_user_id)
    assert target.subscription_status == "expired"
    assert target.subscription_expires_at.isoformat().startswith(past_end_date[:10])


async def test_expiry_decision_uses_frozen_migration_started_at_not_live_now(db, make_user, monkeypatch):
    frozen_migration_start = datetime.now(timezone.utc) - timedelta(days=10)
    end_date_dt = datetime.now(timezone.utc) - timedelta(days=1)
    end_date_between = end_date_dt.isoformat()

    existing = await make_user(telegram_id=900300006, remnawave_numeric_id=777, remnawave_short_uuid="k")
    captured = {}

    async def fake_update_user(**kwargs):
        captured.update(kwargs)
        return _rw_response(id=777, username="ttxvpn_900300006", shortUuid="k", status="ACTIVE", expireAt=kwargs["expire_at"].isoformat() if kwargs.get("expire_at") else None)

    async def fake_get_user_by_id(user_id):
        return _rw_response(id=777, shortUuid="k")

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)
    monkeypatch.setattr("app.services.remnawave.get_user_by_id", fake_get_user_by_id)

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    session.migration_started_at = frozen_migration_start
    await db.commit()

    item = _item(session.id, 6, {
        "telegram_id": 900300006, "balance_kopeks": 0, "referred_by_id": None,
        "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(
            tariff_id=10, short_uuid_key="k", end_date=end_date_between, effective_active=True, effective_expired=False,
        ),
    }, target_user_id=existing.id, existing_user_action="sync")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)
    assert item.status == "merged"

    assert captured["expire_at"] > datetime.now(timezone.utc)
    assert captured["status"] == "ACTIVE"

    await db.refresh(existing)
    assert existing.subscription_status == "active"
    assert abs((existing.subscription_expires_at - end_date_dt).total_seconds()) < 5
    assert existing.subscription_state_locked is True


# ─── Autopay invariant without a plan period ─────────────────────────────────

async def test_no_source_subscription_forces_autopay_false_on_fresh_create(db):
    session = await _make_session(db)
    item = _item(session.id, 40, {
        "telegram_id": 900400001, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": None,
    })
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)
    assert item.status == "successful"

    from app.models import User
    target = await db.get(User, item.target_user_id)
    assert target.current_plan_period_id is None
    assert target.autopay_enabled is False


async def test_no_source_subscription_forces_autopay_false_for_existing_user(db, make_user):
    existing = await make_user(telegram_id=900400002, autopay_enabled=True, current_plan_period_id=None)

    session = await _make_session(db)
    item = _item(session.id, 41, {
        "telegram_id": 900400002, "balance_kopeks": 0, "referred_by_id": None,
        "email_verified_provider": None,
        "source_subscription": None,
    }, target_user_id=existing.id, existing_user_action="sync")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await runner.execute_item(db, session, item)
    assert item.status == "merged"

    await db.refresh(existing)
    assert existing.current_plan_period_id is None
    assert existing.autopay_enabled is False


async def test_reconciliation_flags_stale_autopay_true_on_bare_account_item(db, make_user):
    from app.services.bedolaga_migration.runner import _reconcile_local_state

    existing = await make_user(telegram_id=900400003, autopay_enabled=True, current_plan_period_id=None)
    session = await _make_session(db)
    item = _item(session.id, 42, {
        "telegram_id": 900400003, "balance_kopeks": 0, "referred_by_id": None,
        "email_verified_provider": None,
        "source_subscription": None,
    }, target_user_id=existing.id, existing_user_action="sync", status="merged")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    reasons, plan, period, sub = await _reconcile_local_state(db, session, item, existing, {})
    assert "autopay_mismatch" in reasons
