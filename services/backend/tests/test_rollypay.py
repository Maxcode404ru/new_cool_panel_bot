import hashlib
import hmac
import json
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.v1 import webhooks
from app.api.v1.admin_payment_providers import (
    AdminPaymentProviderUpdate,
    list_admin_payment_providers,
    update_admin_payment_provider,
)
from app.models import ApplicationSecret, Payment, PaymentProviderSettings
from app.services import payment_checker, payment_disputes, payment_invoice, rollypay
from app.services.secret_encryption import SecretCategory, decrypt_secret
from app.services.secret_store import set_secret

API_KEY = "rpk_live_test_key"
SECRET = "rollypay_signing_secret"
PAYMENT_ID = "pay_test_a1b2c3d4"
ORDER_ID = "ttx_rollypay_order"
CHECKOUT_URL = "https://pay.rollypay.io/pay/tok_test"
PROVIDER_AMOUNT = Decimal("102.50")
LOCAL_AMOUNT = Decimal("100.00")
TIMESTAMP = "1760000000"


def _credentials() -> rollypay.RollyPayCredentials:
    return rollypay.RollyPayCredentials(API_KEY, SECRET)


def _invoice_result(*, amount: str | Decimal = "102.50", **overrides) -> dict:
    result = {
        "payment_id": PAYMENT_ID,
        "order_id": ORDER_ID,
        "status": "created",
        "token": "tok_test",
        "pay_url": CHECKOUT_URL,
        "amount": str(amount),
        "payment_currency": "RUB",
        "qr_content": "",
        "h2h_enabled": False,
        "qr_activated": False,
        "created_at": "2026-12-16T12:00:00Z",
        "expires_at": "2026-12-16T12:30:00Z",
    }
    result.update(overrides)
    return result


def _status_result(*, status: str = "paid", **overrides) -> dict:
    result = {
        "payment_id": PAYMENT_ID,
        "order_id": ORDER_ID,
        "amount": "102.50",
        "payment_currency": "RUB",
        "status": status,
        "pay_url": CHECKOUT_URL,
        "paid_at": "2026-12-16T12:05:32Z",
        "created_at": "2026-12-16T12:00:00Z",
        "expires_at": "2026-12-16T12:30:00Z",
    }
    result.update(overrides)
    return result


def _webhook_payload(*, event: str = "payment.paid", **overrides) -> dict:
    status = {
        "payment.paid": "paid",
        "payment.canceled": "canceled",
        "payment.expired": "expired",
        "payment.chargeback": "chargeback",
        "payment.refunded": "refunded",
        "refund_request.completed": "refunded",
        "payment.underpaid": "processing",
        "payment.created": "created",
    }.get(event, "paid")
    payload = {
        "event_type": event,
        "payment_id": PAYMENT_ID,
        "order_id": ORDER_ID,
        "status": status,
        "amount": "102.50",
        "currency": "RUB",
        "test": False,
    }
    payload.update(overrides)
    return payload


def _sign(raw_body: bytes, timestamp: str = TIMESTAMP) -> str:
    return hmac.new(
        SECRET.encode(), timestamp.encode() + b"." + raw_body, hashlib.sha256
    ).hexdigest()


async def _post_webhook(
    client,
    payload: dict,
    *,
    signature: str | None = None,
    timestamp: str | None = TIMESTAMP,
    headers: dict[str, str] | None = None,
):
    raw_body = json.dumps(payload, separators=(",", ":")).encode()
    sent_headers = {"Content-Type": "application/json"}
    if timestamp is not None:
        sent_headers["X-Timestamp"] = timestamp
    if signature is not None or timestamp is not None:
        sent_headers["X-Signature"] = signature if signature is not None else _sign(raw_body, timestamp or "")
    if headers:
        sent_headers.update(headers)
    return await client.post("/api/rollypay", content=raw_body, headers=sent_headers)


async def _configure(db) -> None:
    db.add(PaymentProviderSettings(provider="rollypay", webhook_path="/api/rollypay"))
    await set_secret(db, "rollypay_api_key", SecretCategory.PAYMENTS, API_KEY)
    await set_secret(db, "rollypay_webhook_secret", SecretCategory.PAYMENTS, SECRET)
    await db.commit()


async def _payment(
    db,
    user,
    *,
    status="pending",
    amount=PROVIDER_AMOUNT,
    local_amount=LOCAL_AMOUNT,
    payment_type="balance",
    external_id=PAYMENT_ID,
):
    payment = Payment(
        user_id=user.id,
        amount=local_amount,
        currency="RUB",
        provider="rollypay",
        external_id=external_id,
        provider_amount=amount,
        provider_order_id=ORDER_ID,
        status=status,
        payment_type=payment_type,
        payment_method="sbp",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)
    return payment


@pytest.fixture(autouse=True)
def _quiet_followups(monkeypatch, db):
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", factory)
    monkeypatch.setattr(payment_disputes, "AsyncSessionFactory", factory)

    async def quiet(*args, **kwargs):
        return None

    monkeypatch.setattr(payment_checker.notify, "_send", quiet)
    monkeypatch.setattr(payment_disputes.notify, "_send", quiet)
    monkeypatch.setattr(payment_disputes.notify, "notify_payment_dispute", quiet)
    monkeypatch.setattr(payment_disputes.user_notify, "notify_payment_refunded", quiet)
    monkeypatch.setattr(payment_checker.telegram_notify, "send_to_user", quiet)


def test_legacy_method_keys_and_credentials():
    assert rollypay.canonical_method_key("card") == "card_mir"
    assert rollypay.canonical_method_key("mir_card") == "card_mir"
    assert rollypay.canonical_method_key("card_mir") == "card_mir"
    assert _credentials().configured
    bare = rollypay.RollyPayCredentials("opaque_key-123", SECRET)
    assert bare.headers("nonce")["X-API-Key"] == "opaque_key-123"
    for invalid in ("rpk_", "bad key", "key\x00test", "x" * 4097):
        assert not rollypay.RollyPayCredentials(invalid, SECRET).configured
    assert not rollypay.RollyPayCredentials(API_KEY, "").configured
    assert not rollypay.RollyPayCredentials(API_KEY, "has space").configured


def test_webhook_signature_uses_timestamp_and_raw_body():
    raw_body = b'{"status":"paid"}'
    signature = _sign(raw_body)

    assert rollypay.verify_webhook_signature(raw_body, TIMESTAMP, signature, SECRET)
    assert not rollypay.verify_webhook_signature(raw_body + b" ", TIMESTAMP, signature, SECRET)
    assert not rollypay.verify_webhook_signature(raw_body, "1760000001", signature, SECRET)
    assert not rollypay.verify_webhook_signature(raw_body, None, signature, SECRET)
    assert not rollypay.verify_webhook_signature(raw_body, TIMESTAMP, None, SECRET)
    assert not rollypay.verify_webhook_signature(raw_body, TIMESTAMP, "g" * 64, SECRET)


def test_minimum_rejection_recognizes_rollypay_message():
    from app.services.provider_minimum_error import is_explicit_minimum_rejection

    assert is_explicit_minimum_rejection(
        400, {"error": "Сумма слишком мала для выбранного способа оплаты (для EUR — минимум 1 EUR)"}
    )
    assert is_explicit_minimum_rejection(400, {"error": "Amount is too small for selected method"})


@pytest.mark.parametrize(
    ("method_key", "provider_method"),
    [("sbp", "sbp"), ("card_mir", "card"), ("card", "card"), ("crypto", "crypto")],
)
async def test_create_invoice_sends_rub_payment_with_nonce_and_markup(monkeypatch, method_key, provider_method):
    requests = []
    real_client = httpx.AsyncClient

    def handler(request):
        requests.append(request)
        sent = json.loads(request.content)
        return httpx.Response(200, json=_invoice_result(amount=sent["amount"]))

    monkeypatch.setattr(
        rollypay.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    result = await rollypay.create_invoice(
        credentials=_credentials(),
        amount_rub=LOCAL_AMOUNT,
        markup_pct=Decimal("2.5"),
        order_id=ORDER_ID,
        method_key=method_key,
        description="Test payment",
    )

    request = requests[0]
    body = json.loads(request.content)
    assert str(request.url) == "https://rollypay.io/api/v1/payments"
    assert request.method == "POST"
    assert request.headers["X-API-Key"] == API_KEY
    assert isinstance(UUID(request.headers["X-Nonce"]), UUID)
    assert body == {
        "amount": "102.50",
        "payment_currency": "RUB",
        "payment_method": provider_method,
        "order_id": ORDER_ID,
        "description": "Test payment",
    }
    assert result["transaction_id"] == PAYMENT_ID
    assert result["provider_amount"] == PROVIDER_AMOUNT
    assert result["display_amount"] == PROVIDER_AMOUNT
    assert result["display_currency"] == "RUB"
    assert result["method_key"] == ("card_mir" if method_key == "card" else method_key)
    assert result["expires_at"].tzinfo is not None


async def test_each_api_request_uses_fresh_nonce(monkeypatch):
    nonces = []
    real_client = httpx.AsyncClient

    def handler(request):
        nonces.append(request.headers["X-Nonce"])
        return httpx.Response(200, json=_status_result())

    monkeypatch.setattr(
        rollypay.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    expected = rollypay.ExpectedPayment(PAYMENT_ID, ORDER_ID, PROVIDER_AMOUNT)
    await rollypay.get_payment_status(_credentials(), expected)
    await rollypay.get_payment_status(_credentials(), expected)
    assert len(nonces) == 2 and nonces[0] != nonces[1]
    assert all(isinstance(UUID(nonce), UUID) for nonce in nonces)


@pytest.mark.parametrize(
    "overrides",
    [
        {"payment_id": ""},
        {"payment_id": "has space"},
        {"order_id": "another-order"},
        {"amount": "102.48"},
        {"amount": "nan"},
        {"payment_currency": "USD"},
        {"status": "paid"},
        {"pay_url": "https://evil.example/pay"},
        {"pay_url": "http://pay.rollypay.io/pay/tok"},
        {"expires_at": "not-a-date"},
        {"expires_at": "2026-12-16T12:30:00"},
    ],
)
async def test_create_invoice_rejects_invalid_provider_response(monkeypatch, overrides):
    async def request(*_args, **_kwargs):
        result = _invoice_result()
        result.update(overrides)
        return result

    monkeypatch.setattr(rollypay, "_request", request)

    with pytest.raises(rollypay.RollyPayError):
        await rollypay.create_invoice(
            credentials=_credentials(),
            amount_rub=LOCAL_AMOUNT,
            markup_pct=Decimal("2.5"),
            order_id=ORDER_ID,
            method_key="sbp",
            description="Test payment",
        )


async def test_status_validates_identity_amount_currency_and_status(monkeypatch):
    async def request(*_args, **_kwargs):
        return _status_result()

    monkeypatch.setattr(rollypay, "_request", request)
    expected = rollypay.ExpectedPayment(PAYMENT_ID, ORDER_ID, PROVIDER_AMOUNT)
    assert await rollypay.get_payment_status(_credentials(), expected) == "paid"


@pytest.mark.parametrize(
    "overrides",
    [
        {"payment_id": "pay_other"},
        {"order_id": "another-order"},
        {"amount": "102.48"},
        {"payment_currency": "USD"},
        {"status": "unknown"},
        {"status": "cancelled"},
    ],
)
async def test_status_rejects_identity_amount_currency_or_status_mismatch(monkeypatch, overrides):
    async def request(*_args, **_kwargs):
        result = _status_result()
        result.update(overrides)
        return result

    monkeypatch.setattr(rollypay, "_request", request)
    expected = rollypay.ExpectedPayment(PAYMENT_ID, ORDER_ID, PROVIDER_AMOUNT)
    with pytest.raises(rollypay.RollyPayError):
        await rollypay.get_payment_status(_credentials(), expected)


async def test_confirmed_minimum_rejection_releases_reservation(db, make_user, monkeypatch, caplog):
    await _configure(db)
    user = await make_user()
    payment = Payment(
        user_id=user.id, amount=LOCAL_AMOUNT, currency="RUB", provider="rollypay",
        payment_type="balance", status="pending", payment_method="sbp",
    )
    real_client = httpx.AsyncClient

    def handler(_request):
        return httpx.Response(
            400,
            json={"error": "Сумма слишком мала для выбранного способа оплаты"},
        )

    monkeypatch.setattr(
        rollypay.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    with caplog.at_level("ERROR"), pytest.raises(HTTPException) as exc:
        await payment_invoice.create_rollypay_invoice(
            db, payment, user=user, amount_rub=LOCAL_AMOUNT, method_key="sbp",
            invoice_type="topup", markup_pct=Decimal("2.5"),
        )
    assert exc.value.status_code == 400
    assert exc.value.detail == "payment_amount_below_minimum"
    assert payment.id is not None
    saved = await db.get(Payment, payment.id)
    await db.refresh(saved)
    assert saved.status == "failed"
    assert saved.external_id is None


async def test_created_informational_webhook_retains_creating_invoice_identity(
    db, client, make_user, monkeypatch,
):
    await _configure(db)
    user = await make_user(telegram_id=700500009, balance=Decimal("0.00"))
    payment = Payment(
        user_id=user.id, amount=LOCAL_AMOUNT, currency="RUB", provider="rollypay",
        payment_type="balance", status="creating", provider_order_id=ORDER_ID,
        provider_amount=PROVIDER_AMOUNT, payment_method="sbp",
    )
    db.add(payment)
    await db.commit()
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    response = await _post_webhook(client, _webhook_payload(event="payment.created"))
    assert response.status_code == 200 and response.json() == {"ok": True}
    await db.refresh(payment)
    assert payment.status == "creating"
    assert payment.external_id == PAYMENT_ID
    assert payment.status_check_requested_at is not None
    assert queued == []


async def test_long_description_is_configuration_error_before_provider_call(
    db, make_user, monkeypatch,
):
    await _configure(db)
    row = await db.get(PaymentProviderSettings, "rollypay")
    row.description_topup_en = "a" * 981 + "{telegram_username}"
    await db.commit()
    user = await make_user(
        telegram_id=700500010, language_code="en", username="u" * 64, balance=Decimal("0.00")
    )
    payment = Payment(
        user_id=user.id, amount=LOCAL_AMOUNT, currency="RUB", provider="rollypay",
        payment_type="balance", status="pending", payment_method="sbp",
    )

    async def forbidden(*_args, **_kwargs):
        raise AssertionError("provider must not be called for an invalid local template")

    monkeypatch.setattr(rollypay, "create_invoice", forbidden)
    with pytest.raises(HTTPException) as exc:
        await payment_invoice.create_rollypay_invoice(
            db, payment, user=user, amount_rub=LOCAL_AMOUNT, method_key="sbp",
            invoice_type="topup", markup_pct=Decimal("2.5"),
        )
    assert exc.value.status_code == 503
    assert exc.value.detail == "rollypay_configuration_error"
    assert payment.id is None


async def test_signed_webhook_queues_authoritative_check_and_settles_once(
    db, client, make_user, monkeypatch,
):
    await _configure(db)
    user = await make_user(telegram_id=700500001, balance=Decimal("0.00"))
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    response = await _post_webhook(client, _webhook_payload())
    assert response.status_code == 200 and response.json() == {"ok": True}
    assert queued == [payment.id]
    await db.refresh(payment)
    assert payment.status == "pending"
    assert payment.status_check_requested_at is not None

    async def status(_credentials, expected):
        assert expected.external_id == PAYMENT_ID and expected.order_id == ORDER_ID
        assert expected.amount == PROVIDER_AMOUNT
        return rollypay.PaymentStatus("paid", PROVIDER_AMOUNT, "RUB")

    monkeypatch.setattr(rollypay, "fetch_payment_status", status)
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "completed"
    assert payment.confirmation_method == "webhook"
    assert user.balance == LOCAL_AMOUNT

    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
    await db.refresh(user)
    assert user.balance == LOCAL_AMOUNT


async def test_webhook_rejects_bad_signature_event_or_formats(
    db, client, make_user, monkeypatch,
):
    await _configure(db)
    user = await make_user(telegram_id=700500002)
    await _payment(db, user)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    bad_signature = await _post_webhook(client, _webhook_payload(), signature="0" * 64)
    assert bad_signature.status_code == 400
    assert bad_signature.json()["detail"] == "invalid_payment_webhook_signature"

    missing_timestamp = await _post_webhook(
        client, _webhook_payload(), timestamp=None, signature=_sign(b"x")
    )
    assert missing_timestamp.status_code == 400
    assert missing_timestamp.json()["detail"] == "invalid_payment_webhook_signature"

    status_mismatch = await _post_webhook(client, _webhook_payload(status="expired"))
    assert status_mismatch.status_code == 400
    assert status_mismatch.json()["detail"] == "invalid_payment_webhook"

    bad_payment_id = await _post_webhook(client, _webhook_payload(payment_id=""))
    assert bad_payment_id.status_code == 400
    assert bad_payment_id.json()["detail"] == "invalid_payment_webhook"

    bad_test_flag = await _post_webhook(client, _webhook_payload(test="true"))
    assert bad_test_flag.status_code == 400
    assert bad_test_flag.json()["detail"] == "invalid_payment_webhook"
    assert queued == []


async def test_webhook_ignores_test_informational_payout_and_unknown_events(
    db, client, make_user, monkeypatch,
):
    await _configure(db)
    user = await make_user(telegram_id=700500003)
    await _payment(db, user)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    assert (await _post_webhook(client, _webhook_payload(test=True))).status_code == 200
    assert (
        await _post_webhook(client, _webhook_payload(), headers={"X-Test-Mode": "true"})
    ).status_code == 200
    assert (
        await _post_webhook(client, _webhook_payload(event="payment.underpaid"))
    ).status_code == 200
    assert (
        await _post_webhook(client, _webhook_payload(event="payment.created"))
    ).status_code == 200
    payout = await _post_webhook(
        client, {"event_type": "payout.completed", "status": "completed", "test": False}
    )
    assert payout.status_code == 200 and payout.json() == {"ok": True}
    unknown = await _post_webhook(client, _webhook_payload(event="payment.unknown"))
    assert unknown.status_code == 200 and unknown.json() == {"ok": True}
    assert queued == []
    await db.refresh(user)
    assert user.balance == Decimal("0.00")


async def test_webhook_amount_mismatch_queues_authoritative_check_and_returns_200(
    db, client, make_user, monkeypatch, caplog,
):
    await _configure(db)
    user = await make_user(telegram_id=700500004)
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    with caplog.at_level("WARNING", logger="app.api.v1.webhooks"):
        response = await _post_webhook(client, _webhook_payload(amount="1200.00"))
    assert response.status_code == 200
    assert queued == [payment.id]
    await db.refresh(payment)
    assert payment.status_check_requested_at is not None
    warnings = [
        record.getMessage() for record in caplog.records
        if "RollyPay webhook amount check failed" in record.getMessage()
    ]
    assert len(warnings) == 1
    assert "expected=102.50 amount=1200.00 currency=RUB" in warnings[0]


async def test_webhook_retains_identity_for_creating_invoice_and_recovery_settles(
    db, client, make_user, monkeypatch,
):
    await _configure(db)
    user = await make_user(telegram_id=700500005, balance=Decimal("0.00"))
    payment = Payment(
        user_id=user.id, amount=LOCAL_AMOUNT, currency="RUB", provider="rollypay",
        payment_type="balance", status="creating", provider_order_id=ORDER_ID,
        provider_amount=PROVIDER_AMOUNT, payment_method="sbp",
    )
    db.add(payment)
    await db.commit()
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)
    monkeypatch.setattr(payment_checker.payment_checker, "request_check", lambda *_args: None)

    assert (await _post_webhook(client, _webhook_payload())).status_code == 200
    await db.refresh(payment)
    assert payment.status == "creating"
    assert payment.external_id == PAYMENT_ID
    assert payment.status_check_requested_at is not None
    assert queued == []

    async def status(_credentials, expected):
        assert expected.external_id == PAYMENT_ID and expected.order_id == ORDER_ID
        return rollypay.PaymentStatus("paid", PROVIDER_AMOUNT, "RUB")

    monkeypatch.setattr(rollypay, "fetch_payment_status", status)
    await payment_checker._recover_creating_payments()
    await db.refresh(payment)
    assert payment.status == "pending"
    assert payment.provider_confirmed_status == "paid"
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
    await db.refresh(user)
    assert user.balance == LOCAL_AMOUNT


async def test_failed_payment_accepts_late_paid_and_is_reopened(
    db, client, make_user, monkeypatch,
):
    await _configure(db)
    user = await make_user(telegram_id=700500006, balance=Decimal("0.00"))
    payment = await _payment(db, user, status="failed")
    payment.confirmation_method = "timeout"
    payment.terminal_at = datetime.now(timezone.utc)
    payment.completed_at = payment.terminal_at
    await db.commit()
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    response = await _post_webhook(client, _webhook_payload(event="payment.paid"))
    assert response.status_code == 200
    await db.refresh(payment)
    assert payment.status == "pending"
    assert payment.confirmation_method is None
    assert payment.provider_confirmed_status is None
    assert payment.status_check_requested_at is not None
    assert queued == [payment.id]

    async def status(_credentials, expected):
        return rollypay.PaymentStatus("paid", PROVIDER_AMOUNT, "RUB")

    monkeypatch.setattr(rollypay, "fetch_payment_status", status)
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "completed"
    assert user.balance == LOCAL_AMOUNT


@pytest.mark.parametrize(
    ("event", "provider_status"),
    [
        ("payment.refunded", "refunded"),
        ("refund_request.completed", "refunded"),
        ("payment.chargeback", "chargeback"),
    ],
)
async def test_refund_or_chargeback_webhook_reverses_completed_payment_once(
    db, client, make_user, monkeypatch, event, provider_status,
):
    await _configure(db)
    user = await make_user(telegram_id=700500007, balance=LOCAL_AMOUNT)
    payment = await _payment(db, user, status="completed")
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    response = await _post_webhook(client, _webhook_payload(event=event))
    assert response.status_code == 200
    assert queued == [payment.id]
    await db.refresh(payment)
    assert payment.status_check_requested_at is not None

    async def status(_credentials, _expected):
        return provider_status

    monkeypatch.setattr(rollypay, "get_payment_status", status)
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "refunded"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "refunded"
    assert payment.provider_dispute_status == provider_status
    assert payment.status_check_requested_at is None
    assert user.balance == Decimal("0.00")

    repeated = await payment_checker.check_payment_by_id(payment.id, "webhook")
    await db.refresh(user)
    assert repeated == "refunded"
    assert user.balance == Decimal("0.00")


def test_signed_history_amount_marks_rollypay_refunds_negative():
    from app.services.payment_detail import signed_history_amount

    for dispute in ("refunded", "chargeback"):
        payment = Payment(
            provider="rollypay", amount=Decimal("100.00"), status="refunded",
            provider_dispute_status=dispute, payment_type="balance",
        )
        assert signed_history_amount(payment) == Decimal("-100.00")


async def test_dynamic_rollypay_webhook_path_healthcheck(db, client):
    await _configure(db)
    row = await db.get(PaymentProviderSettings, "rollypay")
    row.webhook_path = "/api/custom/rollypay"
    await db.commit()

    response = await client.get("/api/custom/rollypay")
    assert response.status_code == 200 and response.json() == {"ok": True}


async def test_expired_status_marks_payment_failed_and_unknown_status_is_error(
    db, make_user, monkeypatch,
):
    await _configure(db)
    user = await make_user(telegram_id=700500008)
    payment = await _payment(db, user)

    async def expired_status(_credentials, _expected):
        return rollypay.PaymentStatus("expired", PROVIDER_AMOUNT, "RUB")

    monkeypatch.setattr(rollypay, "fetch_payment_status", expired_status)
    assert await payment_checker.check_payment_by_id(payment.id, "manual_check") == "failed"
    await db.refresh(payment)
    assert payment.status == "failed"

    other = await _payment(db, user, external_id="pay_test_other")
    async def broken_status(_credentials, _expected):
        raise rollypay.RollyPayError("rollypay_unknown_payment_status")

    monkeypatch.setattr(rollypay, "fetch_payment_status", broken_status)
    outcome = await payment_checker.check_payment_outcome(other.id, "manual_check")
    assert outcome.status == "error"
    assert outcome.reason == "rollypay_unknown_payment_status"


async def test_admin_lists_and_configures_rollypay_provider(db, make_user):
    providers = await list_admin_payment_providers(db=db)
    assert "rollypay" in [provider.provider for provider in providers]
    provider = next(item for item in providers if item.provider == "rollypay")
    assert provider.ready is False
    assert provider.webhook_path == "/api/rollypay"

    actor = await make_user()
    configured = await update_admin_payment_provider(
        "rollypay",
        AdminPaymentProviderUpdate(api_key=API_KEY, webhook_secret=SECRET),
        db=db,
        session={"user_id": actor.id},
    )
    assert configured.ready is True
    assert configured.api_key_configured is True
    assert configured.webhook_secret_configured is True
    assert configured.webhook_path == "/api/rollypay"
    assert API_KEY not in configured.model_dump_json()
    assert SECRET not in configured.model_dump_json()
    for name, value in (
        ("rollypay_api_key", API_KEY),
        ("rollypay_webhook_secret", SECRET),
    ):
        row = await db.get(ApplicationSecret, name)
        assert row is not None and row.category == SecretCategory.PAYMENTS
        assert value not in row.ciphertext
        assert decrypt_secret(row.ciphertext, SecretCategory.PAYMENTS) == value


@pytest.mark.parametrize(
    ("field", "value", "detail"),
    [
        ("api_key", "bad", "invalid_rollypay_api_key"),
        ("api_key", "rpk_live key", "invalid_rollypay_api_key"),
        ("webhook_secret", "bad secret", "invalid_rollypay_webhook_secret"),
        ("merchant_id", "1", "rollypay_uses_api_key"),
        ("payment_timeout_minutes", 60, "invalid_payment_provider_field"),
        ("shop_id", 1, "invalid_payment_provider_field"),
    ],
)
async def test_admin_rollypay_rejects_invalid_or_unsupported_fields(
    db, make_user, field, value, detail,
):
    actor = await make_user()
    with pytest.raises(HTTPException) as exc:
        await update_admin_payment_provider(
            "rollypay",
            AdminPaymentProviderUpdate(**{field: value}),
            db=db,
            session={"user_id": actor.id},
        )
    assert exc.value.detail == detail
