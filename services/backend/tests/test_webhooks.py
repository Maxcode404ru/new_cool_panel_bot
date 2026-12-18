import json
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.api.v1 import webhooks
from app.models import InvoiceCallback, Payment
from app.services import payment_checker


def _request(body: dict | bytes, headers: dict[str, str]):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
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
        "headers": [(key.lower().encode(), value.encode()) for key, value in headers.items()],
        "client": ("127.0.0.1", 12345),
        "scheme": "http",
        "server": ("testserver", 80),
        "query_string": b"",
    }, receive)


async def test_invalid_heleket_webhook_logs_forwarded_client_ip(db, monkeypatch, caplog):
    monkeypatch.setattr(webhooks.heleket_svc, "verify_webhook_signature", lambda *_args: False)

    with caplog.at_level("WARNING"):
        with pytest.raises(webhooks.HTTPException):
            await webhooks.heleket_webhook(
                _request({}, {"X-Forwarded-For": "198.51.100.10"}),
                db,
            )

    assert "198.51.100.10" in caplog.text


@pytest.mark.parametrize("local_status", ["completed", "failed", "cancelled", "wrong_amount", "refunded", "provisioning"])
async def test_heleket_refund_report_is_preserved_without_changing_balance(db, make_user, monkeypatch, local_status):
    user = await make_user(balance=Decimal("100"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="heleket",
                      external_id="refund-order", status=local_status, payment_type="balance")
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(webhooks.heleket_svc, "verify_webhook_signature", lambda *_args: True)
    response = await webhooks.heleket_webhook(_request({"order_id": "refund-order", "status": "refund_paid"}, {}), db)
    assert response == {"ok": True}
    await db.refresh(user)
    await db.refresh(payment)
    assert payment.status == local_status and payment.provider_dispute_status == "refund_reported"
    assert payment.status_check_requested_at is not None
    assert user.balance == Decimal("100")


@pytest.mark.parametrize("provider_status", ["refund_process", "refund_paid", "refund_fail"])
async def test_pending_heleket_refund_status_is_fenced(db, make_user, provider_status):
    user = await make_user(balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="heleket",
                      external_id="pending-refund", status="pending", payment_type="balance")
    db.add(payment)
    await db.commit()
    assert await payment_checker._apply_provider_status(db, payment, provider_status, "manual_check") == "processing"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "reconciliation" and payment.provider_dispute_status == provider_status
    assert user.balance == Decimal("0")


async def test_heleket_reconciliation_preserves_each_refund_report(db, make_user, monkeypatch):
    user = await make_user(balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="heleket",
                      external_id="refund-review", status="reconciliation", payment_type="balance",
                      provider_dispute_status="refund_process")
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(webhooks.heleket_svc, "verify_webhook_signature", lambda *_args: True)
    for claimed in ("refund_fail", "refund_paid", "refund_paid"):
        assert await webhooks.heleket_webhook(_request({"order_id": "refund-review", "status": claimed}, {}), db) == {"ok": True}
    reports = (await db.scalars(select(InvoiceCallback).where(InvoiceCallback.external_id == "refund-review"))).all()
    await db.refresh(payment)
    assert {report.payload["claimed_status"] for report in reports} == {"refund_fail", "refund_paid"}
    assert len(reports) == 2 and payment.provider_dispute_status == "refund_process"


async def test_pending_refund_report_is_not_consumed_as_early_invoice_callback(db, make_user, monkeypatch):
    from sqlalchemy.ext.asyncio import async_sessionmaker

    user = await make_user(balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="heleket",
                      external_id="refund-pending", status="pending", payment_type="balance")
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(webhooks.heleket_svc, "verify_webhook_signature", lambda *_args: True)
    monkeypatch.setattr(webhooks.payment_checker, "request_check", lambda _: None)
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))
    assert await webhooks.heleket_webhook(_request({"order_id": "refund-pending", "status": "refund_paid"}, {}), db) == {"ok": True}
    await db.refresh(payment)
    assert payment.status == "reconciliation"
    # Even if an operator later moves the record to pending, a refund report
    # must not be consumed as an early invoice callback.
    payment.status = "pending"
    await db.commit()
    await payment_checker._reconcile_early_callbacks()
    reports = (await db.scalars(select(InvoiceCallback).where(InvoiceCallback.external_id == "refund-pending"))).all()
    assert len(reports) == 1 and reports[0].payload["claimed_status"] == "refund_paid"


async def test_platega_webhook_queues_durable_check_and_acknowledges(db, make_user, monkeypatch):
    user = await make_user(telegram_id=700000001)
    payment = Payment(
        user_id=user.id,
        amount=Decimal("300.00"),
        currency="RUB",
        provider="platega",
        external_id="transaction-1",
        status="pending",
        payment_type="balance",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    queued: list[int] = []
    monkeypatch.setattr(webhooks.platega_svc, "verify_webhook_headers", lambda *_args: True)
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)
    monkeypatch.setattr(
        webhooks.platega_svc,
        "get_transaction_status",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("provider call must be deferred")),
    )

    response = await webhooks.platega_webhook(
        _request(
            {"id": "transaction-1", "status": "CONFIRMED"},
            {"X-MerchantId": "merchant", "X-Secret": "secret"},
        ),
        db,
    )

    assert response == {"ok": True}
    assert queued == [payment.id]
    await db.refresh(payment)
    assert payment.status_check_requested_at is not None


async def test_platega_early_callback_is_retained_once_without_matching_to_arbitrary_payment(
    db, make_user, monkeypatch,
):
    user = await make_user(telegram_id=700000008)
    payment = Payment(user_id=user.id, amount=Decimal("300"), currency="RUB", provider="platega",
                      status="creating", payment_type="gift", provider_order_id="ttx_ref")
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(webhooks.platega_svc, "verify_webhook_headers", lambda *_args: True)
    for _ in range(2):
        assert await webhooks.platega_webhook(_request(
            {"id": "early-id", "status": "CONFIRMED"},
            {"X-MerchantId": "merchant", "X-Secret": "secret"},
        ), db) == {"ok": True}
    entries = (await db.scalars(select(InvoiceCallback))).all()
    await db.refresh(payment)
    assert len(entries) == 1 and entries[0].external_id == "early-id"
    assert payment.external_id is None and payment.status == "creating"


async def test_platega_early_callback_matches_unique_payload_without_settling(db, make_user, monkeypatch):
    user = await make_user(telegram_id=700000009)
    payment = Payment(user_id=user.id, amount=Decimal("300"), currency="RUB", provider="platega",
                      status="creating", payment_type="gift", provider_order_id="ttx_ref")
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(webhooks.platega_svc, "verify_webhook_headers", lambda *_args: True)
    response = await webhooks.platega_webhook(_request(
        {"id": "early-id", "status": "CONFIRMED", "payload": "ttx_ref"},
        {"X-MerchantId": "merchant", "X-Secret": "secret"},
    ), db)
    await db.refresh(payment)
    assert response == {"ok": True}
    assert payment.external_id == "early-id" and payment.status == "creating"
    assert payment.status_check_requested_at is not None


async def test_platega_webhook_keeps_durable_marker_when_immediate_queue_is_full(
    db, make_user, monkeypatch
):
    user = await make_user(telegram_id=700000003)
    payment = Payment(
        user_id=user.id,
        amount=Decimal("300.00"),
        currency="RUB",
        provider="platega",
        external_id="transaction-queue-full",
        status="pending",
        payment_type="balance",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    rejected = []

    def _queue_full(payment_id):
        rejected.append(payment_id)
        return False

    monkeypatch.setattr(webhooks.platega_svc, "verify_webhook_headers", lambda *_args: True)
    monkeypatch.setattr(webhooks.payment_checker, "request_check", _queue_full)
    response = await webhooks.platega_webhook(
        _request(
            {"id": "transaction-queue-full", "status": "CONFIRMED"},
            {"X-MerchantId": "merchant", "X-Secret": "secret"},
        ),
        db,
    )

    assert response == {"ok": True}
    assert rejected == [payment.id]
    await db.refresh(payment)
    assert payment.status_check_requested_at is not None


async def test_confirmed_balance_check_preserves_webhook_user_notification(db, make_user, monkeypatch):
    user = await make_user(telegram_id=700000002)
    payment = Payment(
        user_id=user.id,
        amount=Decimal("300.00"),
        currency="RUB",
        provider="platega",
        external_id="transaction-2",
        status="pending",
        payment_type="balance",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    sent: list[tuple[int, str, dict]] = []

    async def fake_send(telegram_id, text, **kwargs):
        sent.append((telegram_id, text, kwargs))

    monkeypatch.setattr(payment_checker.telegram_notify, "send_to_user", fake_send)

    result = await payment_checker._apply_provider_status(
        db, payment, "CONFIRMED", confirmation_method="webhook"
    )

    assert result == "completed"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "completed"
    assert user.balance == Decimal("300.00")
    assert len(sent) == 1
    assert sent[0][0] == user.telegram_id
    assert "Баланс пополнен" in sent[0][1]


def _reject_signature_check(*_args):
    raise AssertionError("signature must not be checked for a rejected body")


@pytest.mark.parametrize("headers", [{}, {"Content-Length": str(webhooks.PAYMENT_WEBHOOK_MAX_BYTES + 1)}])
async def test_oversized_heleket_webhook_is_rejected_before_parsing(db, monkeypatch, headers):
    monkeypatch.setattr(webhooks.heleket_svc, "verify_webhook_signature", _reject_signature_check)
    oversized = b'{"sign": "' + b"x" * webhooks.PAYMENT_WEBHOOK_MAX_BYTES + b'"}'

    with pytest.raises(webhooks.HTTPException) as exc:
        await webhooks.heleket_webhook(_request(oversized, headers), db)

    assert exc.value.status_code == 413
    assert exc.value.detail == "payment_webhook_too_large"


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]"])
async def test_malformed_heleket_webhook_is_rejected_without_signature_check(db, monkeypatch, body):
    monkeypatch.setattr(webhooks.heleket_svc, "verify_webhook_signature", _reject_signature_check)

    with pytest.raises(webhooks.HTTPException) as exc:
        await webhooks.heleket_webhook(_request(body, {}), db)

    assert exc.value.status_code == 400


@pytest.mark.parametrize("signature", [None, 42, [], {}, "bad-shape", "я" * 32, "g" * 32])
async def test_heleket_rejects_signatures_with_invalid_type_or_format(db, signature):
    with pytest.raises(webhooks.HTTPException) as exc:
        await webhooks.heleket_webhook(_request({"sign": signature}, {}), db)

    assert exc.value.status_code == 400
    assert exc.value.detail == "Invalid signature"
