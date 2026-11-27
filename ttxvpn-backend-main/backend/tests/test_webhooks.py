import json
from decimal import Decimal

import pytest

from app.api.v1 import webhooks
from app.models import Payment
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
