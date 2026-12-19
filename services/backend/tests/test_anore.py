import asyncio
import hashlib
import hmac
import json
from datetime import datetime, timezone
from decimal import Decimal

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.v1 import webhooks
from app.services import payment_checker, payment_invoice
from app.api.v1.admin_payment_providers import (
    AdminPaymentProviderUpdate,
    list_admin_payment_providers,
    update_admin_payment_provider,
)
from app.models import ExternalLogin, Payment, PaymentProviderSettings
from app.services import anore
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import set_secret

SHOP_ID = 42
API_KEY = "an_live_test_key"
SECRET = "test_webhook_secret"
PAYMENT_ID = "b5b773de-b7f4-4c20-93da-2ab5f8679ba5"
ORDER_ID = "ttx_anore_order"
CHECKOUT_URL = f"https://pay.anore.cc/{PAYMENT_ID}"
USER_IDENTITY = {
    "type": "telegram_id",
    "value": "700100001",
    "telegram_username": "test_user",
}


def _credentials() -> anore.AnoreCredentials:
    return anore.AnoreCredentials(API_KEY, SECRET, SHOP_ID)


def _invoice_result(*, amount: Decimal = Decimal("102.50"), **overrides) -> dict:
    result = {
        "success": True,
        "id": PAYMENT_ID,
        "orderId": ORDER_ID,
        "amount": float(amount),
        "rubAmount": float(amount),
        "currency": "rub",
        "status": "new",
        "paymentUrl": CHECKOUT_URL,
        "expiresIn": 14400,
    }
    result.update(overrides)
    return result


def _status_result(
    *,
    status: str = "paid",
    amount: float = 102.50,
    rub_amount: float | None = 102.50,
    **overrides,
) -> dict:
    result = {
        "success": True,
        "id": PAYMENT_ID,
        "amount": amount,
        "currency": "rub",
        "status": status,
        "paid": status == "paid",
    }
    if rub_amount is not None:
        result["rubAmount"] = rub_amount
    result.update(overrides)
    return result


def test_legacy_anore_method_keys_map_to_card_mir():
    assert anore.canonical_method_key("mir_card") == "card_mir"
    assert anore.canonical_method_key("card") == "card_mir"
    assert anore.canonical_method_key("card_mir") == "card_mir"


def test_credentials_require_api_key_secret_and_shop_id():
    assert _credentials().configured
    assert not anore.AnoreCredentials("ck_live_key", SECRET, SHOP_ID).configured
    assert not anore.AnoreCredentials(API_KEY, "", SHOP_ID).configured
    assert not anore.AnoreCredentials(API_KEY, SECRET, 0).configured
    assert not anore.AnoreCredentials(API_KEY, "has space", SHOP_ID).configured


def test_webhook_signature_is_byte_exact():
    raw_body = b'{ "status": "paid" }'
    signature = hmac.new(SECRET.encode(), raw_body, hashlib.sha256).hexdigest()

    assert anore.verify_webhook_signature(raw_body, signature, SECRET)
    assert not anore.verify_webhook_signature(raw_body + b" ", signature, SECRET)
    assert not anore.verify_webhook_signature(raw_body, None, SECRET)
    assert not anore.verify_webhook_signature(raw_body, "g" * 64, SECRET)


@pytest.mark.parametrize(
    ("method_key", "provider_method"),
    [
        ("sbp", "sbp"),
        ("card_mir", "card"),
        ("card", "card"),
        ("yoomoney", "yoomoney"),
        ("crypto", "crypto"),
    ],
)
async def test_create_invoice_sends_shop_method_callback_and_idempotency(
    monkeypatch, method_key, provider_method
):
    requests = []
    real_client = httpx.AsyncClient

    def handler(request):
        requests.append(request)
        sent = json.loads(request.content)
        return httpx.Response(
            200,
            json=_invoice_result(amount=Decimal(str(sent["amount"]))),
        )

    monkeypatch.setattr(
        anore.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    result = await anore.create_invoice(
        credentials=_credentials(),
        amount_rub=Decimal("100.00"),
        markup_pct=Decimal("2.5"),
        order_id=ORDER_ID,
        method_key=method_key,
        description="Test payment",
        callback_url="https://backend.example/api/anore",
        user_identity=dict(USER_IDENTITY),
    )

    request = requests[0]
    body = json.loads(request.content)
    assert str(request.url) == "https://api.anore.cc/v1/payments"
    assert request.headers["Authorization"] == f"Bearer {API_KEY}"
    assert request.headers["Idempotency-Key"] == ORDER_ID
    assert body == {
        "amount": 102.5,
        "currency": "RUB",
        "description": "Test payment",
        "orderId": ORDER_ID,
        "shopId": SHOP_ID,
        "methods": provider_method,
        "callbackUrl": "https://backend.example/api/anore",
        "user_identity": USER_IDENTITY,
    }
    assert result["transaction_id"] == PAYMENT_ID
    assert result["provider_amount"] == Decimal("102.50")
    assert result["display_amount"] == Decimal("102.50")
    assert result["display_currency"] == "RUB"
    assert result["method_key"] == ("card_mir" if method_key == "card" else method_key)
    assert result["expires_at"].tzinfo is not None


@pytest.mark.parametrize(
    "provider_detail",
    [
        "franchise mode is enabled for the shop",
        "user_identity is required for this shop",
    ],
)
async def test_create_invoice_maps_identity_mode_400_to_configuration_error(
    monkeypatch, provider_detail
):
    real_client = httpx.AsyncClient

    def handler(_request):
        return httpx.Response(400, json={"detail": provider_detail})

    monkeypatch.setattr(
        anore.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    with pytest.raises(anore.AnoreError, match="anore_configuration_error"):
        await anore.create_invoice(
            credentials=_credentials(),
            amount_rub=Decimal("100.00"),
            markup_pct=Decimal("2.5"),
            order_id=ORDER_ID,
            method_key="sbp",
            description="Test payment",
            callback_url="https://backend.example/api/anore",
            user_identity=dict(USER_IDENTITY),
        )


@pytest.mark.parametrize(
    "user_identity",
    [
        None,
        {},
        {"type": "unknown", "value": "700100001"},
        {"type": "telegram_id", "value": ""},
        {"type": "telegram_id", "value": "700 100"},
        {"type": "email", "value": "user@example.com", "telegram_username": "bad name"},
    ],
)
async def test_create_invoice_requires_valid_user_identity(monkeypatch, user_identity):
    async def request(*_args, **_kwargs):
        return _invoice_result()

    monkeypatch.setattr(anore, "_request", request)

    with pytest.raises(anore.AnoreError, match="anore_configuration_error"):
        await anore.create_invoice(
            credentials=_credentials(),
            amount_rub=Decimal("100.00"),
            markup_pct=Decimal("2.5"),
            order_id=ORDER_ID,
            method_key="sbp",
            description="Test payment",
            callback_url="https://backend.example/api/anore",
            user_identity=user_identity,
        )


@pytest.mark.parametrize(
    ("telegram_id", "telegram_username", "expected"),
    [
        (700100001, "tester", {"type": "telegram_id", "value": "700100001", "telegram_username": "tester"}),
        (700100002, "@tester", {"type": "telegram_id", "value": "700100002", "telegram_username": "tester"}),
        (700100003, "bad name!", {"type": "telegram_id", "value": "700100003"}),
        (700100004, "   ", {"type": "telegram_id", "value": "700100004"}),
        (700100005, None, {"type": "telegram_id", "value": "700100005"}),
    ],
)
def test_build_user_identity_prefers_telegram_id(telegram_id, telegram_username, expected):
    assert (
        anore.build_user_identity(
            telegram_id=telegram_id,
            telegram_username=telegram_username,
            email="user@example.com",
            user_id=17,
        )
        == expected
    )


@pytest.mark.parametrize(
    ("telegram_id", "email", "expected"),
    [
        (None, "user@example.com", {"type": "email", "value": "user@example.com"}),
        (0, "user@example.com", {"type": "email", "value": "user@example.com"}),
        (None, "not-an-email", {"type": "external_id", "value": "17"}),
        (None, " user@example.com ", {"type": "email", "value": "user@example.com"}),
        (None, None, {"type": "external_id", "value": "17"}),
    ],
)
def test_build_user_identity_falls_back_to_email_then_external_id(
    telegram_id, email, expected
):
    assert (
        anore.build_user_identity(
            telegram_id=telegram_id,
            telegram_username=None,
            email=email,
            user_id=17,
        )
        == expected
    )


def test_build_user_identity_without_any_identifier_fails():
    with pytest.raises(anore.AnoreError, match="anore_configuration_error"):
        anore.build_user_identity(
            telegram_id=None, telegram_username=None, email=None, user_id=None
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"success": False},
        {"id": "invalid-id"},
        {"orderId": "another-order"},
        {"amount": 102.48},
        {"amount": 1200.00},
        {"amount": "nan"},
        {"currency": "usd"},
        {"status": "paid"},
        {"paymentUrl": "https://evil.example/pay"},
        {"expiresIn": 0},
    ],
)
async def test_create_invoice_rejects_invalid_provider_response(monkeypatch, overrides):
    async def request(*_args, **_kwargs):
        result = _invoice_result()
        result.update(overrides)
        return result

    monkeypatch.setattr(anore, "_request", request)

    with pytest.raises(anore.AnoreError):
        await anore.create_invoice(
            credentials=_credentials(),
            amount_rub=Decimal("100.00"),
            markup_pct=Decimal("2.5"),
            order_id=ORDER_ID,
            method_key="sbp",
            description="Test payment",
            callback_url="https://backend.example/api/anore",
            user_identity=dict(USER_IDENTITY),
        )


async def test_create_invoice_accepts_informational_rub_amount(monkeypatch):
    async def request(*_args, **_kwargs):
        return _invoice_result(rubAmount=103.00)

    monkeypatch.setattr(anore, "_request", request)

    result = await anore.create_invoice(
        credentials=_credentials(),
        amount_rub=Decimal("100.00"),
        markup_pct=Decimal("2.5"),
        order_id=ORDER_ID,
        method_key="sbp",
        description="Test payment",
        callback_url="https://backend.example/api/anore",
        user_identity=dict(USER_IDENTITY),
    )

    assert result["provider_amount"] == Decimal("102.50")


async def test_status_validates_identity_amount_and_status(monkeypatch):
    async def request(*_args, **_kwargs):
        return _status_result()

    monkeypatch.setattr(anore, "_request", request)
    expected = anore.ExpectedPayment(PAYMENT_ID, ORDER_ID, Decimal("102.50"))

    assert await anore.get_payment_status(_credentials(), expected) == "paid"

    snapshot = await anore.fetch_payment_status(_credentials(), expected)
    assert snapshot.status == "paid"
    assert snapshot.invoice_amount == Decimal("102.50")
    assert snapshot.rub_amount == Decimal("102.50")
    assert snapshot.rub_warning is None


async def test_status_accepts_exact_paid_case_with_diverging_rub_amount(monkeypatch):
    async def request(*_args, **_kwargs):
        return _status_result(amount=1197.94, rub_amount=1198.00)

    monkeypatch.setattr(anore, "_request", request)
    expected = anore.ExpectedPayment(PAYMENT_ID, ORDER_ID, Decimal("1197.94"))

    snapshot = await anore.fetch_payment_status(_credentials(), expected)

    assert snapshot.status == "paid"
    assert snapshot.invoice_amount == Decimal("1197.94")
    assert snapshot.rub_amount == Decimal("1198.00")
    assert snapshot.rub_warning is None


async def test_status_amount_mismatch_reports_expected_amount_rub_and_currency(monkeypatch):
    async def request(*_args, **_kwargs):
        return _status_result(amount=1200.00, rub_amount=1200.00)

    monkeypatch.setattr(anore, "_request", request)
    expected = anore.ExpectedPayment(PAYMENT_ID, ORDER_ID, Decimal("102.50"))

    with pytest.raises(anore.AnoreError) as exc_info:
        await anore.fetch_payment_status(_credentials(), expected)

    assert str(exc_info.value) == "anore_payment_amount_mismatch"
    assert exc_info.value.detail == (
        "expected=102.50 amount=1200.00 rubAmount=1200.00 currency=rub"
    )


@pytest.mark.parametrize(
    "rub_amount",
    [None, 90.00, 500.00, "broken"],
)
async def test_status_does_not_block_on_informational_rub_amount(monkeypatch, rub_amount):
    async def request(*_args, **_kwargs):
        return _status_result(rub_amount=rub_amount)

    monkeypatch.setattr(anore, "_request", request)
    expected = anore.ExpectedPayment(PAYMENT_ID, ORDER_ID, Decimal("102.50"))

    snapshot = await anore.fetch_payment_status(_credentials(), expected)

    assert snapshot.status == "paid"
    if rub_amount is None or rub_amount == "broken":
        assert snapshot.rub_amount is None
        assert snapshot.rub_warning == "rubAmount_missing_or_invalid"
    else:
        assert snapshot.rub_amount == Decimal(str(rub_amount)).quantize(Decimal("0.01"))
        assert snapshot.rub_warning is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"id": "invalid-id"},
        {"amount": 102.48},
        {"amount": 1200.00},
        {"currency": "usd"},
        {"status": "unknown"},
        {"paid": "true"},
        {"paid": False},
    ],
)
async def test_status_rejects_identity_amount_or_status_mismatch(monkeypatch, overrides):
    async def request(*_args, **_kwargs):
        result = _status_result()
        result.update(overrides)
        return result

    monkeypatch.setattr(anore, "_request", request)
    expected = anore.ExpectedPayment(PAYMENT_ID, ORDER_ID, Decimal("102.50"))

    with pytest.raises(anore.AnoreError):
        await anore.get_payment_status(_credentials(), expected)


async def _configure(db):
    db.add(
        PaymentProviderSettings(
            provider="anore", webhook_path="/api/anore", shop_id=SHOP_ID
        )
    )
    await set_secret(db, "anore_api_key", SecretCategory.PAYMENTS, API_KEY)
    await set_secret(db, "anore_webhook_secret", SecretCategory.PAYMENTS, SECRET)
    await db.commit()


async def _payment(
    db,
    user,
    *,
    status="pending",
    amount=Decimal("102.50"),
    local_amount=Decimal("100.00"),
):
    payment = Payment(
        user_id=user.id,
        amount=local_amount,
        currency="RUB",
        provider="anore",
        external_id=PAYMENT_ID,
        provider_amount=amount,
        provider_order_id=ORDER_ID,
        status=status,
        payment_type="balance",
        payment_method="sbp",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)
    return payment


def _webhook_payload(*, event="payment.succeeded", **overrides) -> dict:
    payload = {
        "event": event,
        "id": PAYMENT_ID,
        "orderId": ORDER_ID,
        "amount": 102.50,
        "rubAmount": 102.50,
        "currency": "rub",
        "status": "paid" if event == "payment.succeeded" else "expired",
        "description": "Test payment",
        "shop": "shop.anore.cc",
        "createdAt": "2026-12-02T12:00:00.000Z",
    }
    payload.update(overrides)
    return payload


def _sign(raw_body: bytes) -> str:
    return hmac.new(SECRET.encode(), raw_body, hashlib.sha256).hexdigest()


async def _post_webhook(client, payload: dict, *, signature: str | None = None):
    raw_body = json.dumps(payload, separators=(",", ":")).encode()
    return await client.post(
        "/api/anore",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "Anore-Event": payload["event"],
            "Anore-Delivery-Id": "delivery-1",
            "Anore-Signature": signature or _sign(raw_body),
        },
    )


async def test_signed_webhook_retains_identity_for_creating_invoice_without_settlement(
    db, client, make_user, monkeypatch,
):
    await _configure(db)
    user = await make_user(telegram_id=700100099)
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="anore",
                      payment_type="gift", status="creating", provider_order_id=ORDER_ID)
    db.add(payment)
    await db.commit()
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)
    assert (await _post_webhook(client, _webhook_payload())).status_code == 200
    await db.refresh(payment)
    assert payment.external_id == PAYMENT_ID and payment.status == "creating"
    assert payment.status_check_requested_at is not None and queued == []
    assert (await _post_webhook(client, _webhook_payload())).status_code == 200


async def test_lost_create_response_is_recovered_by_signed_webhook_and_authoritative_status(
    db, client, make_user, monkeypatch,
):
    from app.services.invoice_dispatch import mark_dispatched

    await _configure(db)
    user = await make_user(telegram_id=700100098)
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="anore",
                      payment_type="balance", payment_method="sbp", status="pending")
    captured = {}

    async def lost_response(**kwargs):
        captured.update(kwargs)
        mark_dispatched()
        raise anore.AnoreError("anore_provider_error", "transport=timeout")

    monkeypatch.setattr(payment_invoice.anore_svc, "create_invoice", lost_response)
    with pytest.raises(HTTPException):
        await payment_invoice.create_anore_invoice(
            db, payment, user=user, amount_rub=Decimal("100"), method_key="sbp",
            invoice_type="topup", markup_pct=Decimal("2.5"),
        )
    await db.refresh(payment)
    assert payment.status == "creating" and payment.provider_amount == Decimal("102.50")
    assert payment.invoice_dispatch_started_at is not None
    assert (await _post_webhook(client, _webhook_payload(orderId=captured["order_id"]))).status_code == 200
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", factory)

    async def verified_status(_credentials, expected):
        assert expected.external_id == PAYMENT_ID and expected.order_id == captured["order_id"]
        assert expected.amount == Decimal("102.50")
        return anore.PaymentStatus("paid", Decimal("102.50"), Decimal("102.50"), None)

    monkeypatch.setattr(anore, "fetch_payment_status", verified_status)
    await payment_checker._recover_creating_payments()
    await db.refresh(payment)
    assert payment.status == "pending" and payment.provider_confirmed_status == "paid"
    await payment_invoice._persist_created_payment(db, payment, external_id=PAYMENT_ID, payment_url=CHECKOUT_URL)
    await db.refresh(payment)
    assert payment.status == "pending" and payment.provider_confirmed_status == "paid"


async def test_webhook_queues_durable_check_and_acknowledges(db, client, make_user, monkeypatch):
    await _configure(db)
    user = await make_user(telegram_id=700100001)
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    response = await _post_webhook(client, _webhook_payload())

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert queued == [payment.id]
    await db.refresh(payment)
    assert payment.status_check_requested_at is not None
    assert payment.provider_webhook_delivery_id == "delivery-1"

    duplicate = await _post_webhook(client, _webhook_payload())
    assert duplicate.status_code == 200
    assert duplicate.json() == {"ok": True}
    assert queued == [payment.id]


async def test_webhook_then_checker_completes_balance_once(
    db, client, make_user, monkeypatch
):
    await _configure(db)
    user = await make_user(telegram_id=700100004, balance=Decimal("0.00"))
    payment = await _payment(db, user)
    monkeypatch.setattr(webhooks.payment_checker, "request_check", lambda _id: None)
    checker_engine = create_async_engine(db.bind.url, poolclass=NullPool)
    monkeypatch.setattr(
        payment_checker,
        "AsyncSessionFactory",
        async_sessionmaker(checker_engine, expire_on_commit=False),
    )

    async def status(_credentials, expected):
        assert expected.amount == Decimal("102.50")
        return anore.PaymentStatus(
            status="paid",
            invoice_amount=Decimal("102.50"),
            rub_amount=Decimal("102.50"),
        )

    async def quiet(*_args, **_kwargs):
        return None

    monkeypatch.setattr(payment_checker.anore_svc, "fetch_payment_status", status)
    monkeypatch.setattr(payment_checker.telegram_notify, "send_to_user", quiet)

    try:
        response = await _post_webhook(client, _webhook_payload())
        assert response.status_code == 200

        assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
        await db.refresh(payment)
        await db.refresh(user)
        assert payment.status == "completed"
        assert payment.provider_rub_amount == Decimal("102.50")
        assert user.balance == Decimal("100.00")

        assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
        await db.refresh(user)
        assert user.balance == Decimal("100.00")
    finally:
        await checker_engine.dispose()


async def test_webhook_and_checker_complete_exact_paid_case_781_once(
    db, client, make_user, monkeypatch
):
    await _configure(db)
    user = await make_user(telegram_id=700100010, balance=Decimal("0.00"))
    payment = await _payment(
        db,
        user,
        amount=Decimal("1197.94"),
        local_amount=Decimal("1197.94"),
    )
    monkeypatch.setattr(webhooks.payment_checker, "request_check", lambda _id: None)
    checker_engine = create_async_engine(db.bind.url, poolclass=NullPool)
    monkeypatch.setattr(
        payment_checker,
        "AsyncSessionFactory",
        async_sessionmaker(checker_engine, expire_on_commit=False),
    )

    async def status(_credentials, expected):
        assert expected.amount == Decimal("1197.94")
        return anore.PaymentStatus(
            status="paid",
            invoice_amount=Decimal("1197.94"),
            rub_amount=Decimal("1198.00"),
        )

    async def quiet(*_args, **_kwargs):
        return None

    monkeypatch.setattr(payment_checker.anore_svc, "fetch_payment_status", status)
    monkeypatch.setattr(payment_checker.telegram_notify, "send_to_user", quiet)

    try:
        webhook = await _post_webhook(
            client,
            _webhook_payload(amount=1197.94, rubAmount=1198.00),
        )
        assert webhook.status_code == 200
        await db.refresh(payment)
        assert payment.provider_rub_amount == Decimal("1198.00")

        assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
        await db.refresh(payment)
        await db.refresh(user)
        assert payment.status == "completed"
        assert payment.provider_confirmed_status == "paid"
        assert payment.confirmation_method == "webhook"
        assert payment.amount == Decimal("1197.94")
        assert payment.provider_amount == Decimal("1197.94")
        assert payment.provider_rub_amount == Decimal("1198.00")
        assert payment.completed_at is not None
        assert user.balance == Decimal("1197.94")

        assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
        await db.refresh(user)
        assert user.balance == Decimal("1197.94")
    finally:
        await checker_engine.dispose()


async def test_manual_check_alone_persists_provider_rub_amount(
    db, make_user, monkeypatch, caplog
):
    await _configure(db)
    user = await make_user(telegram_id=700100011, balance=Decimal("0.00"))
    payment = await _payment(db, user)
    checker_engine = create_async_engine(db.bind.url, poolclass=NullPool)
    monkeypatch.setattr(
        payment_checker,
        "AsyncSessionFactory",
        async_sessionmaker(checker_engine, expire_on_commit=False),
    )

    async def status(_credentials, expected):
        return anore.PaymentStatus(
            status="paid",
            invoice_amount=expected.amount,
            rub_amount=Decimal("103.00"),
        )

    async def quiet(*_args, **_kwargs):
        return None

    monkeypatch.setattr(payment_checker.anore_svc, "fetch_payment_status", status)
    monkeypatch.setattr(payment_checker.telegram_notify, "send_to_user", quiet)

    try:
        assert await payment_checker.check_payment_by_id(payment.id, "manual_check") == "completed"
        await db.refresh(payment)
        await db.refresh(user)
        assert payment.status == "completed"
        assert payment.provider_rub_amount == Decimal("103.00")
        assert payment.provider_webhook_delivery_id is None
        assert user.balance == Decimal("100.00")
    finally:
        await checker_engine.dispose()


async def test_manual_check_logs_missing_rub_amount_advisory(
    db, make_user, monkeypatch, caplog
):
    await _configure(db)
    user = await make_user(telegram_id=700100012)
    payment = await _payment(db, user)
    checker_engine = create_async_engine(db.bind.url, poolclass=NullPool)
    monkeypatch.setattr(
        payment_checker,
        "AsyncSessionFactory",
        async_sessionmaker(checker_engine, expire_on_commit=False),
    )

    async def status(_credentials, expected):
        return anore.PaymentStatus(
            status="pending",
            invoice_amount=expected.amount,
            rub_amount=None,
            rub_warning="rubAmount_missing_or_invalid",
        )

    async def quiet(*_args, **_kwargs):
        return None

    monkeypatch.setattr(payment_checker.anore_svc, "fetch_payment_status", status)
    monkeypatch.setattr(payment_checker.telegram_notify, "send_to_user", quiet)

    try:
        with caplog.at_level("WARNING", logger="app.services.payment_checker"):
            assert await payment_checker.check_payment_by_id(payment.id, "auto_check") == "pending"
        await db.refresh(payment)
        assert payment.provider_rub_amount is None
        advisories = [
            record.getMessage()
            for record in caplog.records
            if "status check advisory" in record.getMessage()
        ]
        assert len(advisories) == 1
        assert f"payment {payment.id}" in advisories[0]
        assert "rubAmount_missing_or_invalid" in advisories[0]
    finally:
        await checker_engine.dispose()


@pytest.mark.parametrize(
    "methods",
    [("webhook", "auto_check"), ("webhook", "webhook", "manual_check")],
)
async def test_concurrent_anore_checks_credit_balance_once(
    db, make_user, monkeypatch, methods
):
    await _configure(db)
    user = await make_user(telegram_id=700100013, balance=Decimal("0.00"))
    payment = await _payment(db, user)
    checker_engine = create_async_engine(db.bind.url, poolclass=NullPool)
    monkeypatch.setattr(
        payment_checker,
        "AsyncSessionFactory",
        async_sessionmaker(checker_engine, expire_on_commit=False),
    )

    async def status(_credentials, expected):
        await asyncio.sleep(0)
        return anore.PaymentStatus(
            status="paid",
            invoice_amount=expected.amount,
            rub_amount=Decimal("102.50"),
        )

    async def quiet(*_args, **_kwargs):
        return None

    monkeypatch.setattr(payment_checker.anore_svc, "fetch_payment_status", status)
    monkeypatch.setattr(payment_checker.telegram_notify, "send_to_user", quiet)

    try:
        results = await asyncio.gather(
            *(payment_checker.check_payment_by_id(payment.id, method) for method in methods)
        )
        assert set(results) == {"completed"}
        await db.refresh(payment)
        await db.refresh(user)
        assert payment.status == "completed"
        assert payment.provider_rub_amount == Decimal("102.50")
        assert user.balance == Decimal("100.00")
    finally:
        await checker_engine.dispose()


async def test_check_payment_status_reports_stable_reason_code(db, make_user, monkeypatch):
    await _configure(db)
    user = await make_user(telegram_id=700100014)
    payment = await _payment(db, user)
    checker_engine = create_async_engine(db.bind.url, poolclass=NullPool)
    monkeypatch.setattr(
        payment_checker,
        "AsyncSessionFactory",
        async_sessionmaker(checker_engine, expire_on_commit=False),
    )

    async def broken_provider(_credentials, _expected):
        raise anore.AnoreError("anore_payment_amount_mismatch", "expected=102.50 amount=1")

    async def broken_transport(_credentials, _expected):
        raise RuntimeError("ReadTimeout while talking to the provider")

    monkeypatch.setattr(payment_checker.anore_svc, "fetch_payment_status", broken_provider)
    outcome = await payment_checker.check_payment_outcome(payment.id, "manual_check")
    assert outcome.status == "error"
    assert outcome.reason == "anore_payment_amount_mismatch"

    monkeypatch.setattr(payment_checker.anore_svc, "fetch_payment_status", broken_transport)
    outcome = await payment_checker.check_payment_outcome(payment.id, "manual_check")
    assert outcome.status == "error"
    assert outcome.reason == "provider_check_failed"
    await checker_engine.dispose()


async def test_create_anore_invoice_builds_identity_from_telegram_user(
    db, make_user, monkeypatch
):
    await _configure(db)
    user = await make_user(telegram_id=700100015, username="@wired_user")
    payment = await _payment(db, user)
    captured = {}

    async def create_invoice(*_args, **kwargs):
        captured.update(kwargs)
        return {
            "transaction_id": PAYMENT_ID,
            "order_id": ORDER_ID,
            "url": CHECKOUT_URL,
            "method_key": "sbp",
            "rub_amount": Decimal("100.00"),
            "provider_amount": Decimal("102.50"),
            "display_amount": Decimal("102.50"),
            "display_currency": "RUB",
            "markup_percent": Decimal("2.50"),
            "expires_at": datetime.now(timezone.utc),
        }

    monkeypatch.setattr(payment_invoice.anore_svc, "create_invoice", create_invoice)

    result = await payment_invoice.create_anore_invoice(
        db,
        payment,
        user=user,
        amount_rub=Decimal("100.00"),
        method_key="sbp",
        invoice_type="topup",
        markup_pct=Decimal("2.50"),
    )

    assert captured["user_identity"] == {
        "type": "telegram_id",
        "value": "700100015",
        "telegram_username": "wired_user",
    }
    assert result["provider_amount"] == Decimal("102.50")
    await db.refresh(payment)
    assert payment.external_id == PAYMENT_ID
    assert payment.provider_order_id == ORDER_ID


async def test_create_anore_invoice_falls_back_to_verified_email_identity(
    db, make_user, monkeypatch
):
    await _configure(db)
    user = await make_user(telegram_id=None)
    db.add(
        ExternalLogin(
            provider="yandex",
            provider_subject="yandex-subject-1",
            user_id=user.id,
            email="bound@example.com",
            email_verified=True,
        )
    )
    db.add(
        ExternalLogin(
            provider="google",
            provider_subject="google-subject-1",
            user_id=user.id,
            email="unverified@example.com",
            email_verified=False,
        )
    )
    await db.commit()
    payment = await _payment(db, user)
    captured = {}

    async def create_invoice(*_args, **kwargs):
        captured.update(kwargs)
        return {
            "transaction_id": PAYMENT_ID,
            "order_id": ORDER_ID,
            "url": CHECKOUT_URL,
            "method_key": "sbp",
            "rub_amount": Decimal("100.00"),
            "provider_amount": Decimal("102.50"),
            "display_amount": Decimal("102.50"),
            "display_currency": "RUB",
            "markup_percent": Decimal("2.50"),
            "expires_at": datetime.now(timezone.utc),
        }

    monkeypatch.setattr(payment_invoice.anore_svc, "create_invoice", create_invoice)

    await payment_invoice.create_anore_invoice(
        db,
        payment,
        user=user,
        amount_rub=Decimal("100.00"),
        method_key="sbp",
        invoice_type="topup",
        markup_pct=Decimal("2.50"),
    )

    assert captured["user_identity"] == {"type": "email", "value": "bound@example.com"}


async def test_webhook_amount_mismatch_queues_authoritative_check_and_returns_200(
    db, client, make_user, monkeypatch, caplog
):
    await _configure(db)
    user = await make_user(telegram_id=700100005)
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    with caplog.at_level("WARNING", logger="app.api.v1.webhooks"):
        response = await _post_webhook(client, _webhook_payload(amount=1200.00))

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert queued == [payment.id]
    await db.refresh(payment)
    assert payment.provider_rub_amount == Decimal("102.50")
    assert payment.provider_webhook_delivery_id == "delivery-1"
    mismatch_warnings = [
        record.getMessage()
        for record in caplog.records
        if "amount check failed" in record.getMessage()
    ]
    assert len(mismatch_warnings) == 1
    assert "reason=anore_payment_amount_mismatch" in mismatch_warnings[0]
    assert f"payment={payment.id}" in mismatch_warnings[0]
    assert "expected=102.50 amount=1200.00" in mismatch_warnings[0]
    assert "rubAmount=102.50 currency=rub" in mismatch_warnings[0]


async def test_webhook_duplicate_delivery_with_mismatched_amount_does_not_requeue(
    db, client, make_user, monkeypatch
):
    await _configure(db)
    user = await make_user(telegram_id=700100009)
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    for _ in range(2):
        response = await _post_webhook(client, _webhook_payload(amount=1200.00))
        assert response.status_code == 200

    assert queued == [payment.id]


@pytest.mark.parametrize("rub_amount", [90.00, 500.00])
async def test_webhook_rub_amount_divergence_is_accepted_without_warnings(
    db, client, make_user, monkeypatch, caplog, rub_amount
):
    await _configure(db)
    user = await make_user(telegram_id=700100006)
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    with caplog.at_level("WARNING", logger="app.api.v1.webhooks"):
        response = await _post_webhook(client, _webhook_payload(rubAmount=rub_amount))

    assert response.status_code == 200
    assert queued == [payment.id]
    await db.refresh(payment)
    assert payment.provider_rub_amount == Decimal(str(rub_amount)).quantize(Decimal("0.01"))
    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.levelname == "WARNING"
    ]
    assert not warnings


async def test_webhook_missing_rub_amount_is_accepted_with_warning(
    db, client, make_user, monkeypatch, caplog
):
    await _configure(db)
    user = await make_user(telegram_id=700100007)
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)
    payload = _webhook_payload()
    payload.pop("rubAmount")

    with caplog.at_level("WARNING", logger="app.api.v1.webhooks"):
        response = await _post_webhook(client, payload)

    assert response.status_code == 200
    assert queued == [payment.id]
    await db.refresh(payment)
    assert payment.provider_rub_amount is None
    advisory = [
        record.getMessage()
        for record in caplog.records
        if "Anore webhook amount advisory" in record.getMessage()
    ]
    assert len(advisory) == 1
    assert "reason=rubAmount_missing_or_invalid" in advisory[0]


async def test_webhook_ignores_terminal_payment_without_requeue_or_recredit(
    db, client, make_user, monkeypatch
):
    await _configure(db)
    user = await make_user(telegram_id=700100008, balance=Decimal("50.00"))
    payment = await _payment(db, user, status="completed")
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    mismatch = await _post_webhook(client, _webhook_payload(amount=1200.00))
    assert mismatch.status_code == 200
    assert queued == []

    response = await _post_webhook(client, _webhook_payload())
    assert response.status_code == 200
    assert queued == []
    await db.refresh(user)
    assert user.balance == Decimal("50.00")


async def test_webhook_rejects_bad_signature_event_or_formats(
    db, client, make_user, monkeypatch, caplog
):
    await _configure(db)
    user = await make_user(telegram_id=700100002)
    await _payment(db, user)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    bad_signature = await _post_webhook(client, _webhook_payload(), signature="0" * 64)
    assert bad_signature.status_code == 400
    assert bad_signature.json()["detail"] == "invalid_payment_webhook_signature"

    with caplog.at_level("WARNING", logger="app.api.v1.webhooks"):
        raw_body = json.dumps(_webhook_payload(), separators=(",", ":")).encode()
        event_mismatch = await client.post(
            "/api/anore",
            content=raw_body,
            headers={
                "Content-Type": "application/json",
                "Anore-Event": "payment.expired",
                "Anore-Delivery-Id": "delivery-1",
                "Anore-Signature": _sign(raw_body),
            },
        )
    assert event_mismatch.status_code == 400
    assert event_mismatch.json()["detail"] == "invalid_payment_webhook"
    assert "reason=event_mismatch" in caplog.text

    bad_external_id = await _post_webhook(client, _webhook_payload(id="not-a-uuid"))
    assert bad_external_id.status_code == 400
    assert bad_external_id.json()["detail"] == "invalid_payment_webhook"

    bad_order = await _post_webhook(client, _webhook_payload(orderId=""))
    assert bad_order.status_code == 400
    assert bad_order.json()["detail"] == "invalid_payment_webhook"

    bad_status = await _post_webhook(client, _webhook_payload(status="expired"))
    assert bad_status.status_code == 400
    assert bad_status.json()["detail"] == "invalid_payment_webhook"

    assert queued == []


async def test_webhook_acknowledges_payout_and_unknown_payment(db, client, make_user, monkeypatch):
    await _configure(db)
    user = await make_user(telegram_id=700100003)
    await _payment(db, user)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    payout = await _post_webhook(
        client,
        {
            "event": "payout.succeeded",
            "id": "WD-42",
            "status": "paid",
            "amount": 10000,
            "currency": "RUB",
        },
    )
    assert payout.status_code == 200
    assert payout.json() == {"ok": True}
    assert queued == []

    unknown = await _post_webhook(client, _webhook_payload(id="00000000-0000-4000-8000-000000000000"))
    assert unknown.status_code == 200
    assert unknown.json() == {"ok": True}
    assert queued == []

    unknown_order = await _post_webhook(
        client, _webhook_payload(orderId="ttx_unknown_order")
    )
    assert unknown_order.status_code == 200
    assert unknown_order.json() == {"ok": True}
    assert queued == []


async def test_admin_lists_and_configures_anore_provider(db, make_user):
    providers = await list_admin_payment_providers(db=db)
    anore_provider = next(p for p in providers if p.provider == "anore")
    assert anore_provider.ready is False
    assert anore_provider.shop_id is None

    actor = await make_user()
    configured = await update_admin_payment_provider(
        "anore",
        AdminPaymentProviderUpdate(
            shop_id=SHOP_ID, api_key=API_KEY, webhook_secret=SECRET
        ),
        db=db,
        session={"user_id": actor.id},
    )

    assert configured.ready is True
    assert configured.shop_id == SHOP_ID
    assert configured.api_key_configured is True
    assert configured.webhook_secret_configured is True
    assert configured.webhook_path == "/api/anore"
    assert configured.payment_timeout_minutes is None


@pytest.mark.parametrize(
    ("field", "value", "detail"),
    [
        ("api_key", "bad", "invalid_anore_api_key"),
        ("api_key", "an_live key", "invalid_anore_api_key"),
        ("webhook_secret", "bad secret", "invalid_anore_webhook_secret"),
        ("merchant_id", "1", "anore_uses_shop_id"),
        ("payment_timeout_minutes", 60, "invalid_payment_provider_field"),
    ],
)
async def test_admin_anore_rejects_invalid_or_unsupported_fields(
    db, make_user, field, value, detail
):
    actor = await make_user()
    with pytest.raises(HTTPException) as exc:
        await update_admin_payment_provider(
            "anore",
            AdminPaymentProviderUpdate(**{field: value}),
            db=db,
            session={"user_id": actor.id},
        )
    assert exc.value.detail == detail
