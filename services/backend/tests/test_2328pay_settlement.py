import base64
import asyncio
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models import InvoiceCallback, Payment, PaymentProviderSettings
from sqlalchemy import select
from app.services import pay2328, payment_checker
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import set_secret

PROJECT_UUID = "d27a6b44-50a8-4e27-a908-d7e9d16e68e1"
API_KEY = "2328-api-key-test"
PAYMENT_UUID = "b6f6a9fb-09f4-4fb9-a897-1d2ffed50a01"
ORDER_ID = "ttx_2328pay_order"
PROVIDER_AMOUNT = Decimal("102.50")


@pytest.fixture(autouse=True)
def _disable_payment_failure_notifications(monkeypatch):
    async def ignore_notification(*args, **kwargs):
        return None

    monkeypatch.setattr(payment_checker.notify, "_send", ignore_notification)
    monkeypatch.setattr(payment_checker.payment_checker, "request_check", lambda *_args: None)


def _sign(payload: dict) -> str:
    unsigned = {key: value for key, value in payload.items() if key != "sign"}
    body = json.dumps(
        unsigned,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    encoded_body = base64.b64encode(body)
    return hmac.new(API_KEY.encode("utf-8"), encoded_body, hashlib.sha256).hexdigest()


def _webhook(**overrides) -> dict:
    payload = {
        "uuid": PAYMENT_UUID,
        "order_id": ORDER_ID,
        "payment_status": "paid",
        "amount": "0.01",
        "currency": "BTC",
        "payment_amount": "999999",
    }
    payload.update(overrides)
    payload["sign"] = _sign(payload)
    return payload


async def _configured(db) -> None:
    db.add(
        PaymentProviderSettings(
            provider="2328pay",
            webhook_path="/api/2328pay",
            payment_timeout_minutes=60,
        )
    )
    await set_secret(db, "2328pay_merchant_id", SecretCategory.PAYMENTS, PROJECT_UUID)
    await set_secret(db, "2328pay_api_key", SecretCategory.PAYMENTS, API_KEY)
    await db.commit()


async def _payment(db, user) -> Payment:
    payment = Payment(
        user_id=user.id,
        amount=Decimal("100.00"),
        provider="2328pay",
        external_id=PAYMENT_UUID,
        provider_amount=PROVIDER_AMOUNT,
        provider_order_id=ORDER_ID,
        currency="RUB",
        status="pending",
        payment_type="balance",
        payment_method="crypto",
        settles_in_rub=False,
    )
    db.add(payment)
    await db.commit()
    return payment


def _install_provider_status(monkeypatch, db, provider_status: str):
    monkeypatch.setattr(
        payment_checker,
        "AsyncSessionFactory",
        async_sessionmaker(db.bind, expire_on_commit=False),
    )
    calls = []

    async def request(path, credentials, body):
        calls.append((path, credentials, body))
        result = {
            "uuid": PAYMENT_UUID,
            "order_id": ORDER_ID,
            "amount": str(PROVIDER_AMOUNT),
            "currency": "RUB",
            "payment_status": provider_status,
        }
        if provider_status in pay2328.SUCCESS_STATUSES:
            result["payment_amount"] = "0.00123456"
        return result

    monkeypatch.setattr(pay2328, "_request", request)
    return calls


@pytest.mark.parametrize("provider_status", ["paid", "overpaid"])
async def test_signed_webhook_only_queues_authoritative_check_and_settles_once(
    db, client, make_user, monkeypatch, provider_status,
):
    await _configured(db)
    user = await make_user()
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(payment_checker.payment_checker, "request_check", queued.append)

    payload = _webhook()
    response = await client.post("/api/2328pay", json=payload)

    assert response.status_code == 200
    assert queued == [payment.id]
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "pending"
    assert payment.provider_confirmed_status is None
    assert payment.status_check_requested_at is not None
    assert user.balance == Decimal("0")
    await db.commit()

    calls = _install_provider_status(monkeypatch, db, provider_status)
    result = await payment_checker.check_payment_by_id(payment.id, "webhook")

    await db.refresh(payment)
    await db.refresh(user)
    assert result == "completed"
    assert payment.provider_confirmed_status == provider_status
    assert payment.status == "completed"
    assert payment.confirmation_method == "webhook"
    assert user.balance == Decimal("100.00")
    assert len(calls) == 1
    assert calls[0][0] == "/v1/payment/info"
    assert calls[0][2] == {"uuid": PAYMENT_UUID, "order_id": ORDER_ID}
    await db.commit()

    repeated = await client.post("/api/2328pay", json=payload)
    assert repeated.status_code == 200
    assert queued == [payment.id]
    await db.commit()
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
    await db.refresh(user)
    assert user.balance == Decimal("100.00")
    assert len(calls) == 1


async def test_webhook_rejects_invalid_signature_without_queueing(db, client, make_user, monkeypatch):
    await _configured(db)
    user = await make_user()
    await _payment(db, user)
    monkeypatch.setattr(
        payment_checker.payment_checker,
        "request_check",
        lambda _: pytest.fail("Invalid signatures must not queue provider checks"),
    )
    payload = _webhook()
    payload["sign"] = "0" * 64

    response = await client.post("/api/2328pay", json=payload)

    assert response.status_code == 400
    assert response.json()["detail"] == "invalid_payment_webhook_signature"


async def test_webhook_order_mismatch_is_rejected_without_queueing(db, client, make_user, monkeypatch):
    await _configured(db)
    user = await make_user()
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(payment_checker.payment_checker, "request_check", queued.append)

    response = await client.post("/api/2328pay", json=_webhook(order_id="another-order"))

    assert response.status_code == 400
    assert response.json()["detail"] == "invalid_payment_webhook"
    assert queued == []
    await db.rollback()
    await db.refresh(payment)
    assert payment.status_check_requested_at is None
    assert payment.provider_confirmed_status is None


async def test_pending_provider_status_does_not_credit_or_confirm_payment(db, make_user, monkeypatch):
    await _configured(db)
    user = await make_user()
    payment = await _payment(db, user)
    calls = _install_provider_status(monkeypatch, db, "pending")

    result = await payment_checker.check_payment_by_id(payment.id, "manual_check")

    await db.refresh(payment)
    await db.refresh(user)
    assert result == "pending"
    assert payment.status == "pending"
    assert payment.provider_confirmed_status is None
    assert payment.status_check_requested_at is None
    assert user.balance == Decimal("0")
    assert len(calls) == 1


async def test_underpaid_payment_is_marked_wrong_amount_without_credit(db, make_user, monkeypatch):
    await _configured(db)
    user = await make_user()
    payment = await _payment(db, user)
    _install_provider_status(monkeypatch, db, "underpaid")

    result = await payment_checker.check_payment_by_id(payment.id, "manual_check")

    await db.refresh(payment)
    await db.refresh(user)
    assert result == "wrong_amount"
    assert payment.status == "wrong_amount"
    assert payment.confirmation_method == "manual_check"
    assert user.balance == Decimal("0")


async def test_aml_lock_stays_unsettled_and_never_credits(db, make_user, monkeypatch):
    await _configured(db)
    user = await make_user()
    payment = await _payment(db, user)
    _install_provider_status(monkeypatch, db, "aml_lock")

    result = await payment_checker.check_payment_by_id(payment.id, "manual_check")

    await db.refresh(payment)
    await db.refresh(user)
    assert result == "pending"
    assert payment.status == "pending"
    assert payment.provider_confirmed_status is None
    assert payment.provider_dispute_status == "aml_lock"
    assert user.balance == Decimal("0")


@pytest.mark.parametrize("provider_status", ["refund_process", "refund_paid", "refund_fail"])
async def test_refund_status_requires_reconciliation_before_any_credit_or_failure(
    db, make_user, monkeypatch, provider_status,
):
    await _configured(db)
    user = await make_user()
    payment = await _payment(db, user)
    _install_provider_status(monkeypatch, db, provider_status)
    assert await payment_checker.check_payment_by_id(payment.id, "manual_check") == "processing"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "reconciliation"
    assert payment.provider_dispute_status == provider_status
    assert user.balance == Decimal("0")
    assert await payment_checker.check_payment_by_id(payment.id, "manual_check") == "processing"


async def test_stored_refund_failure_confirmation_is_not_treated_as_unpaid(db, make_user, monkeypatch):
    await _configured(db)
    user = await make_user()
    payment = await _payment(db, user)
    payment.provider_confirmed_status = "refund_fail"
    await db.commit()
    calls = _install_provider_status(monkeypatch, db, "refund_fail")
    assert await payment_checker.check_payment_by_id(payment.id, "manual_check") == "processing"
    await db.refresh(payment)
    assert payment.status == "reconciliation" and payment.provider_dispute_status == "refund_fail"
    assert not calls


async def test_late_payment_after_cancel_is_fenced_for_reconciliation(db, client, make_user, monkeypatch):
    await _configured(db)
    monkeypatch.setattr(payment_checker.payment_checker, "request_check", lambda _: None)
    user = await make_user()
    payment = await _payment(db, user)
    _install_provider_status(monkeypatch, db, "cancel")
    assert await payment_checker.check_payment_by_id(payment.id, "auto_check") == "pending"
    await db.refresh(payment)
    assert payment.provider_dispute_status == "cancel" and payment.status == "pending"
    _install_provider_status(monkeypatch, db, "paid")
    response = await client.post("/api/2328pay", json=_webhook(payment_status="paid"))
    assert response.status_code == 200
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(user)
    await db.refresh(payment)
    assert user.balance == Decimal("0.00") and payment.status == "reconciliation"


async def test_historical_reconciliation_never_credits_automatically(db, client, make_user, monkeypatch):
    await _configured(db)
    monkeypatch.setattr(payment_checker.payment_checker, "request_check", lambda _: None)
    user = await make_user()
    payment = await _payment(db, user)
    payment.status = "reconciliation"
    payment.provider_confirmed_status = "cancel"
    payment.provider_dispute_status = "cancel"
    await db.commit()
    calls = _install_provider_status(monkeypatch, db, "paid")

    response = await client.post("/api/2328pay", json=_webhook(payment_status="paid"))
    assert response.status_code == 200
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(user)
    await db.refresh(payment)
    assert payment.status == "reconciliation"
    assert payment.provider_confirmed_status == "cancel"
    assert payment.status_check_requested_at is not None
    assert user.balance == Decimal("0")
    assert not calls


async def test_refund_reports_are_retained_without_overwriting_reconciliation_evidence(db, client, make_user):
    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    payment.status = "reconciliation"
    payment.provider_confirmed_status = "cancel"
    payment.provider_dispute_status = "cancel"
    await db.commit()
    for status, refund_id in (("refund_process", "initial"), ("refund_paid", "first"),
                              ("refund_paid", "second"), ("refund_paid", "second")):
        assert (await client.post("/api/2328pay", json=_webhook(payment_status=status, refund_id=refund_id))).status_code == 200
    await db.refresh(payment)
    await db.refresh(user)
    callbacks = (await db.scalars(select(InvoiceCallback).where(InvoiceCallback.external_id == PAYMENT_UUID))).all()
    assert {row.payload["claimed_status"] for row in callbacks} == {"refund_process", "refund_paid"}
    assert len(callbacks) == 3
    assert {row.payload["reported_refund_id"] for row in callbacks} == {"initial", "first", "second"}
    assert payment.provider_confirmed_status == payment.provider_dispute_status == "cancel"
    assert payment.status == "reconciliation" and user.balance == Decimal("0")


async def test_pending_refund_report_fences_stale_provider_paid_result(db, client, make_user, monkeypatch):
    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    calls = _install_provider_status(monkeypatch, db, "paid")
    assert (await client.post("/api/2328pay", json=_webhook(payment_status="refund_paid"))).status_code == 200
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "reconciliation" and user.balance == Decimal("0")
    assert not calls


async def test_early_refund_report_is_preserved_when_invoice_identity_is_not_yet_saved(db, client, make_user):
    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    payment.status = "creating"
    payment.external_id = None
    await db.commit()
    response = await client.post("/api/2328pay", json=_webhook(payment_status="refund_paid", refund_id="early"))
    assert response.status_code == 200
    await db.refresh(payment)
    report = (await db.scalars(select(InvoiceCallback).where(InvoiceCallback.external_id == PAYMENT_UUID))).one()
    assert payment.status == "creating" and payment.external_id == PAYMENT_UUID
    assert report.payload["claimed_status"] == "refund_paid" and report.payload["payment_id"] == payment.id


async def test_recovering_invoice_does_not_ignore_earlier_refund_report(db, client, make_user, monkeypatch):
    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    payment.status = "creating"
    payment.external_id = None
    await db.commit()
    assert (await client.post("/api/2328pay", json=_webhook(payment_status="refund_paid"))).status_code == 200
    _install_provider_status(monkeypatch, db, "paid")
    await payment_checker._recover_creating_payments()
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "reconciliation" and user.balance == Decimal("0")
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"


async def test_recovery_discards_old_status_when_new_webhook_arrives_during_lookup(db, make_user, monkeypatch):
    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    payment.status = "creating"
    payment_checker.mark_payment_check_requested(payment)
    await db.commit()
    _install_provider_status(monkeypatch, db, "paid")
    original_request = pay2328._request
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def concurrent_event(*args, **kwargs):
        async with factory() as concurrent:
            current = await concurrent.scalar(select(Payment).where(Payment.id == payment.id).with_for_update())
            payment_checker.mark_payment_check_requested(current)
            await concurrent.commit()
        return await original_request(*args, **kwargs)

    monkeypatch.setattr(pay2328, "_request", concurrent_event)
    await payment_checker._recover_creating_payments()
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "creating" and payment.provider_confirmed_status is None
    assert payment.status_check_requested_at is not None and user.balance == Decimal("0")


async def test_recorded_status_during_provider_lookup_forces_another_check(db, make_user, monkeypatch):
    from app.services.status_observations import record_status_observation

    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    await db.commit()
    _install_provider_status(monkeypatch, db, "paid")
    original_request = pay2328._request
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def concurrent_status(*args, **kwargs):
        async with factory() as concurrent:
            await record_status_observation(concurrent, "2328pay", PAYMENT_UUID, ORDER_ID, "cancel",
                                            _webhook(payment_status="cancel"))
        return await original_request(*args, **kwargs)

    monkeypatch.setattr(pay2328, "_request", concurrent_status)
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "reconciliation" and user.balance == Decimal("0")
    assert payment.status_check_requested_at is not None


async def test_paid_report_waits_for_matching_provider_status(db, client, make_user, monkeypatch):
    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    assert (await client.post("/api/2328pay", json=_webhook(payment_status="paid"))).status_code == 200
    await db.commit()
    _install_provider_status(monkeypatch, db, "pending")
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(user)
    assert user.balance == Decimal("0")
    assert await db.scalar(select(InvoiceCallback.id).where(
        InvoiceCallback.external_id == PAYMENT_UUID, InvoiceCallback.payload["event_type"].astext == "status_report"))
    _install_provider_status(monkeypatch, db, "paid")
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
    await db.refresh(user)
    assert user.balance == Decimal("100")


async def test_paid_report_followed_by_provider_refund_requires_reconciliation(db, client, make_user, monkeypatch):
    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    assert (await client.post("/api/2328pay", json=_webhook(payment_status="paid"))).status_code == 200
    await db.commit()
    _install_provider_status(monkeypatch, db, "refund_process")
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "reconciliation" and user.balance == Decimal("0")
    assert await db.scalar(select(InvoiceCallback.id).where(InvoiceCallback.external_id == PAYMENT_UUID))


async def test_confirmed_hold_then_signed_paid_requires_reconciliation(db, client, make_user, monkeypatch):
    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    assert (await client.post("/api/2328pay", json=_webhook(payment_status="cancel"))).status_code == 200
    await db.commit()
    _install_provider_status(monkeypatch, db, "cancel")
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "pending"
    await db.refresh(payment)
    assert payment.provider_dispute_status == "cancel"
    assert (await client.post("/api/2328pay", json=_webhook(payment_status="paid"))).status_code == 200
    await db.commit()
    _install_provider_status(monkeypatch, db, "paid")
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "reconciliation" and user.balance == Decimal("0")


async def test_conflicting_signed_paid_and_cancel_are_both_preserved(db, make_user, monkeypatch):
    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    for fingerprint, status in (("a" * 64, "paid"), ("b" * 64, "cancel")):
        db.add(InvoiceCallback(provider="2328pay", external_id=PAYMENT_UUID, fingerprint=fingerprint,
                               payload={"event_type": "status_report", "order_id": ORDER_ID,
                                        "claimed_status": status}))
    await db.commit()
    _install_provider_status(monkeypatch, db, "cancel")
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(payment)
    assert payment.status == "reconciliation"
    rows = (await db.scalars(select(InvoiceCallback).where(InvoiceCallback.external_id == PAYMENT_UUID))).all()
    assert {row.payload["claimed_status"] for row in rows} == {"paid", "cancel"}


async def test_status_arriving_after_terminal_payment_is_retained(db, client, make_user):
    await _configured(db)
    user = await make_user(balance=Decimal("100"))
    payment = await _payment(db, user)
    payment.status = "completed"
    await db.commit()
    response = await client.post("/api/2328pay", json=_webhook(payment_status="cancel"))
    assert response.status_code == 200
    report = await db.scalar(select(InvoiceCallback).where(
        InvoiceCallback.external_id == PAYMENT_UUID, InvoiceCallback.payload["event_type"].astext == "status_report"))
    assert report is not None and report.payload["claimed_status"] == "cancel"
    await db.refresh(user)
    assert user.balance == Decimal("100")


async def test_invoice_response_cannot_bypass_earlier_refund_report(db, client, make_user, monkeypatch):
    from app.services.payment_invoice import _persist_created_payment

    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    payment.status = "creating"
    payment.external_id = None
    await db.commit()
    assert (await client.post("/api/2328pay", json=_webhook(payment_status="refund_paid"))).status_code == 200
    await db.refresh(payment)
    await _persist_created_payment(db, payment, external_id=PAYMENT_UUID, payment_url="https://example.test/pay")
    _install_provider_status(monkeypatch, db, "paid")
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "reconciliation" and user.balance == Decimal("0")


async def test_refund_report_is_committed_before_waiting_for_payment_lock(db, client, make_user):
    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    await db.commit()
    async with factory() as holding:
        await holding.scalar(select(Payment).where(Payment.id == payment.id).with_for_update())
        task = asyncio.create_task(client.post("/api/2328pay", json=_webhook(payment_status="refund_paid")))
        try:
            async def wait_for_report():
                while True:
                    async with factory() as observer:
                        report = await observer.scalar(select(InvoiceCallback.id).where(
                            InvoiceCallback.provider == "2328pay", InvoiceCallback.external_id == PAYMENT_UUID,
                            InvoiceCallback.payload["event_type"].astext == "refund_report",
                        ))
                    if report is not None:
                        return
                    await asyncio.sleep(0.01)

            await asyncio.wait_for(wait_for_report(), timeout=5)
            assert not task.done()
        finally:
            await holding.rollback()
            await asyncio.wait_for(task, timeout=5)
    assert task.result().status_code == 200


async def test_settlement_gate_serializes_refund_report_before_database_commit(db, client, make_user, monkeypatch):
    from app.services import refund_observation_lock

    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    entered = asyncio.Event()
    original_lock = refund_observation_lock.lock_refund_observation

    async def observed_lock(*args):
        entered.set()
        await original_lock(*args)

    monkeypatch.setattr(refund_observation_lock, "lock_refund_observation", observed_lock)
    async with factory() as holding:
        locked, valid = await payment_checker._lock_payment_for_status(holding, payment.id)
        assert valid and locked is not None
        task = asyncio.create_task(client.post("/api/2328pay", json=_webhook(payment_status="refund_paid")))
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
            async with factory() as observer:
                assert await observer.scalar(select(InvoiceCallback.id)) is None
            assert not task.done()
        finally:
            await holding.rollback()
            await asyncio.wait_for(task, timeout=5)
    assert task.result().status_code == 200
    await db.refresh(payment)
    assert payment.status == "reconciliation"


async def test_new_webhook_between_confirmation_and_finalization_forces_recheck(db, make_user, monkeypatch):
    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    await db.commit()
    _install_provider_status(monkeypatch, db, "paid")
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    original_lock = payment_checker._lock_payment_for_status
    calls = 0

    async def inject_new_request(session, payment_id):
        nonlocal calls
        calls += 1
        if calls == 3:
            async with factory() as concurrent:
                current = await concurrent.scalar(select(Payment).where(Payment.id == payment_id).with_for_update())
                payment_checker.mark_payment_check_requested(current)
                await concurrent.commit()
        return await original_lock(session, payment_id)

    monkeypatch.setattr(payment_checker, "_lock_payment_for_status", inject_new_request)
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "pending" and user.balance == Decimal("0")
    assert payment.status_check_requested_at is not None and payment.provider_confirmed_status is None


async def test_new_webhook_after_saved_confirmation_requires_fresh_provider_check(db, make_user, monkeypatch):
    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    payment.provider_confirmed_status = "paid"
    payment.provider_confirmed_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    payment_checker.mark_payment_check_requested(payment)
    await db.commit()
    calls = _install_provider_status(monkeypatch, db, "cancel")
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "pending"
    await db.refresh(user)
    await db.refresh(payment)
    assert calls and user.balance == Decimal("0") and payment.status == "pending"
    assert payment.provider_dispute_status == "cancel"


def test_webhook_marker_advances_past_confirmation_even_if_clock_moves_back():
    confirmed_at = datetime.now(timezone.utc)
    payment = Payment(provider_confirmed_at=confirmed_at)
    payment_checker.mark_payment_check_requested(payment, now=confirmed_at - timedelta(seconds=5))
    assert payment.status_check_requested_at > confirmed_at


@pytest.mark.parametrize("new_status", ["pending", "reconciliation", "completed"])
async def test_refund_report_survives_invoice_persistence_between_lookups(db, client, make_user, monkeypatch, new_status):
    from app.api.v1 import webhooks

    await _configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    payment.status = "creating"
    payment.external_id = None
    await db.commit()
    payment_id = payment.id
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    async def raced_reservation(*_args, **_kwargs):
        async with factory() as concurrent:
            current = await concurrent.get(Payment, payment_id, with_for_update=True)
            current.external_id = PAYMENT_UUID
            current.status = new_status
            await concurrent.commit()
        return False

    monkeypatch.setattr(webhooks, "_remember_creating_invoice_callback", raced_reservation)
    response = await client.post("/api/2328pay", json=_webhook(payment_status="refund_paid", refund_id="race"))
    assert response.status_code == 200 and queued == []
    await db.refresh(payment)
    reports = (await db.scalars(select(InvoiceCallback).where(InvoiceCallback.external_id == PAYMENT_UUID))).all()
    assert payment.status == ("reconciliation" if new_status == "pending" else new_status)
    assert payment.status_check_requested_at is not None
    assert len(reports) == 1 and reports[0].payload["claimed_status"] == "refund_paid"


@pytest.mark.parametrize("local_status", ["completed", "failed", "cancelled", "wrong_amount", "provisioning"])
async def test_terminal_refund_webhook_is_preserved_for_manual_review(db, client, make_user, local_status):
    await _configured(db)
    user = await make_user(balance=Decimal("100"))
    payment = await _payment(db, user)
    payment.status = local_status
    await db.commit()
    bad = await client.post("/api/2328pay", json=_webhook(payment_status="refund_paid", order_id="wrong-order"))
    assert bad.status_code == 400
    response = await client.post("/api/2328pay", json=_webhook(payment_status="refund_paid"))
    assert response.status_code == 200
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == local_status and payment.provider_dispute_status == "refund_reported"
    assert payment.status_check_requested_at is not None
    assert user.balance == Decimal("100")
    assert (await client.post("/api/2328pay", json=_webhook(payment_status="refund_paid"))).status_code == 200


async def test_finalization_retry_uses_stored_provider_confirmation_without_refetch(
    db, make_user, monkeypatch,
):
    await _configured(db)
    user = await make_user()
    payment = await _payment(db, user)
    calls = _install_provider_status(monkeypatch, db, "paid")
    complete_balance_payment = payment_checker.user_service.complete_balance_payment
    attempts = 0

    async def fail_first_finalization(db_session, confirmed_payment, confirmation_method):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("temporary settlement failure")
        return await complete_balance_payment(db_session, confirmed_payment, confirmation_method)

    monkeypatch.setattr(
        payment_checker.user_service,
        "complete_balance_payment",
        fail_first_finalization,
    )

    first_result = await payment_checker.check_payment_by_id(payment.id, "manual_check")

    await db.refresh(payment)
    await db.refresh(user)
    assert first_result == "processing"
    assert payment.status == "pending"
    assert payment.provider_confirmed_status == "paid"
    assert user.balance == Decimal("0")
    assert len(calls) == 1
    await db.commit()

    second_result = await payment_checker.check_payment_by_id(payment.id, "manual_check")

    await db.refresh(payment)
    await db.refresh(user)
    assert second_result == "completed"
    assert payment.status == "completed"
    assert payment.provider_confirmed_status == "paid"
    assert user.balance == Decimal("100.00")
    assert len(calls) == 1
