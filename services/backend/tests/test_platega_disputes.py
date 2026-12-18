import asyncio
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.v1 import webhooks
from app.models import GiftCode, GiftRefundHold, Payment
from app.services import payment_checker, payment_disputes, remnawave, telegram_notify
from app.services import platega as platega_svc
from app.services.health import health
from app.services.user import subscription_freeze
from app.tasks import balance_hold_sweep
from sqlalchemy import select


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, db):
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", factory)
    monkeypatch.setattr(payment_disputes, "AsyncSessionFactory", factory)
    monkeypatch.setattr(health, "remnawave_online", True)
    monkeypatch.setattr(webhooks.platega_svc, "verify_webhook_headers", lambda *_args: True)

    admin_events: list[dict] = []

    async def _notify_dispute(stage, **kwargs):
        admin_events.append({"stage": stage, **kwargs})

    async def _quiet(*_args, **_kwargs):
        return False

    user_messages: list[tuple[int, str]] = []

    async def _send_to_user(telegram_id, text, **_kwargs):
        user_messages.append((telegram_id, text))

    panel_calls: list[dict] = []

    async def _update_user(**kwargs):
        panel_calls.append(kwargs)
        return {"id": kwargs["remnawave_id"], "status": kwargs.get("status", "ACTIVE")}

    monkeypatch.setattr("app.services.notify._send", _quiet)
    monkeypatch.setattr(payment_disputes.notify, "notify_payment_dispute", _notify_dispute)
    monkeypatch.setattr(telegram_notify, "send_to_user", _send_to_user)
    monkeypatch.setattr(remnawave, "update_user", _update_user)
    return SimpleNamespace(admin_events=admin_events, user_messages=user_messages, panel_calls=panel_calls)


@pytest.fixture
def state(_isolate):
    return _isolate


def _request(body: dict):
    raw = json.dumps(body).encode()
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": raw, "more_body": False}

    return webhooks.Request({
        "type": "http",
        "method": "POST",
        "path": "/api/platega",
        "headers": [(b"x-merchantid", b"merchant"), (b"x-secret", b"secret")],
        "client": ("127.0.0.1", 12345),
        "scheme": "http",
        "server": ("testserver", 80),
        "query_string": b"",
    }, receive)


def _provider(monkeypatch, status):
    calls: list[str] = []

    async def _status(transaction_id):
        calls.append(transaction_id)
        await asyncio.sleep(0)
        return {"status": status}

    monkeypatch.setattr(platega_svc, "get_transaction_status", _status)
    return calls


def test_new_invoice_status_requires_matching_platega_identity_and_amount():
    info = {"id": "tx-1", "payload": "order-1", "status": "CONFIRMED",
            "paymentDetails": {"amount": "300.00", "currency": "RUB"}}
    assert platega_svc.verified_status(info, "tx-1", "order-1", Decimal("300")) == "CONFIRMED"
    for changed in ({"id": "tx-2"}, {"payload": "order-2"},
                    {"paymentDetails": {"amount": "301", "currency": "RUB"}},
                    {"paymentDetails": {"amount": "300", "currency": "USD"}}):
        with pytest.raises(platega_svc.PlategaError):
            platega_svc.verified_status({**info, **changed}, "tx-1", "order-1", Decimal("300"))
    with pytest.raises(platega_svc.PlategaError):
        platega_svc.verified_status(info, "tx-1", "order-1", None)
    # Older records did not retain the merchant's order reference.
    assert platega_svc.verified_status({"status": "CONFIRMED"}, "tx-1", None, None) == "CONFIRMED"


async def _payment(db, user, **overrides):
    values = dict(
        user_id=user.id, amount=Decimal("300.00"), currency="RUB", provider="platega",
        payment_type="balance", external_id="tx-1", status="pending",
    )
    values.update(overrides)
    payment = Payment(**values)
    db.add(payment)
    await db.commit()
    await db.refresh(payment)
    return payment


async def test_platega_webhook_rejects_mismatched_stored_order(db, make_user, monkeypatch):
    user = await make_user()
    payment = await _payment(db, user, provider_order_id="order-1")
    monkeypatch.setattr(platega_svc, "verify_webhook_headers", lambda *_args: True)
    with pytest.raises(HTTPException) as error:
        await webhooks.platega_webhook(_request({"id": "tx-1", "payload": "other", "status": "CONFIRMED"}), db)
    assert error.value.status_code == 400
    await db.refresh(payment)
    assert payment.status == "pending" and payment.status_check_requested_at is None


async def test_platega_status_with_wrong_amount_does_not_credit(db, make_user, monkeypatch):
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user, provider_order_id="order-1", provider_amount=Decimal("300"))

    async def wrong_amount(_transaction_id):
        return {"id": "tx-1", "payload": "order-1", "status": "CONFIRMED",
                "paymentDetails": {"amount": "301", "currency": "RUB"}}

    monkeypatch.setattr(platega_svc, "get_transaction_status", wrong_amount)
    result = await payment_checker.check_payment_outcome(payment.id, "webhook")
    await db.refresh(payment)
    await db.refresh(user)
    assert result.status == "error"
    assert payment.status == "pending" and user.balance == Decimal("0")


async def test_platega_chargeback_with_wrong_order_does_not_debit(db, make_user, monkeypatch):
    user = await make_user(balance=Decimal("300"))
    payment = await _payment(db, user, status="completed", provider_order_id="order-1",
                             provider_amount=Decimal("300"),
                             status_check_requested_at=datetime.now(timezone.utc))

    async def wrong_order(_transaction_id):
        return {"id": "tx-1", "payload": "order-2", "status": "CHARGEBACKED",
                "paymentDetails": {"amount": "300", "currency": "RUB"}}

    monkeypatch.setattr(platega_svc, "get_transaction_status", wrong_order)
    assert await payment_disputes.check_settled_payment(payment.id) == "error"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "completed" and user.balance == Decimal("300")
    assert payment.status_check_requested_at is not None


async def _webhook(db, monkeypatch, external_id, claimed):
    queued: list[int] = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)
    response = await webhooks.platega_webhook(_request({"id": external_id, "status": claimed}), db)
    assert response == {"ok": True}
    await db.commit()
    return queued


async def test_new_refund_webhook_supersedes_stale_settled_status(db, make_user, monkeypatch, state):
    user = await make_user(balance=Decimal("500"))
    payment = await _payment(db, user, status="completed", status_check_requested_at=datetime.now(timezone.utc))
    started = asyncio.Event()
    release = asyncio.Event()

    async def stale(_transaction_id):
        started.set()
        await release.wait()
        return {"status": "CONFIRMED"}

    monkeypatch.setattr(platega_svc, "get_transaction_status", stale)
    checking = asyncio.create_task(payment_disputes.check_settled_payment(payment.id))
    try:
        await asyncio.wait_for(started.wait(), 2)
        assert await _webhook(db, monkeypatch, payment.external_id, "CHARGEBACKED") == [payment.id]
        release.set()
        assert await asyncio.wait_for(checking, 2) == "processing"
    finally:
        release.set()
        await checking
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "completed" and payment.status_check_requested_at is not None
    assert user.balance == Decimal("500")
    _provider(monkeypatch, "CHARGEBACKED")
    assert await payment_disputes.check_settled_payment(payment.id) == "refunded"
    await db.refresh(user)
    assert user.balance == Decimal("200")


async def _credit_through_checker(db, monkeypatch, user, payment):
    _provider(monkeypatch, "CONFIRMED")
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
    await db.refresh(user)
    await db.refresh(payment)
    assert user.balance == Decimal("300.00")


# ─── Repeated Confirmed ──────────────────────────────────────────────────────

async def test_repeated_confirmed_webhook_never_credits_twice(db, make_user, monkeypatch, state):
    user = await make_user(telegram_id=710000001)
    payment = await _payment(db, user)
    await _credit_through_checker(db, monkeypatch, user, payment)

    queued = await _webhook(db, monkeypatch, "tx-1", "CONFIRMED")
    await _webhook(db, monkeypatch, "tx-1", "CONFIRMED")

    assert queued == []
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status_check_requested_at is None
    assert user.balance == Decimal("300.00")
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
    await db.refresh(user)
    assert user.balance == Decimal("300.00")


async def test_dispute_cycle_confirmed_again_credits_once(db, make_user, monkeypatch, state):
    user = await make_user(telegram_id=710000002)
    payment = await _payment(db, user)
    await _credit_through_checker(db, monkeypatch, user, payment)

    queued = await _webhook(db, monkeypatch, "tx-1", "DISPUTED")
    assert queued == [payment.id]
    _provider(monkeypatch, "DISPUTED")
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
    await db.refresh(payment)
    assert payment.provider_dispute_status == "DISPUTED"
    assert payment.status_check_requested_at is None
    assert [event["stage"] for event in state.admin_events] == ["disputed"]

    _provider(monkeypatch, "DISPUTED")
    await _webhook(db, monkeypatch, "tx-1", "DISPUTED")
    await payment_checker.check_payment_by_id(payment.id, "webhook")
    assert [event["stage"] for event in state.admin_events] == ["disputed"]

    queued = await _webhook(db, monkeypatch, "tx-1", "CONFIRMED")
    assert queued == [payment.id]
    _provider(monkeypatch, "CONFIRMED")
    await payment_checker.check_payment_by_id(payment.id, "webhook")

    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "completed"
    assert payment.provider_dispute_status is None
    assert user.balance == Decimal("300.00")
    assert [event["stage"] for event in state.admin_events] == ["disputed", "resolved"]

    assert await _webhook(db, monkeypatch, "tx-1", "CONFIRMED") == []
    await db.refresh(user)
    assert user.balance == Decimal("300.00")


async def test_concurrent_confirmed_checks_credit_once(db, make_user, monkeypatch, state):
    user = await make_user(telegram_id=710000003)
    payment = await _payment(db, user)
    _provider(monkeypatch, "CONFIRMED")

    results = await asyncio.gather(
        payment_checker.check_payment_by_id(payment.id, "webhook"),
        payment_checker.check_payment_by_id(payment.id, "auto_check"),
        payment_checker.check_payment_by_id(payment.id, "manual_check"),
    )

    assert set(results) <= {"completed", "processing"}
    await db.refresh(user)
    assert user.balance == Decimal("300.00")


# ─── Pending dispute ─────────────────────────────────────────────────────────

async def test_pending_disputed_payment_is_tracked_and_not_timed_out(db, make_user, monkeypatch, state):
    user = await make_user(telegram_id=710000004)
    payment = await _payment(db, user, created_at=datetime.now(timezone.utc) - timedelta(days=30))
    _provider(monkeypatch, "DISPUTED")

    assert await payment_checker.check_payment_by_id(payment.id, "auto_check") == "pending"
    await db.refresh(payment)
    assert payment.status == "pending"
    assert payment.provider_dispute_status == "DISPUTED"

    did_timeout, _, _ = await payment_checker._timeout_payment(
        payment.id, datetime.now(timezone.utc), timedelta(minutes=1), timedelta(hours=1)
    )
    assert did_timeout is False
    await db.refresh(payment)
    assert payment.status == "pending"

    _provider(monkeypatch, "CONFIRMED")
    assert await payment_checker.check_payment_by_id(payment.id, "auto_check") == "completed"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.provider_dispute_status is None
    assert user.balance == Decimal("300.00")


# ─── Chargeback ──────────────────────────────────────────────────────────────

async def _chargeback(db, monkeypatch, payment):
    queued = await _webhook(db, monkeypatch, payment.external_id, "CHARGEBACKED")
    assert queued == [payment.id]
    _provider(monkeypatch, "CHARGEBACKED")
    return await payment_checker.check_payment_by_id(payment.id, "webhook")


async def test_chargeback_debits_balance_once_and_marks_refund(db, make_user, monkeypatch, state):
    user = await make_user(telegram_id=710000005, balance=Decimal("200.00"))
    payment = await _payment(db, user, status="completed")

    assert await _chargeback(db, monkeypatch, payment) == "refunded"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "refunded"
    assert payment.provider_dispute_status == "CHARGEBACKED"
    assert user.balance == Decimal("-100.00")
    assert state.admin_events[-1]["stage"] == "chargebacked"

    assert await _webhook(db, monkeypatch, "tx-1", "CHARGEBACKED") == []
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "refunded"
    await db.refresh(user)
    assert user.balance == Decimal("-100.00")

    _provider(monkeypatch, "CONFIRMED")
    assert await payment_checker.check_payment_by_id(payment.id, "manual_check") == "refunded"
    await db.refresh(user)
    assert user.balance == Decimal("-100.00")


async def test_concurrent_chargeback_checks_debit_once(db, make_user, monkeypatch, state):
    user = await make_user(telegram_id=710000006, balance=Decimal("300.00"))
    payment = await _payment(db, user, status="completed", status_check_requested_at=datetime.now(timezone.utc))
    _provider(monkeypatch, "CHARGEBACKED")

    await asyncio.gather(
        payment_disputes.check_settled_payment(payment.id),
        payment_disputes.check_settled_payment(payment.id),
        payment_disputes.check_settled_payment(payment.id),
    )

    await db.refresh(user)
    assert user.balance == Decimal("0.00")


async def test_chargeback_with_positive_balance_keeps_subscription(db, make_user, monkeypatch, state):
    expires = datetime.now(timezone.utc) + timedelta(days=20)
    user = await make_user(
        telegram_id=710000007, balance=Decimal("500.00"),
        subscription_status="active", subscription_expires_at=expires,
    )
    payment = await _payment(db, user, status="completed")

    await _chargeback(db, monkeypatch, payment)

    await db.refresh(user)
    assert user.balance == Decimal("200.00")
    assert user.subscription_frozen_at is None
    assert user.subscription_status == "active"
    assert state.panel_calls == []


async def test_chargeback_into_debt_freezes_subscription(db, make_user, monkeypatch, state):
    expires = datetime.now(timezone.utc) + timedelta(days=10)
    user = await make_user(
        telegram_id=710000008, remnawave_numeric_id=4242, balance=Decimal("50.00"),
        subscription_status="active", subscription_expires_at=expires,
    )
    payment = await _payment(db, user, status="completed")

    await _chargeback(db, monkeypatch, payment)

    await db.refresh(user)
    assert user.balance == Decimal("-250.00")
    assert user.subscription_status == "inactive"
    assert user.subscription_expires_at is None
    assert user.subscription_state_locked is True
    assert user.subscription_frozen_at is not None
    assert abs(user.subscription_frozen_seconds - 10 * 86400) < 120
    assert state.panel_calls[-1]["status"] == "DISABLED"
    assert state.panel_calls[-1]["remnawave_id"] == 4242
    assert state.admin_events[-1]["subscription_frozen"] is True
    assert any("приостановлена" in text for _, text in state.user_messages)


async def test_chargeback_of_pending_payment_fails_without_debit(db, make_user, monkeypatch, state):
    user = await make_user(telegram_id=710000009, balance=Decimal("10.00"))
    payment = await _payment(db, user)
    _provider(monkeypatch, "CHARGEBACKED")

    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "failed"
    await db.refresh(user)
    assert user.balance == Decimal("10.00")


async def test_provider_error_keeps_settled_check_queued(db, make_user, monkeypatch, state):
    user = await make_user(telegram_id=710000010, balance=Decimal("300.00"))
    payment = await _payment(db, user, status="completed", status_check_requested_at=datetime.now(timezone.utc))

    async def _boom(_transaction_id):
        raise platega_svc.PlategaError("unavailable")

    monkeypatch.setattr(platega_svc, "get_transaction_status", _boom)
    assert await payment_disputes.check_settled_payment(payment.id) == "error"
    await db.refresh(payment)
    assert payment.status == "completed"
    assert payment.status_check_requested_at is not None

    _provider(monkeypatch, "CHARGEBACKED")
    await payment_checker._run_settled_checks()
    await db.refresh(payment)
    assert payment.status == "refunded"


# ─── Freeze and unfreeze ─────────────────────────────────────────────────────

@pytest.mark.parametrize("shortfall", [False, True])
async def test_refund_records_the_actual_provider_payment_for_an_activated_gift(db, make_user, state, shortfall):
    buyer = await make_user(balance=Decimal("500"))
    recipient = await make_user()
    provider_payment = await _payment(db, buyer, status="completed", amount=Decimal("300"),
                                      payment_type="balance" if shortfall else "gift")
    gift_payment = provider_payment
    if shortfall:
        gift_payment = Payment(user_id=buyer.id, amount=Decimal("300"), currency="RUB", provider="balance",
                               payment_type="gift", status="completed")
        db.add(gift_payment)
        await db.flush()
        provider_payment.pending_purchase_result_payment_id = gift_payment.id
        provider_payment.pending_purchase_is_gift = True
    gift = GiftCode(code="GIFT-REFUNDPROOF", payment_id=gift_payment.id, purchaser_user_id=buyer.id,
                    status="activated", activated_by_user_id=recipient.id, activated_at=datetime.now(timezone.utc))
    db.add(gift)
    await db.commit()

    assert await payment_disputes._apply_settled_status(db, provider_payment, "CHARGEBACKED") == "refunded"
    hold = (await db.scalars(select(GiftRefundHold).where(GiftRefundHold.gift_id == gift.id))).one()
    assert hold.payment_id == provider_payment.id
    await db.refresh(gift)
    assert gift.status == "revoked"


async def test_unverified_refund_gift_link_is_held_for_review(db, make_user, state):
    from app.services import gifts

    buyer = await make_user(balance=Decimal("500"))
    recipient = await make_user()
    payment = await _payment(db, buyer, status="completed", amount=Decimal("300"), payment_type="balance")
    gift = GiftCode(code="GIFT-UNCLEARLINK", payment_id=payment.id, purchaser_user_id=buyer.id, status="available")
    db.add(gift)
    await db.commit()
    assert await payment_disputes._apply_settled_status(db, payment, "CHARGEBACKED") == "refunded"
    await db.refresh(gift)
    assert gift.status == "review"
    result = await gifts.apply_gift_code(db, recipient, gift.code)
    assert result["status"] == "error" and result["reason"] == "gift_review_required"
    await db.refresh(gift)
    assert gift.status == "review"

async def _frozen_user(db, make_user, days=10, balance="-250.00", **overrides):
    expires = datetime.now(timezone.utc) + timedelta(days=days)
    user = await make_user(
        remnawave_numeric_id=7001, balance=Decimal(balance),
        subscription_status="active", subscription_expires_at=expires, **overrides,
    )
    assert await subscription_freeze.enforce_balance_hold(db, user.id) == subscription_freeze.FROZEN
    await db.refresh(user)
    return user


async def test_freeze_disables_panel_without_open_database_transaction(db, make_user, monkeypatch):
    user = await make_user(
        remnawave_numeric_id=7002, balance=Decimal("-1.00"), subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=2),
    )
    observed = []

    async def disable(**kwargs):
        observed.append(db.in_transaction())
        return {"id": kwargs["remnawave_id"]}

    monkeypatch.setattr(remnawave, "update_user", disable)
    assert await subscription_freeze.enforce_balance_hold(db, user.id) == subscription_freeze.FROZEN
    assert observed == [False]


async def test_topup_that_clears_debt_unfreezes_subscription(db, make_user, monkeypatch, state):
    user = await _frozen_user(db, make_user, telegram_id=710000011)
    frozen_seconds = user.subscription_frozen_seconds
    pushed: list[dict] = []

    async def _provision(db_, user_, expire_at, **kwargs):
        pushed.append({"expire_at": expire_at, **kwargs})
        user_.subscription_status = "active"
        user_.subscription_expires_at = expire_at
        user_.subscription_state_locked = False
        await db_.commit()
        return user_

    monkeypatch.setattr(subscription_freeze, "provision_remnawave", _provision)

    topup = await _payment(db, user, amount=Decimal("250.00"), external_id="tx-topup")
    _provider(monkeypatch, "CONFIRMED")
    assert await payment_checker.check_payment_by_id(topup.id, "webhook") == "completed"

    await db.refresh(user)
    assert user.balance == Decimal("0.00")
    assert user.subscription_frozen_at is None
    assert user.subscription_frozen_seconds is None
    assert user.subscription_status == "active"
    expected = datetime.now(timezone.utc) + timedelta(seconds=frozen_seconds)
    assert abs((user.subscription_expires_at - expected).total_seconds()) < 120
    assert len(pushed) == 1
    assert any("возобновлена" in text for _, text in state.user_messages)


async def test_partial_topup_keeps_subscription_frozen(db, make_user, monkeypatch, state):
    user = await _frozen_user(db, make_user, telegram_id=710000012)
    frozen_seconds = user.subscription_frozen_seconds

    topup = await _payment(db, user, amount=Decimal("100.00"), external_id="tx-partial")
    _provider(monkeypatch, "CONFIRMED")
    await payment_checker.check_payment_by_id(topup.id, "webhook")

    await db.refresh(user)
    assert user.balance == Decimal("-150.00")
    assert user.subscription_frozen_at is not None
    assert user.subscription_frozen_seconds == frozen_seconds
    assert user.subscription_status == "inactive"


async def test_repeated_freeze_does_not_double_count_days(db, make_user, state):
    user = await _frozen_user(db, make_user, telegram_id=710000013)
    frozen_seconds = user.subscription_frozen_seconds

    assert await subscription_freeze.enforce_balance_hold(db, user.id) == subscription_freeze.UNCHANGED
    await db.refresh(user)
    assert user.subscription_frozen_seconds == frozen_seconds


async def test_paid_term_while_in_debt_merges_into_frozen_days(db, make_user, state):
    user = await _frozen_user(db, make_user, telegram_id=710000014, days=10)
    first = user.subscription_frozen_at
    user.subscription_status = "active"
    user.subscription_expires_at = datetime.now(timezone.utc) + timedelta(days=30)
    user.subscription_state_locked = False
    await db.commit()

    assert await subscription_freeze.enforce_balance_hold(db, user.id) == subscription_freeze.FROZEN
    await db.refresh(user)
    assert abs(user.subscription_frozen_seconds - 40 * 86400) < 240
    assert user.subscription_frozen_at == first
    assert user.subscription_expires_at is None


async def test_failed_unfreeze_keeps_frozen_state_for_retry(db, make_user, monkeypatch, state):
    user = await _frozen_user(db, make_user, telegram_id=710000015)
    user.balance = Decimal("10.00")
    await db.commit()

    async def _provision(*_args, **_kwargs):
        raise remnawave.RemnawaveError("panel down")

    monkeypatch.setattr(subscription_freeze, "provision_remnawave", _provision)
    assert await subscription_freeze.enforce_balance_hold(db, user.id) == subscription_freeze.UNCHANGED
    await db.refresh(user)
    assert user.subscription_frozen_at is not None
    assert user.subscription_frozen_seconds is not None
    assert user.subscription_state_locked is True


async def test_device_addons_follow_the_unfrozen_term(db, make_user, monkeypatch, state):
    user = await _frozen_user(
        db, make_user, telegram_id=710000016,
        device_addon_count=2, device_addon_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
    )
    user.balance = Decimal("5.00")
    await db.commit()
    seen: list[datetime | None] = []

    async def _provision(db_, user_, expire_at, **_kwargs):
        seen.append(user_.device_addon_expires_at)
        user_.subscription_status = "active"
        user_.subscription_expires_at = expire_at
        await db_.commit()
        return user_

    monkeypatch.setattr(subscription_freeze, "provision_remnawave", _provision)
    assert await subscription_freeze.enforce_balance_hold(db, user.id) == subscription_freeze.UNFROZEN
    await db.refresh(user)
    assert seen == [user.subscription_expires_at]
    assert user.device_addon_count == 2


# ─── Sweep ───────────────────────────────────────────────────────────────────

async def test_sweep_freezes_negative_balances_and_unfreezes_recovered_ones(db, make_user, monkeypatch, state):
    debtor = await make_user(
        telegram_id=710000017, remnawave_numeric_id=7101, balance=Decimal("-1.00"),
        subscription_status="active", subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=5),
    )
    healthy = await make_user(
        telegram_id=710000018, balance=Decimal("1.00"),
        subscription_status="active", subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=5),
    )
    expired_debtor = await make_user(
        telegram_id=710000019, balance=Decimal("-5.00"),
        subscription_status="expired", subscription_expires_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    monkeypatch.setattr(balance_hold_sweep, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))

    counts = await balance_hold_sweep.sweep_balance_holds()

    assert counts == {"frozen": 1, "unfrozen": 0}
    for user in (debtor, healthy, expired_debtor):
        await db.refresh(user)
    assert debtor.subscription_frozen_at is not None
    assert healthy.subscription_frozen_at is None
    assert expired_debtor.subscription_frozen_at is None

    debtor.balance = Decimal("0.00")
    await db.commit()

    async def _provision(db_, user_, expire_at, **_kwargs):
        user_.subscription_status = "active"
        user_.subscription_expires_at = expire_at
        user_.subscription_state_locked = False
        await db_.commit()
        return user_

    monkeypatch.setattr(subscription_freeze, "provision_remnawave", _provision)
    assert await balance_hold_sweep.sweep_balance_holds() == {"frozen": 0, "unfrozen": 1}
    await db.refresh(debtor)
    assert debtor.subscription_frozen_at is None
    assert debtor.subscription_status == "active"


# ─── API surface ─────────────────────────────────────────────────────────────

async def test_cabinet_history_shows_chargeback_as_negative_refund(db, make_user, client, cabinet_auth, monkeypatch, state):
    async def _quiet(*_args, **_kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _quiet)
    user = await make_user(telegram_id=710000020, balance=Decimal("300.00"))
    payment = await _payment(db, user, status="completed")
    await _chargeback(db, monkeypatch, payment)
    await db.refresh(payment)

    response = await client.get("/api/me/balance/history", headers=cabinet_auth(user))

    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["status"] == "refunded"
    assert Decimal(item["amount"]) == Decimal("-300.00")


async def test_cabinet_profile_exposes_frozen_term(db, make_user, client, cabinet_auth, monkeypatch, state):
    async def _quiet(*_args, **_kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _quiet)
    user = await _frozen_user(db, make_user, telegram_id=710000021)

    response = await client.get("/api/me", headers=cabinet_auth(user))

    assert response.status_code == 200
    body = response.json()
    assert body["subscription_frozen_at"] is not None
    assert body["subscription_frozen_seconds"] == user.subscription_frozen_seconds
    assert body["subscription_expires_at"] is None

