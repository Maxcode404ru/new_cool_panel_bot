import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models import Payment, SubscriptionProvisioning
from app.services.subscription_provisioning import (
    SubscriptionProvisioningConflict, charge_and_stage_balance_subscription, snapshot_user_entitlement,
    stage_subscription_provisioning, start_subscription_dispatch,
)


async def _staged(db, user):
    user.balance = Decimal("1000")
    await db.commit()
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="balance",
                      payment_type="subscription", payment_method="balance", status="pending")
    intent = await charge_and_stage_balance_subscription(
        db, payment, user.id, baseline=snapshot_user_entitlement(user),
        entitlement={"target_expiry": "2027-01-01T00:00:00+00:00"},
        request_snapshot={"username": "stable-user"},
    )
    await db.commit()
    return payment, intent


async def test_provisioning_dispatch_is_fenced_across_sessions(db, make_user):
    user = await make_user()
    payment, intent = await _staged(db, user)
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def start():
        async with factory() as session:
            started = await start_subscription_dispatch(session, intent.id)
            assert not session.in_transaction()
            return started

    assert sorted(await asyncio.gather(start(), start())) == [False, True]
    await db.refresh(intent)
    assert intent.status == "dispatching" and intent.dispatch_started_at is not None
    await db.refresh(payment)
    assert payment.status == "provisioning"


async def test_provisioning_refuses_changed_account_before_dispatch(db, make_user):
    user = await make_user()
    _, intent = await _staged(db, user)
    user.device_addon_count = 2
    await db.commit()
    assert not await start_subscription_dispatch(db, intent.id)
    await db.refresh(intent)
    assert intent.status == "reconciliation_required" and intent.dispatch_started_at is None


async def test_provisioning_rejects_conflicting_intent_for_same_payment(db, make_user):
    user = await make_user()
    payment, intent = await _staged(db, user)
    intent_id = intent.id
    with pytest.raises(SubscriptionProvisioningConflict, match="provisioning_intent_mismatch"):
        await stage_subscription_provisioning(
            db, payment, user, baseline=intent.baseline,
            entitlement={"target_expiry": "2028-01-01T00:00:00+00:00"},
            request_snapshot=intent.request_snapshot,
        )
    await db.rollback()
    assert (await db.get(SubscriptionProvisioning, intent_id)).status == "prepared"


async def test_second_payment_cannot_stage_while_user_has_open_delivery(db, make_user):
    user = await make_user()
    _, intent = await _staged(db, user)
    intent_id = intent.id
    payment = Payment(user_id=user.id, amount=Decimal("200"), currency="RUB", provider="balance",
                      payment_type="subscription", payment_method="balance", status="pending")
    with pytest.raises(SubscriptionProvisioningConflict, match="user_provisioning_in_progress"):
        await charge_and_stage_balance_subscription(
            db, payment, user.id, baseline=snapshot_user_entitlement(user),
            entitlement={"target_expiry": "2027-02-01T00:00:00+00:00"},
            request_snapshot={"username": "stable-user"},
        )
    await db.rollback()
    assert (await db.get(SubscriptionProvisioning, intent_id)).status == "prepared"


@pytest.mark.parametrize("currency, method", [("USD", "balance"), ("XTR", "balance"), ("RUB", "card")])
async def test_balance_debit_rejects_other_currencies_and_methods(db, make_user, currency, method):
    user = await make_user(balance=Decimal("1000"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency=currency, provider="balance",
                      payment_type="subscription", payment_method=method, status="pending")
    with pytest.raises(SubscriptionProvisioningConflict, match="invalid_balance_purchase"):
        await charge_and_stage_balance_subscription(
            db, payment, user.id, baseline=snapshot_user_entitlement(user),
            entitlement={"expiry": "target"}, request_snapshot={"username": "stable"},
        )
    assert user.balance == Decimal("1000")


async def test_provisioning_finish_is_atomic_and_idempotent(db, make_user):
    from datetime import datetime, timezone
    from app.services.subscription_provisioning import finish_subscription_dispatch

    user = await make_user()
    payment, intent = await _staged(db, user)
    assert await start_subscription_dispatch(db, intent.id)
    calls = []
    def apply(current_user, current_payment, _intent):
        calls.append(current_payment.id)
        current_user.subscription_expires_at = datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert await finish_subscription_dispatch(db, intent.id, apply)
    assert await finish_subscription_dispatch(db, intent.id, apply)
    assert calls == [payment.id]
    await db.refresh(user)
    assert user.subscription_expires_at == datetime(2027, 1, 1, tzinfo=timezone.utc)


async def test_provisioning_finish_preserves_newer_account_changes(db, make_user):
    from app.services.subscription_provisioning import finish_subscription_dispatch

    user = await make_user()
    payment, intent = await _staged(db, user)
    assert await start_subscription_dispatch(db, intent.id)
    user.username = "new_username"
    await db.commit()
    assert not await finish_subscription_dispatch(db, intent.id, lambda *_: pytest.fail("must not overwrite"))
    await db.refresh(intent)
    await db.refresh(payment)
    assert intent.status == "reconciliation_required" and payment.status == "provisioning"


async def test_unpaid_balance_payment_cannot_be_staged(db, make_user):
    user = await make_user(balance=Decimal("1000"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="balance",
                      payment_type="subscription", status="pending")
    db.add(payment)
    await db.flush()
    with pytest.raises(SubscriptionProvisioningConflict, match="payment_not_confirmed"):
        await stage_subscription_provisioning(
            db, payment, user, baseline=snapshot_user_entitlement(user),
            entitlement={"expiry": "target"}, request_snapshot={"username": "stable"},
        )
    await db.rollback()


@pytest.mark.parametrize("status", ["charged_pending_provision", "autopay_reconciliation_required"])
async def test_balance_purchase_waits_for_unresolved_autopay(db, make_user, status):
    from datetime import datetime, timezone
    from app.models import AutopayAttempt

    user = await make_user(balance=Decimal("1000"))
    now = datetime.now(timezone.utc)
    db.add(AutopayAttempt(user_id=user.id, cycle_expires_at=now, scheduled_for=now,
                          attempt_no=1, status=status))
    await db.commit()
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="balance",
                      payment_type="subscription", payment_method="balance", status="pending")
    with pytest.raises(SubscriptionProvisioningConflict, match="autopay_in_progress"):
        await charge_and_stage_balance_subscription(
            db, payment, user.id, baseline=snapshot_user_entitlement(user),
            entitlement={}, request_snapshot={},
        )
    assert user.balance == Decimal("1000")


async def test_balance_debit_and_intent_roll_back_together(db, make_user):
    from app.models import SubscriptionBalanceDebit
    user = await make_user(balance=Decimal("1000"))
    user_id = user.id
    payment = Payment(user_id=user_id, amount=Decimal("100"), currency="RUB", provider="balance",
                      payment_type="subscription", payment_method="balance", status="pending")
    await charge_and_stage_balance_subscription(
        db, payment, user_id, baseline=snapshot_user_entitlement(user),
        entitlement={"expiry": "target"}, request_snapshot={"username": "stable"},
    )
    payment_id = payment.id
    await db.rollback()
    await db.refresh(user)
    assert user.balance == Decimal("1000.00")
    assert await db.get(Payment, payment_id) is None
    assert (await db.scalars(select(SubscriptionBalanceDebit))).all() == []


@pytest.mark.parametrize("confirmed", [False, True])
async def test_external_invoice_needs_provider_success_before_staging(db, make_user, confirmed):
    user = await make_user()
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="cispay",
                      payment_type="subscription", status="pending",
                      provider_confirmed_status="PAID" if confirmed else None)
    db.add(payment)
    await db.flush()
    args = dict(baseline=snapshot_user_entitlement(user), entitlement={"expiry": "target"},
                request_snapshot={"username": "stable"})
    if confirmed:
        intent = await stage_subscription_provisioning(db, payment, user, **args)
        assert intent.status == "prepared" and payment.status == "provisioning"
    else:
        with pytest.raises(SubscriptionProvisioningConflict, match="payment_not_confirmed"):
            await stage_subscription_provisioning(db, payment, user, **args)
    await db.rollback()


async def test_disputed_payment_is_not_dispatched(db, make_user):
    user = await make_user()
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="cispay",
                      payment_type="subscription", status="pending", provider_confirmed_status="PAID")
    db.add(payment)
    await db.flush()
    intent = await stage_subscription_provisioning(
        db, payment, user, baseline=snapshot_user_entitlement(user),
        entitlement={"expiry": "target"}, request_snapshot={"username": "stable"},
    )
    await db.commit()
    payment.provider_dispute_status = "DISPUTED"
    await db.commit()
    assert not await start_subscription_dispatch(db, intent.id)
    await db.refresh(intent)
    assert intent.status == "reconciliation_required"


async def test_unchecked_provider_event_blocks_dispatch(db, make_user):
    from datetime import datetime, timezone

    user = await make_user()
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="cispay",
                      payment_type="subscription", status="pending", provider_confirmed_status="PAID")
    db.add(payment)
    await db.flush()
    intent = await stage_subscription_provisioning(
        db, payment, user, baseline=snapshot_user_entitlement(user),
        entitlement={"expiry": "target"}, request_snapshot={"username": "stable"},
    )
    await db.commit()
    payment.status_check_requested_at = datetime.now(timezone.utc)
    await db.commit()
    assert not await start_subscription_dispatch(db, intent.id)
    await db.refresh(intent)
    assert intent.status == "reconciliation_required"


@pytest.mark.parametrize("matching", [False, True])
async def test_stars_receipt_must_match_reservation_and_amount(db, make_user, matching):
    from app.models import StarsReceipt
    user = await make_user(telegram_id=911000001)
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="XTR", provider="telegram_stars",
                      payment_type="subscription", status="pending", external_id="proof-charge",
                      provider_amount=Decimal("50"))
    db.add(payment)
    await db.flush()
    db.add(StarsReceipt(charge_id="proof-charge", kind="reservation", payload={
        "reservation_id": str(payment.uuid), "telegram_id": user.telegram_id,
        "stars_amount": 50 if matching else 51,
    }))
    await db.flush()
    args = dict(baseline=snapshot_user_entitlement(user), entitlement={"expiry": "target"},
                request_snapshot={"username": "stable"})
    if matching:
        assert (await stage_subscription_provisioning(db, payment, user, **args)).status == "prepared"
    else:
        with pytest.raises(SubscriptionProvisioningConflict, match="payment_not_confirmed"):
            await stage_subscription_provisioning(db, payment, user, **args)
    await db.rollback()


@pytest.mark.parametrize("purchase_status, disputed", [("pending", False), ("completed", False), ("completed", True)])
async def test_gift_activation_needs_a_completed_gift_purchase(db, make_user, purchase_status, disputed):
    from app.models import GiftCode
    from tests.test_gifts import _plan
    user = await make_user()
    plan, period = await _plan(db)
    purchase = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="balance",
                       payment_type="gift", status=purchase_status,
                       provider_dispute_status="DISPUTED" if disputed else None)
    activation = Payment(user_id=user.id, plan_id=plan.id, plan_period_id=period.id,
                         amount=Decimal("0"), currency="RUB", provider="gift",
                         payment_type="subscription", status="pending")
    db.add_all([purchase, activation])
    await db.flush()
    db.add(GiftCode(code="GIFT-PAID-PROOF", payment_id=purchase.id, purchaser_user_id=user.id,
                    plan_id=plan.id, plan_period_id=period.id,
                    activation_payment_id=activation.id, activated_by_user_id=user.id, status="activating"))
    await db.flush()
    args = dict(baseline=snapshot_user_entitlement(user), entitlement={"expiry": "target"},
                request_snapshot={"username": "stable"})
    if purchase_status == "completed" and not disputed:
        assert (await stage_subscription_provisioning(db, activation, user, **args)).status == "prepared"
    else:
        with pytest.raises(SubscriptionProvisioningConflict, match="payment_not_confirmed"):
            await stage_subscription_provisioning(db, activation, user, **args)
    await db.rollback()


async def test_gift_activation_must_match_gift_period(db, make_user):
    from app.models import GiftCode
    from tests.test_gifts import _plan

    user = await make_user()
    plan, period = await _plan(db)
    purchase = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="balance",
                       payment_type="gift", status="completed")
    activation = Payment(user_id=user.id, plan_id=plan.id, plan_period_id=None, amount=Decimal("0"),
                         currency="RUB", provider="gift", payment_type="subscription", status="pending")
    db.add_all([purchase, activation])
    await db.flush()
    db.add(GiftCode(code="GIFT-TERM-PROOF", payment_id=purchase.id, purchaser_user_id=user.id,
                    plan_id=plan.id, plan_period_id=period.id, activation_payment_id=activation.id,
                    activated_by_user_id=user.id, status="activating"))
    await db.flush()
    with pytest.raises(SubscriptionProvisioningConflict, match="payment_not_confirmed"):
        await stage_subscription_provisioning(
            db, activation, user, baseline=snapshot_user_entitlement(user),
            entitlement={"expiry": "target"}, request_snapshot={"username": "stable"},
        )
    await db.rollback()
