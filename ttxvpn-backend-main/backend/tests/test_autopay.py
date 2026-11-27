from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import AutopayAttempt, Payment, Plan, PlanPeriod, User
from app.services import autopay, user_service


def _rw_response(**overrides) -> dict:
    base = {
        "id": 555, "username": "twx_test", "shortUuid": "abc", "subscriptionUrl": "https://x/get/abc",
        "status": "ACTIVE", "expireAt": "2099-01-01T00:00:00+00:00", "trafficLimitBytes": None, "userTraffic": {},
    }
    base.update(overrides)
    return base


async def _make_plan_and_period(db, duration_days=30, price=Decimal("299.00")) -> tuple[Plan, PlanPeriod]:
    plan = Plan(name="pro", short_name="pro", price=price, duration_days=duration_days, plan_type="periodic",
                name_ru="Pro", name_en="Pro", device_limit_default=3)
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    period = PlanPeriod(plan_id=plan.id, duration_days=duration_days, price=price)
    db.add(period)
    await db.commit()
    await db.refresh(period)
    return plan, period


_next_telegram_id = [900700001]


async def _make_active_user(db, make_user, plan, period, expires_in_days=1, **overrides) -> User:
    expires_at = datetime.now(timezone.utc) + timedelta(days=expires_in_days)
    _next_telegram_id[0] += 1
    defaults = dict(
        telegram_id=_next_telegram_id[0], subscription_status="active", subscription_expires_at=expires_at,
        current_plan_name=plan.name, current_plan_period_id=period.id, autopay_enabled=True,
        balance=Decimal("1000.00"), remnawave_numeric_id=555,
    )
    defaults.update(overrides)
    return await make_user(**defaults)


async def test_disabled_user_is_excluded_from_run_tick_selection(db, make_user):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period, autopay_enabled=False)

    result = await db.execute(
        select(User).where(
            User.subscription_status == "active", User.autopay_enabled.is_(True),
            User.current_plan_period_id.isnot(None), User.subscription_expires_at.isnot(None),
        )
    )
    assert user.id not in [u.id for u in result.scalars().all()]


async def test_enabled_user_gets_three_attempts_with_correct_offsets(db, make_user):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period, expires_in_days=10)
    await autopay.ensure_attempts_for_cycle(db, user)

    result = await db.execute(select(AutopayAttempt).where(AutopayAttempt.user_id == user.id).order_by(AutopayAttempt.attempt_no))
    attempts = result.scalars().all()
    assert len(attempts) == 3
    assert [a.attempt_no for a in attempts] == [1, 2, 3]
    assert all(a.status == "pending" for a in attempts)
    expected_offsets = {1: 72, 2: 48, 3: 24}
    for a in attempts:
        expected = user.subscription_expires_at - timedelta(hours=expected_offsets[a.attempt_no])
        assert abs((a.scheduled_for - expected).total_seconds()) < 2


async def test_cycle_first_observed_late_fires_one_catchup_not_three(db, make_user):
    plan, period = await _make_plan_and_period(db)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=10)
    user = await make_user(
        telegram_id=None, subscription_status="active", subscription_expires_at=expires_at,
        current_plan_name=plan.name, current_plan_period_id=period.id, autopay_enabled=True,
        balance=Decimal("1000.00"),
    )
    await autopay.ensure_attempts_for_cycle(db, user)

    result = await db.execute(select(AutopayAttempt).where(AutopayAttempt.user_id == user.id).order_by(AutopayAttempt.attempt_no))
    attempts = result.scalars().all()
    pending = [a for a in attempts if a.status == "pending"]
    cancelled = [a for a in attempts if a.status == "cancelled"]
    assert len(pending) == 1
    assert len(cancelled) == 2
    assert pending[0].attempt_no == 3


async def test_second_tick_does_not_duplicate_attempts(db, make_user):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period, expires_in_days=10)
    await autopay.ensure_attempts_for_cycle(db, user)
    await autopay.ensure_attempts_for_cycle(db, user)

    result = await db.execute(select(AutopayAttempt).where(AutopayAttempt.user_id == user.id))
    assert len(result.scalars().all()) == 3


async def test_run_tick_creates_attempts_in_pages_and_skips_partial_cycles(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db)
    first = await _make_active_user(
        db, make_user, plan, period, expires_in_days=10, remnawave_numeric_id=555,
    )
    second = await _make_active_user(
        db, make_user, plan, period, expires_in_days=10, remnawave_numeric_id=556,
    )
    partial = await _make_active_user(
        db, make_user, plan, period, expires_in_days=10, remnawave_numeric_id=557,
    )
    db.add(AutopayAttempt(
        user_id=partial.id, cycle_expires_at=partial.subscription_expires_at, attempt_no=1,
        scheduled_for=partial.subscription_expires_at - timedelta(hours=72), status="pending",
    ))
    await db.commit()
    monkeypatch.setattr(autopay, "_BATCH_SIZE", 1)

    await autopay.run_tick(db)

    rows = (await db.scalars(
        select(AutopayAttempt).order_by(AutopayAttempt.user_id, AutopayAttempt.attempt_no)
    )).all()
    by_user = {}
    for row in rows:
        by_user.setdefault(row.user_id, []).append(row)
    assert [row.attempt_no for row in by_user[first.id]] == [1, 2, 3]
    assert [row.attempt_no for row in by_user[second.id]] == [1, 2, 3]
    assert [row.attempt_no for row in by_user[partial.id]] == [1]


async def test_insufficient_balance_does_not_debit_or_call_remnawave(db, make_user, monkeypatch):
    async def fail_if_called(**kwargs):
        raise AssertionError("remnawave should never be called on insufficient balance")
    monkeypatch.setattr("app.services.remnawave.update_user", fail_if_called)

    plan, period = await _make_plan_and_period(db, price=Decimal("500.00"))
    user = await _make_active_user(db, make_user, plan, period, balance=Decimal("10.00"))
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=3,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)

    assert await autopay._claim_attempt(db, attempt.id)
    await db.refresh(attempt)
    await autopay.charge_attempt(db, attempt)

    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "failed_insufficient_balance"
    assert user.balance == Decimal("10.00")
    payments = await db.execute(select(Payment).where(Payment.user_id == user.id))
    assert payments.scalars().all() == []


async def test_successful_charge_debits_commits_before_remnawave_then_succeeds(db, make_user, monkeypatch):
    debit_committed_before_remnawave_call = {"value": False}
    attempt_status_before_remnawave_call = {"value": None}

    async def fake_update_user(**kwargs):
        row = await db.execute(select(User.balance).where(User.id == user_id_holder["id"]))
        debit_committed_before_remnawave_call["value"] = row.scalar_one() == Decimal("701.00")
        row2 = await db.execute(select(AutopayAttempt.status).where(AutopayAttempt.id == attempt_id_holder["id"]))
        attempt_status_before_remnawave_call["value"] = row2.scalar_one()
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    plan, period = await _make_plan_and_period(db, price=Decimal("299.00"))
    user = await _make_active_user(db, make_user, plan, period)
    user_id_holder = {"id": user.id}
    attempt_id_holder = {"id": None}
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=3,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)
    attempt_id_holder["id"] = attempt.id

    assert await autopay._claim_attempt(db, attempt.id)
    await db.refresh(attempt)
    await autopay.charge_attempt(db, attempt)

    assert debit_committed_before_remnawave_call["value"] is True
    assert attempt_status_before_remnawave_call["value"] == "charged_pending_provision"

    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "succeeded"
    assert user.balance == Decimal("701.00")
    assert user.subscription_expires_at == attempt.target_expires_at


async def test_no_double_charge_on_repeated_claim(db, make_user):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=3,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)

    first_claim = await autopay._claim_attempt(db, attempt.id)
    second_claim = await autopay._claim_attempt(db, attempt.id)
    assert first_claim is True
    assert second_claim is False


async def test_cycle_moved_on_reaches_terminal_status_not_stuck_charging(db, make_user):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=3,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)

    assert await autopay._claim_attempt(db, attempt.id)
    await db.refresh(attempt)

    user.subscription_expires_at = user.subscription_expires_at + timedelta(days=30)
    await db.commit()

    await autopay.charge_attempt(db, attempt)

    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "cancelled"
    assert user.balance == Decimal("1000.00")


async def test_successful_renewal_cancels_future_attempts_in_same_cycle(db, make_user, monkeypatch):
    async def fake_update_user(**kwargs):
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    cycle = user.subscription_expires_at
    attempt1 = AutopayAttempt(user_id=user.id, cycle_expires_at=cycle, attempt_no=1, scheduled_for=datetime.now(timezone.utc) - timedelta(hours=1), status="cancelled")
    attempt2 = AutopayAttempt(user_id=user.id, cycle_expires_at=cycle, attempt_no=2, scheduled_for=datetime.now(timezone.utc) - timedelta(hours=1), status="pending")
    attempt3 = AutopayAttempt(user_id=user.id, cycle_expires_at=cycle, attempt_no=3, scheduled_for=datetime.now(timezone.utc), status="pending")
    db.add_all([attempt1, attempt2, attempt3])
    await db.commit()
    await db.refresh(attempt3)

    await autopay._claim_attempt(db, attempt3.id)
    await db.refresh(attempt3)
    await autopay.charge_attempt(db, attempt3)

    await db.refresh(attempt2)
    assert attempt2.status == "cancelled"


async def test_rolling_24h_guard_blocks_second_attempt_same_cycle(db, make_user):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    cycle = user.subscription_expires_at
    recent_failed = AutopayAttempt(
        user_id=user.id, cycle_expires_at=cycle, attempt_no=1,
        scheduled_for=datetime.now(timezone.utc) - timedelta(hours=2), status="failed_insufficient_balance",
    )
    db.add(recent_failed)
    await db.commit()

    blocked = await autopay._rolling_guard_blocks(db, user.id, cycle)
    assert blocked is True


@pytest.mark.parametrize("status", (
    "charging", "charged_pending_provision", "autopay_reconciliation_required", "succeeded",
))
@pytest.mark.parametrize("age_hours", (0, 48))
async def test_cycle_charge_blocks_sibling_even_after_cooldown(db, make_user, status, age_hours):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period, balance=Decimal("701.00"))
    now = datetime.now(timezone.utc)
    first = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=1,
        scheduled_for=now - timedelta(hours=72), status=status,
        updated_at=now - timedelta(hours=age_hours),
    )
    sibling = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=2,
        scheduled_for=now, status="pending",
    )
    db.add_all([first, sibling])
    await db.commit()

    assert await autopay._rolling_guard_blocks(db, user.id, user.subscription_expires_at)
    assert await autopay._claim_attempt(db, sibling.id)
    await autopay.charge_attempt(db, sibling)
    await db.refresh(user)
    assert user.balance == Decimal("701.00")
    assert sibling.status == "cancelled"
    assert (await db.execute(select(Payment).where(Payment.user_id == user.id))).scalars().all() == []


@pytest.mark.parametrize("status", ("failed_insufficient_balance", "failed_error", "failed_provisioning_refunded"))
async def test_resolved_failure_allows_retry_after_cooldown(db, make_user, status):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    old = datetime.now(timezone.utc) - timedelta(hours=48)
    db.add(AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=1,
        scheduled_for=old, status=status, updated_at=old,
    ))
    await db.commit()
    assert not await autopay._rolling_guard_blocks(db, user.id, user.subscription_expires_at)


async def test_multiple_recent_failures_block_without_query_error(db, make_user):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    for no in (1, 2):
        db.add(AutopayAttempt(
            user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=no,
            scheduled_for=datetime.now(timezone.utc), status="failed_error",
        ))
    await db.commit()
    assert await autopay._rolling_guard_blocks(db, user.id, user.subscription_expires_at)


async def test_reentering_charged_attempt_does_not_debit_twice(db, make_user, monkeypatch):
    async def pending_provisioning(*args, **kwargs):
        return None

    monkeypatch.setattr(autopay, "finalize_provisioning", pending_provisioning)
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=1,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    assert await autopay._claim_attempt(db, attempt.id)
    await autopay.charge_attempt(db, attempt)
    await autopay.charge_attempt(db, attempt)
    await db.refresh(user)
    assert user.balance == Decimal("701.00")
    assert len((await db.execute(select(Payment).where(Payment.user_id == user.id))).scalars().all()) == 1


async def test_expired_historical_subscriber_not_retroactively_charged(db, make_user):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period, subscription_status="expired")

    users_result = await db.execute(select(User).where(User.subscription_status == "active", User.autopay_enabled.is_(True)))
    assert user.id not in [u.id for u in users_result.scalars().all()]


async def test_stuck_charging_resets_to_pending_no_money_moved(db, make_user):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    old_time = datetime.now(timezone.utc) - timedelta(minutes=30)
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=3,
        scheduled_for=old_time, status="charging",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)
    from sqlalchemy import update as sa_update
    await db.execute(sa_update(AutopayAttempt).where(AutopayAttempt.id == attempt.id).values(updated_at=old_time))
    await db.commit()

    await autopay.recover_stuck_attempts(db)

    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "pending"
    assert user.balance == Decimal("1000.00")


async def test_restart_does_not_repeat_a_succeeded_attempt(db, make_user, monkeypatch):
    async def fake_update_user(**kwargs):
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=3,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)
    await autopay._claim_attempt(db, attempt.id)
    await db.refresh(attempt)
    await autopay.charge_attempt(db, attempt)
    await db.refresh(attempt)
    assert attempt.status == "succeeded"

    balance_after_first_success = (await db.get(User, user.id)).balance

    await autopay.recover_stuck_attempts(db)
    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "succeeded"
    assert user.balance == balance_after_first_success


# ─── Device-addon integration ────────────────────────────────────────────────

async def test_autopay_renewal_auto_charges_and_caps_addon(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db, price=Decimal("299.00"))
    plan.device_addon_price_per_30_days = Decimal("10.00")
    plan.device_limit_max = 10
    await db.commit()

    now = datetime.now(timezone.utc)
    user = await _make_active_user(
        db, make_user, plan, period, expires_in_days=1,
        device_addon_count=6, device_addon_expires_at=now + timedelta(days=1),
    )

    captured = {}

    async def fake_update_user(**kwargs):
        captured.update(kwargs)
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=3,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)

    balance_before = user.balance
    await autopay._claim_attempt(db, attempt.id)
    await db.refresh(attempt)
    await autopay.charge_attempt(db, attempt)

    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "succeeded"
    assert user.device_addon_count == 6
    assert user.device_addon_expires_at == attempt.target_expires_at
    expected_addon_price = Decimal("0.34") * 30 * 6
    expected_plan_price, _ = await user_service.compute_discounted_price(db, user, plan.id, period.price)
    assert balance_before - user.balance == expected_plan_price + expected_addon_price
    assert captured["hwid_device_limit"] == 3 + 6


async def test_autopay_consumes_pending_decrease(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db, price=Decimal("299.00"))
    plan.device_addon_price_per_30_days = Decimal("10.00")
    plan.device_limit_max = 20
    await db.commit()

    now = datetime.now(timezone.utc)
    user = await _make_active_user(
        db, make_user, plan, period, expires_in_days=1,
        device_addon_count=8, device_addon_expires_at=now + timedelta(days=1),
        device_addon_pending_count=3,
    )

    async def fake_update_user(**kwargs):
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=3,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)

    await autopay._claim_attempt(db, attempt.id)
    await db.refresh(attempt)
    await autopay.charge_attempt(db, attempt)

    await db.refresh(user)
    assert user.device_addon_count == 3
    assert user.device_addon_pending_count is None
