from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models import AutopayAttempt, AutopayRefund, Payment
from app.services import autopay
from app.services.remnawave import RemnawaveError
from tests.conftest import _BASE_TEST_URL
from tests.test_autopay import _make_active_user, _make_plan_and_period


async def test_permanent_failure_creates_exactly_one_refund_row(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=1,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)
    assert await autopay._claim_attempt(db, attempt.id)
    await db.refresh(attempt)

    async def fake_update_user(**kwargs):
        raise RemnawaveError("confirmed permanent validation failure")
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    await autopay.charge_attempt(db, attempt)
    await db.refresh(attempt)

    result = await db.execute(select(AutopayRefund).where(AutopayRefund.autopay_attempt_id == attempt.id))
    rows = result.scalars().all()
    assert len(rows) == 1
    assert attempt.status == "failed_provisioning_refunded"


async def test_calling_refund_function_twice_credits_balance_once(db, make_user):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=1,
        scheduled_for=datetime.now(timezone.utc), status="charged_pending_provision",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)

    balance_before = user.balance
    price = Decimal("299.00")
    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=price, currency="RUB",
        provider="balance", status="pending", payment_type="subscription", payment_method="balance",
        confirmation_method="autopay", autopay_attempt_id=attempt.id,
    )
    db.add(payment)
    user.balance = user.balance - price
    await db.commit()
    await db.refresh(payment)
    await db.refresh(attempt)
    await db.refresh(user)

    await autopay._refund_and_fail(db, user, attempt, payment, reason="first call")
    await db.refresh(user)
    assert user.balance == balance_before

    await autopay._refund_and_fail(db, user, attempt, payment, reason="second call, must be a no-op")
    await db.refresh(user)
    assert user.balance == balance_before

    result = await db.execute(select(AutopayRefund).where(AutopayRefund.autopay_attempt_id == attempt.id))
    rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].reason == "first call"


async def test_concurrent_recovery_race_credits_once(db, make_user):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=1,
        scheduled_for=datetime.now(timezone.utc), status="charged_pending_provision",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)

    price = Decimal("299.00")
    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=price, currency="RUB",
        provider="balance", status="pending", payment_type="subscription", payment_method="balance",
        confirmation_method="autopay", autopay_attempt_id=attempt.id,
    )
    db.add(payment)
    user.balance = user.balance - price
    balance_after_debit = user.balance
    await db.commit()
    await db.refresh(payment)

    engine_a = create_async_engine(_BASE_TEST_URL)
    session_a = async_sessionmaker(engine_a, expire_on_commit=False, class_=AsyncSession)()
    engine_b = create_async_engine(_BASE_TEST_URL)
    session_b = async_sessionmaker(engine_b, expire_on_commit=False, class_=AsyncSession)()

    from app.models import User as UserModel
    user_a = await session_a.get(UserModel, user.id)
    attempt_a = await session_a.get(AutopayAttempt, attempt.id)
    payment_a = await session_a.get(Payment, payment.id)
    user_b = await session_b.get(UserModel, user.id)
    attempt_b = await session_b.get(AutopayAttempt, attempt.id)
    payment_b = await session_b.get(Payment, payment.id)

    await autopay._refund_and_fail(session_a, user_a, attempt_a, payment_a, reason="session A")
    await autopay._refund_and_fail(session_b, user_b, attempt_b, payment_b, reason="session B, must lose")

    await session_a.close()
    await session_b.close()
    await engine_a.dispose()
    await engine_b.dispose()

    await db.refresh(user)
    assert user.balance == balance_after_debit + price

    result = await db.execute(select(AutopayRefund).where(AutopayRefund.autopay_attempt_id == attempt.id))
    rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].reason == "session A"


async def test_refund_amount_matches_original_debit_exactly(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db, price=Decimal("733.37"))
    user = await _make_active_user(db, make_user, plan, period)
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=1,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)
    assert await autopay._claim_attempt(db, attempt.id)
    await db.refresh(attempt)

    async def fake_update_user(**kwargs):
        raise RemnawaveError("confirmed permanent validation failure")
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    await autopay.charge_attempt(db, attempt)
    await db.refresh(attempt)

    payment = await db.get(Payment, attempt.payment_id)
    result = await db.execute(select(AutopayRefund).where(AutopayRefund.autopay_attempt_id == attempt.id))
    refund = result.scalar_one()
    assert refund.amount == Decimal("733.37")
    assert refund.amount == payment.amount


async def test_refund_audit_row_links_attempt_and_payment(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=1,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)
    assert await autopay._claim_attempt(db, attempt.id)
    await db.refresh(attempt)

    async def fake_update_user(**kwargs):
        raise RemnawaveError("confirmed permanent validation failure")
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    await autopay.charge_attempt(db, attempt)
    await db.refresh(attempt)

    result = await db.execute(select(AutopayRefund).where(AutopayRefund.autopay_attempt_id == attempt.id))
    refund = result.scalar_one()
    assert refund.autopay_attempt_id == attempt.id
    assert refund.payment_id == attempt.payment_id
    assert refund.user_id == user.id


async def test_refund_reason_and_timestamp_and_initiator_present(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=1,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)
    assert await autopay._claim_attempt(db, attempt.id)
    await db.refresh(attempt)

    async def fake_update_user(**kwargs):
        raise RemnawaveError("confirmed permanent validation failure — specific reason")
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    await autopay.charge_attempt(db, attempt)
    await db.refresh(attempt)

    result = await db.execute(select(AutopayRefund).where(AutopayRefund.autopay_attempt_id == attempt.id))
    refund = result.scalar_one()
    assert refund.created_at is not None
    assert "confirmed permanent validation failure" in refund.reason
    assert refund.initiated_by == "autopay_provisioning_failure"


async def test_ambiguous_remote_state_creates_no_refund(db, make_user, monkeypatch):
    from datetime import timedelta

    from sqlalchemy import update as sa_update

    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    cycle = user.subscription_expires_at

    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=cycle, attempt_no=1,
        scheduled_for=datetime.now(timezone.utc), status="charged_pending_provision",
        target_expires_at=cycle + timedelta(days=period.duration_days),
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)
    old = datetime.now(timezone.utc) - timedelta(minutes=30)
    await db.execute(sa_update(AutopayAttempt).where(AutopayAttempt.id == attempt.id).values(updated_at=old))
    await db.commit()

    async def fake_get_user_by_id(user_id):
        return {
            "id": user.remnawave_numeric_id, "expireAt": (cycle + timedelta(hours=12)).isoformat(),
            "status": "ACTIVE",
        }
    monkeypatch.setattr("app.services.remnawave.get_user_by_id", fake_get_user_by_id)

    await autopay.recover_stuck_attempts(db)
    await db.refresh(attempt)

    assert attempt.status == "autopay_reconciliation_required"
    result = await db.execute(select(AutopayRefund).where(AutopayRefund.autopay_attempt_id == attempt.id))
    assert result.scalars().all() == []


async def test_successful_provisioning_creates_no_refund(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=1,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)
    assert await autopay._claim_attempt(db, attempt.id)
    await db.refresh(attempt)

    async def fake_update_user(**kwargs):
        return {
            "id": user.remnawave_numeric_id, "shortUuid": "abc", "subscriptionUrl": "https://x/get/abc",
            "status": "ACTIVE", "expireAt": kwargs["expire_at"].isoformat(), "trafficLimitBytes": None, "userTraffic": {},
            "hwidDeviceLimit": kwargs.get("hwid_device_limit"),
            "activeInternalSquads": kwargs.get("active_internal_squads", []),
            "trafficLimitStrategy": kwargs.get("traffic_limit_strategy"), "tag": kwargs.get("tag"),
        }
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    await autopay.charge_attempt(db, attempt)
    await db.refresh(attempt)

    assert attempt.status == "succeeded"
    result = await db.execute(select(AutopayRefund).where(AutopayRefund.autopay_attempt_id == attempt.id))
    assert result.scalars().all() == []
