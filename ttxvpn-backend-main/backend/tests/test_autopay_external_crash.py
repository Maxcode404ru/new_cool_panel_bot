from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.models import AutopayAttempt, Payment
from app.services import autopay
from tests.test_autopay import _make_active_user, _make_plan_and_period, _rw_response


def _old(minutes=30):
    return datetime.now(timezone.utc) - timedelta(minutes=minutes)


async def _make_stuck_attempt(db, user, status="charged_pending_provision", target_expires_at=None, payment_id=None):
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=3,
        scheduled_for=_old(), status=status, target_expires_at=target_expires_at, payment_id=payment_id,
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)
    from sqlalchemy import update as sa_update
    await db.execute(sa_update(AutopayAttempt).where(AutopayAttempt.id == attempt.id).values(updated_at=_old()))
    await db.commit()
    await db.refresh(attempt)
    return attempt


async def test_crash_before_remnawave_confirmed_retries_idempotently_no_redebit(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    old_cycle = user.subscription_expires_at
    target = old_cycle + timedelta(days=period.duration_days)

    debited_balance = Decimal("1000.00") - period.price
    user.balance = debited_balance
    await db.commit()

    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=period.price, currency="RUB",
        provider="balance", status="pending", payment_type="subscription", payment_method="balance",
        confirmation_method="autopay",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)
    attempt = await _make_stuck_attempt(db, user, target_expires_at=target, payment_id=payment.id)

    remote_still_old = _rw_response(expireAt=old_cycle.isoformat())
    calls = {"update": 0}

    async def fake_get_user_by_id(remnawave_id):
        return remote_still_old

    async def fake_update_user(**kwargs):
        calls["update"] += 1
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.remnawave.get_user_by_id", fake_get_user_by_id)
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    await autopay.recover_stuck_attempts(db)

    await db.refresh(attempt)
    await db.refresh(user)
    assert calls["update"] == 1
    assert attempt.status == "succeeded"
    assert user.subscription_expires_at == target
    assert user.balance == debited_balance


async def test_crash_after_remnawave_actually_succeeded_finalizes_without_second_call(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    old_cycle = user.subscription_expires_at
    target = old_cycle + timedelta(days=period.duration_days)

    debited_balance = Decimal("1000.00") - period.price
    user.balance = debited_balance
    await db.commit()

    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=period.price, currency="RUB",
        provider="balance", status="pending", payment_type="subscription", payment_method="balance",
        confirmation_method="autopay",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)
    attempt = await _make_stuck_attempt(db, user, target_expires_at=target, payment_id=payment.id)

    remote_already_extended = _rw_response(expireAt=target.isoformat())
    calls = {"update": 0}

    async def fake_get_user_by_id(remnawave_id):
        return remote_already_extended

    async def fake_update_user(**kwargs):
        calls["update"] += 1
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.remnawave.get_user_by_id", fake_get_user_by_id)
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    await autopay.recover_stuck_attempts(db)

    await db.refresh(attempt)
    await db.refresh(user)
    await db.refresh(payment)
    assert calls["update"] == 0
    assert attempt.status == "succeeded"
    assert payment.status == "completed"
    assert user.subscription_expires_at == target
    assert user.balance == debited_balance


async def test_ambiguous_recovery_never_retries_and_never_refunds(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period, remnawave_numeric_id=None)
    debited_balance = Decimal("1000.00") - period.price
    user.balance = debited_balance
    await db.commit()

    attempt = await _make_stuck_attempt(db, user, target_expires_at=user.subscription_expires_at + timedelta(days=30))

    calls = {"get": 0, "update": 0}

    async def fake_get_user_by_id(*a, **k):
        calls["get"] += 1
        return _rw_response()

    async def fake_update_user(**kwargs):
        calls["update"] += 1
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.remnawave.get_user_by_id", fake_get_user_by_id)
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    await autopay.recover_stuck_attempts(db)

    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "autopay_reconciliation_required"
    assert calls["get"] == 0
    assert calls["update"] == 0
    assert user.balance == debited_balance


async def test_ambiguous_when_remote_check_itself_fails(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    debited_balance = Decimal("1000.00") - period.price
    user.balance = debited_balance
    await db.commit()

    attempt = await _make_stuck_attempt(db, user, target_expires_at=user.subscription_expires_at + timedelta(days=30))

    from app.services.remnawave import RemnawaveError

    async def fake_get_user_by_id(remnawave_id):
        raise RemnawaveError("panel unreachable during recovery")

    monkeypatch.setattr("app.services.remnawave.get_user_by_id", fake_get_user_by_id)

    await autopay.recover_stuck_attempts(db)

    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "autopay_reconciliation_required"
    assert user.balance == debited_balance


async def test_confirmed_permanent_failure_triggers_compensating_refund(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    cycle = user.subscription_expires_at

    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=cycle, attempt_no=1,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)
    claimed = await autopay._claim_attempt(db, attempt.id)
    assert claimed is True
    await db.refresh(attempt)

    from app.services.remnawave import RemnawaveError

    async def fake_update_user(**kwargs):
        raise RemnawaveError("confirmed permanent validation failure")

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    balance_before_charge = user.balance
    await autopay.charge_attempt(db, attempt)

    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "failed_provisioning_refunded"
    assert user.balance == balance_before_charge
