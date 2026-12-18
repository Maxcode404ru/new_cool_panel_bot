from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models import AutopayAttempt, AutopayRefund, Payment, Plan, PlanPeriod, User
from app.models.remnawave_sync_stage import RemnawavePanelUserStage, RemnawaveSyncRun
from app.services import autopay, remnawave
from app.services.user import subscriptions
from tests.conftest import _BASE_TEST_URL
from tests.test_autopay import _make_active_user, _make_plan_and_period, _rw_response


class FakePanel:
    def __init__(self, expire_at: datetime):
        self.expire_at = expire_at
        self.squads = None
        self.updates: list[dict] = []
        self.unavailable = False
        self.error: Exception | None = None
        self.on_update = None

    async def update_user(self, **kwargs):
        self.updates.append(kwargs)
        if self.unavailable:
            raise remnawave.RemnawaveUnavailable("panel timeout")
        if self.error is not None:
            raise self.error
        hook, self.on_update = self.on_update, None
        if hook is not None:
            await hook(kwargs)
        self.expire_at = kwargs["expire_at"]
        self.squads = kwargs.get("active_internal_squads")
        return _rw_response(
            id=kwargs["remnawave_id"], expireAt=self.expire_at.isoformat(),
            status=kwargs.get("status", "ACTIVE"),
            hwidDeviceLimit=kwargs.get("hwid_device_limit"),
            activeInternalSquads=kwargs.get("active_internal_squads", []),
            trafficLimitBytes=kwargs.get("traffic_limit_bytes"),
            trafficLimitStrategy=kwargs.get("traffic_limit_strategy"),
            tag=kwargs.get("tag"),
        )

    async def get_user_by_id(self, remnawave_id):
        return _rw_response(id=remnawave_id, expireAt=self.expire_at.isoformat())


@pytest.fixture
def panel(monkeypatch):
    async def _quiet(*args, **kwargs):
        return False

    monkeypatch.setattr("app.services.notify._send", _quiet)
    holder = {}

    def install(expire_at):
        holder["panel"] = FakePanel(expire_at)
        monkeypatch.setattr("app.services.remnawave.update_user", holder["panel"].update_user)
        monkeypatch.setattr("app.services.remnawave.get_user_by_id", holder["panel"].get_user_by_id)
        return holder["panel"]

    return install


async def _second_plan(db) -> tuple[Plan, PlanPeriod]:
    plan = Plan(
        name="max", short_name="max", price=Decimal("900.00"), duration_days=60, plan_type="periodic",
        name_ru="Max", name_en="Max", device_limit_default=5, squad_ids=["00000000-0000-4000-8000-00000000000b"],
    )
    db.add(plan)
    await db.commit()
    period = PlanPeriod(plan_id=plan.id, duration_days=60, price=Decimal("900.00"))
    db.add(period)
    await db.commit()
    return plan, period


async def _charge_with_unavailable_panel(db, user, panel) -> AutopayAttempt:
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=3,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    assert await autopay._claim_attempt(db, attempt.id)
    panel.unavailable = True
    await autopay.charge_attempt(db, attempt)
    panel.unavailable = False
    await db.refresh(attempt)
    assert attempt.status == "charged_pending_provision"
    assert attempt.panel_dispatch_started is True
    return attempt


async def _charge_before_dispatch(db, user, panel) -> AutopayAttempt:
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=3,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    assert await autopay._claim_attempt(db, attempt.id)
    original = autopay.finalize_provisioning

    async def interrupted_before_dispatch(*_args, **_kwargs):
        return None

    autopay.finalize_provisioning = interrupted_before_dispatch
    try:
        await autopay.charge_attempt(db, attempt)
    finally:
        autopay.finalize_provisioning = original
    await db.refresh(attempt)
    assert attempt.status == "charged_pending_provision"
    assert attempt.panel_dispatch_started is False
    return attempt


async def _age(db, attempt):
    old = datetime.now(timezone.utc) - timedelta(minutes=30)
    await db.execute(update(AutopayAttempt).where(AutopayAttempt.id == attempt.id).values(updated_at=old))
    await db.commit()


async def _buy_plan(db, user, plan, period) -> Payment:
    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=period.price, currency="RUB",
        provider="platega", status="pending", payment_type="subscription", payment_method="sbp",
    )
    db.add(payment)
    await db.commit()
    await subscriptions.complete_subscription_payment(db, payment, "webhook")
    await db.refresh(payment)
    assert payment.status == "completed"
    return payment


async def _refunds(db, attempt) -> list[AutopayRefund]:
    result = await db.execute(select(AutopayRefund).where(AutopayRefund.autopay_attempt_id == attempt.id))
    return list(result.scalars().all())


async def test_recovery_refunds_charge_superseded_by_manual_plan_switch(db, make_user, panel):
    plan_a, period_a = await _make_plan_and_period(db)
    plan_b, period_b = await _second_plan(db)
    user = await _make_active_user(db, make_user, plan_a, period_a)
    fake = panel(user.subscription_expires_at)

    attempt = await _charge_before_dispatch(db, user, fake)
    charged = await db.get(Payment, attempt.payment_id)
    await db.refresh(user)
    assert user.balance == Decimal("701.00")

    await _buy_plan(db, user, plan_b, period_b)
    await db.refresh(user)
    plan_b_expiry = user.subscription_expires_at
    assert user.current_plan_name == "max"
    assert fake.expire_at == plan_b_expiry
    updates_before_recovery = len(fake.updates)

    await _age(db, attempt)
    await autopay.recover_stuck_attempts(db)
    await autopay.recover_stuck_attempts(db)

    await db.refresh(attempt)
    await db.refresh(charged)
    await db.refresh(user)
    assert attempt.status == "failed_provisioning_refunded"
    assert charged.status == "refunded"
    assert user.balance == Decimal("1000.00")
    assert user.current_plan_name == "max"
    assert user.current_plan_period_id == period_b.id
    assert user.subscription_expires_at == plan_b_expiry
    refunds = await _refunds(db, attempt)
    assert len(refunds) == 1
    assert refunds[0].initiated_by == "autopay_superseded"
    assert refunds[0].amount == charged.amount
    assert all(call["expire_at"] == plan_b_expiry for call in fake.updates[updates_before_recovery:])
    assert fake.expire_at == plan_b_expiry


async def test_manual_purchase_during_autopay_push_keeps_newer_plan(db, make_user, panel):
    plan_a, period_a = await _make_plan_and_period(db)
    plan_b, period_b = await _second_plan(db)
    user = await _make_active_user(db, make_user, plan_a, period_a)
    fake = panel(user.subscription_expires_at)

    engine = create_async_engine(_BASE_TEST_URL)
    other = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)()
    purchase = {}

    async def manual_switch_while_autopay_push_is_in_flight(autopay_call):
        other_user = await other.get(User, user.id)
        purchase["payment"] = await _buy_plan(other, other_user, plan_b, period_b)
        purchase["expiry"] = other_user.subscription_expires_at

    fake.on_update = manual_switch_while_autopay_push_is_in_flight
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=3,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    assert await autopay._claim_attempt(db, attempt.id)
    try:
        await autopay.charge_attempt(db, attempt)
    finally:
        await other.close()
        await engine.dispose()

    await db.refresh(attempt)
    await db.refresh(user)
    charged = await db.get(Payment, attempt.payment_id)
    assert attempt.status == "autopay_reconciliation_required"
    assert charged.status == "pending"
    assert user.balance == Decimal("701.00")
    assert user.current_plan_name == "max"
    assert user.subscription_expires_at == purchase["expiry"]
    assert fake.expire_at == purchase["expiry"]
    assert await _refunds(db, attempt) == []


async def test_same_plan_manual_renewal_supersedes_unprovisioned_charge(db, make_user, panel):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    fake = panel(user.subscription_expires_at)
    attempt = await _charge_before_dispatch(db, user, fake)

    await _buy_plan(db, user, plan, period)
    await db.refresh(user)
    assert user.subscription_expires_at == attempt.target_expires_at

    await _age(db, attempt)
    await autopay.recover_stuck_attempts(db)
    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "failed_provisioning_refunded"
    assert user.balance == Decimal("1000.00")
    assert user.subscription_expires_at == attempt.target_expires_at


async def test_finalize_uses_charged_period_not_later_user_choice(db, make_user, panel):
    plan, period = await _make_plan_and_period(db)
    long_period = PlanPeriod(plan_id=plan.id, duration_days=90, price=Decimal("799.00"))
    db.add(long_period)
    await db.commit()
    user = await _make_active_user(db, make_user, plan, period)
    fake = panel(user.subscription_expires_at)
    attempt = await _charge_before_dispatch(db, user, fake)

    user.current_plan_period_id = long_period.id
    await db.commit()
    await _age(db, attempt)
    await autopay.recover_stuck_attempts(db)

    await db.refresh(attempt)
    await db.refresh(user)
    charged = await db.get(Payment, attempt.payment_id)
    assert attempt.status == "succeeded"
    assert charged.status == "completed"
    assert attempt.target_expires_at == attempt.cycle_expires_at + timedelta(days=30)
    assert fake.updates[-1]["expire_at"] == attempt.target_expires_at
    assert user.subscription_expires_at == attempt.target_expires_at
    assert user.current_plan_period_id == period.id
    assert user.balance == Decimal("701.00")


async def test_deleted_charged_period_still_grants_paid_term(db, make_user, panel):
    plan, period = await _make_plan_and_period(db)
    spare = PlanPeriod(plan_id=plan.id, duration_days=60, price=Decimal("500.00"))
    db.add(spare)
    await db.commit()
    user = await _make_active_user(db, make_user, plan, period)
    fake = panel(user.subscription_expires_at)
    attempt = await _charge_before_dispatch(db, user, fake)

    user.current_plan_period_id = spare.id
    await db.commit()
    await db.execute(update(Payment).where(Payment.id == attempt.payment_id).values(plan_period_id=None))
    await db.commit()
    await _age(db, attempt)
    await autopay.recover_stuck_attempts(db)

    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "succeeded"
    assert user.subscription_expires_at == attempt.target_expires_at
    assert user.current_plan_period_id == spare.id


@pytest.mark.parametrize("damage", ("no_payment", "foreign_period", "payment_completed", "foreign_owner"))
async def test_invalid_charged_references_require_reconciliation(db, make_user, panel, damage):
    plan, period = await _make_plan_and_period(db)
    other_plan, other_period = await _second_plan(db)
    user = await _make_active_user(db, make_user, plan, period)
    stranger = await _make_active_user(db, make_user, plan, period, remnawave_numeric_id=556)
    fake = panel(user.subscription_expires_at)
    attempt = await _charge_with_unavailable_panel(db, user, fake)
    payment_id = attempt.payment_id

    if damage == "no_payment":
        await db.execute(update(AutopayAttempt).where(AutopayAttempt.id == attempt.id).values(payment_id=None))
        await db.execute(update(Payment).where(Payment.id == payment_id).values(autopay_attempt_id=None))
    elif damage == "foreign_period":
        await db.execute(update(Payment).where(Payment.id == payment_id).values(plan_period_id=other_period.id))
    elif damage == "payment_completed":
        await db.execute(update(Payment).where(Payment.id == payment_id).values(status="completed"))
    else:
        await db.execute(update(Payment).where(Payment.id == payment_id).values(user_id=stranger.id))
    await db.commit()
    await _age(db, attempt)
    updates_before = len(fake.updates)

    await autopay.recover_stuck_attempts(db)

    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "autopay_reconciliation_required"
    assert len(fake.updates) == updates_before
    assert user.balance == Decimal("701.00")
    assert await _refunds(db, attempt) == []


async def test_uncertain_push_confirmed_by_panel_grants_charged_plan_once(db, make_user, panel):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    fake = panel(user.subscription_expires_at)
    attempt = await _charge_with_unavailable_panel(db, user, fake)

    fake.expire_at = attempt.target_expires_at
    updates_before = len(fake.updates)
    await _age(db, attempt)
    await autopay.recover_stuck_attempts(db)
    await autopay.recover_stuck_attempts(db)

    await db.refresh(attempt)
    await db.refresh(user)
    charged = await db.get(Payment, attempt.payment_id)
    assert attempt.status == "succeeded"
    assert charged.status == "completed"
    assert len(fake.updates) == updates_before
    assert user.subscription_expires_at == attempt.target_expires_at
    assert user.current_plan_name == plan.name
    assert user.balance == Decimal("701.00")
    assert await _refunds(db, attempt) == []


async def test_unavailable_panel_keeps_temporary_overrides_until_provisioned(db, make_user, panel):
    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    override = 5 * 1024 ** 3
    user.traffic_limit_override_bytes = override
    user.traffic_limit_override_permanent = False
    user.traffic_limit_override_source = "admin"
    await db.commit()
    fake = panel(user.subscription_expires_at)
    attempt = await _charge_before_dispatch(db, user, fake)

    await db.refresh(user)
    assert user.traffic_limit_override_bytes == override

    await _age(db, attempt)
    await autopay.recover_stuck_attempts(db)
    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "succeeded"
    assert user.traffic_limit_override_bytes is None
    assert user.subscription_expires_at == attempt.target_expires_at
    assert fake.updates[-1]["traffic_limit_bytes"] != override


async def test_ambiguous_dispatched_charge_with_newer_plan_requires_reconciliation(db, make_user, panel):
    plan_a, period_a = await _make_plan_and_period(db)
    plan_b, period_b = await _second_plan(db)
    user = await _make_active_user(db, make_user, plan_a, period_a)
    original_expiry = user.subscription_expires_at
    fake = panel(user.subscription_expires_at)
    attempt = await _charge_with_unavailable_panel(db, user, fake)
    await _buy_plan(db, user, plan_b, period_b)
    await db.refresh(user)
    plan_b_expiry = user.subscription_expires_at

    await _age(db, attempt)
    await autopay.recover_stuck_attempts(db)
    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "autopay_reconciliation_required"
    assert user.balance == Decimal("701.00")
    assert user.current_plan_name == "max"
    assert user.subscription_expires_at == plan_b_expiry
    assert fake.expire_at == original_expiry
    from app.models import SubscriptionProvisioning
    intent = await db.scalar(select(SubscriptionProvisioning).where(
        SubscriptionProvisioning.status == "reconciliation_required",
    ))
    assert intent is not None and intent.baseline["_pending_request_snapshot"]["kind"] == "push"
    assert await _refunds(db, attempt) == []


async def test_failed_restore_of_newer_plan_requires_reconciliation(db, make_user, panel):
    plan_a, period_a = await _make_plan_and_period(db)
    plan_b, period_b = await _second_plan(db)
    user = await _make_active_user(db, make_user, plan_a, period_a)
    fake = panel(user.subscription_expires_at)
    attempt = await _charge_with_unavailable_panel(db, user, fake)
    await _buy_plan(db, user, plan_b, period_b)

    fake.error = remnawave.RemnawaveError("confirmed validation failure")
    await _age(db, attempt)
    await autopay.recover_stuck_attempts(db)
    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "autopay_reconciliation_required"
    assert user.balance == Decimal("701.00")
    assert await _refunds(db, attempt) == []


async def test_panel_pull_keeps_unconfirmed_term_so_manual_renewal_does_not_stack(db, make_user, panel):
    from app.tasks import remnawave_sync

    plan, period = await _make_plan_and_period(db)
    user = await _make_active_user(db, make_user, plan, period)
    fake = panel(user.subscription_expires_at)
    attempt = await _charge_before_dispatch(db, user, fake)

    fake.expire_at = attempt.target_expires_at
    panel_profile = _rw_response(expireAt=fake.expire_at.isoformat())
    run_id = uuid4()
    db.add(RemnawaveSyncRun(id=run_id))
    await db.flush()
    db.add(RemnawavePanelUserStage(
        run_id=run_id,
        remnawave_user_id=user.remnawave_numeric_id,
        payload=remnawave_sync._compact_panel_user(panel_profile),
    ))
    await db.commit()
    await remnawave_sync._apply_panel_snapshot(
        db, run_id, datetime.now(timezone.utc) + timedelta(hours=1),
    )
    await db.refresh(user)
    assert user.subscription_expires_at == attempt.cycle_expires_at

    await _buy_plan(db, user, plan, period)
    await db.refresh(user)
    manual_expiry = user.subscription_expires_at
    assert manual_expiry == attempt.target_expires_at

    await _age(db, attempt)
    await autopay.recover_stuck_attempts(db)
    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "failed_provisioning_refunded"
    assert user.subscription_expires_at == manual_expiry
    assert fake.expire_at == manual_expiry
    assert len(await _refunds(db, attempt)) == 1


async def test_ambiguous_dispatch_with_newer_purchase_keeps_latest_panel_state(db, make_user, panel):
    plan_a, period_a = await _make_plan_and_period(db)
    plan_b, period_b = await _second_plan(db)
    user = await _make_active_user(db, make_user, plan_a, period_a)
    original_expiry = user.subscription_expires_at
    fake = panel(user.subscription_expires_at)
    attempt = await _charge_with_unavailable_panel(db, user, fake)
    await _buy_plan(db, user, plan_b, period_b)
    await db.refresh(user)
    latest_expiry = user.subscription_expires_at

    await _age(db, attempt)
    await autopay.recover_stuck_attempts(db)
    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "autopay_reconciliation_required"
    assert user.balance == Decimal("701.00")
    assert user.subscription_expires_at == latest_expiry
    assert latest_expiry != original_expiry
    assert fake.expire_at == original_expiry
    assert await _refunds(db, attempt) == []


async def test_run_tick_continues_after_a_crashed_charge(db, make_user, panel, monkeypatch):
    plan, period = await _make_plan_and_period(db)
    first = await _make_active_user(db, make_user, plan, period)
    second = await _make_active_user(db, make_user, plan, period, remnawave_numeric_id=556)
    user_ids = {first.id, second.id}
    panel(first.subscription_expires_at)

    async def _not_configured(telegram_id):
        return type("Check", (), {"configured": False, "verified": True, "is_member": None})()

    monkeypatch.setattr("app.services.community_discount.refresh_membership", _not_configured)
    original = autopay.charge_attempt
    calls = []

    async def crash_first(db_, attempt, *args):
        calls.append(attempt.user_id)
        if len(calls) == 1:
            raise RuntimeError("simulated crash")
        return await original(db_, attempt, *args)

    monkeypatch.setattr(autopay, "charge_attempt", crash_first)
    await autopay.run_tick(db)

    assert len(calls) >= 2
    assert set(calls) == user_ids


async def test_provisioning_failure_refund_reverts_renewed_device_addons(db, make_user, panel):
    plan, period = await _make_plan_and_period(db)
    plan.device_addon_price_per_30_days = Decimal("10.00")
    plan.device_limit_max = 10
    await db.commit()
    user = await _make_active_user(db, make_user, plan, period)
    user.device_addon_count = 2
    user.device_addon_expires_at = user.subscription_expires_at
    await db.commit()
    fake = panel(user.subscription_expires_at)
    fake.error = remnawave.RemnawaveError("confirmed validation failure")

    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=3,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    assert await autopay._claim_attempt(db, attempt.id)
    await autopay.charge_attempt(db, attempt)

    await db.refresh(attempt)
    await db.refresh(user)
    assert attempt.status == "failed_provisioning_refunded"
    assert user.balance == Decimal("1000.00")
    assert user.device_addon_expires_at == attempt.cycle_expires_at
