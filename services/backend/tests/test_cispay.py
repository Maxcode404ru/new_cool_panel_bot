import hashlib
import hmac
import json
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.v1 import webhooks
from app.models import Payment, PaymentMethod, PaymentProviderSettings
from app.services import cispay, payment_checker, payment_disputes, payment_invoice
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import set_secret
from app.services.user import checkout

SHOP_ID = "b78d330b-7ad9-42c7-b3c4-b002682dca73"
API_KEY = "cis_sec_test_key"
PAYMENT_ID = "a3e30212-f4d8-4f96-a97c-b42efef33719"
ORDER_ID = "ttx-cispay-order"
CHECKOUT_URL = f"https://checkout.cispay.app/pay/{PAYMENT_ID}"
PROVIDER_AMOUNT = Decimal("102.50")
PROVIDER_USD_AMOUNT = Decimal("1.14")
PROVIDER_FX_RATE = Decimal("89.9123")
_MISSING = object()


def test_legacy_cispay_method_keys_map_to_card_mir():
    assert cispay.canonical_method_key("mir_card") == "card_mir"
    assert cispay.canonical_method_key("card") == "card_mir"
    assert cispay.canonical_method_key("card_mir") == "card_mir"


async def test_documented_request_validation_releases_reserved_invoice(db, make_user, monkeypatch):
    from app.services.invoice_dispatch import track_invoice_dispatch

    user = await make_user(telegram_id=940001)
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="cispay",
                      payment_type="balance", status="pending")
    await payment_invoice._reserve_plan_invoice(db, payment, "ttx_validation")
    real_client = httpx.AsyncClient

    def handler(_request):
        return httpx.Response(422, json={"detail": [{
            "loc": ["body", "amount"], "msg": "invalid amount", "type": "value_error",
        }]})

    monkeypatch.setattr(cispay.httpx, "AsyncClient",
                        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    with pytest.raises(cispay.CisPayError):
        async with track_invoice_dispatch(db, payment):
            await cispay._request("POST", "/payments", cispay.CisPayCredentials(SHOP_ID, API_KEY), json={})
    await db.refresh(payment)
    assert payment.status == "failed"


@pytest.fixture(autouse=True)
def _isolate_payment_followups(monkeypatch, db):
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", factory)
    monkeypatch.setattr(payment_disputes, "AsyncSessionFactory", factory)

    async def _quiet(*_args, **_kwargs):
        return None

    monkeypatch.setattr(payment_checker.notify, "_send", _quiet)
    monkeypatch.setattr(payment_disputes.notify, "notify_payment_dispute", _quiet)
    monkeypatch.setattr(payment_disputes.user_notify, "notify_payment_refunded", _quiet)


async def _configure(db):
    db.add(PaymentProviderSettings(provider="cispay", webhook_path="/api/cispay"))
    await set_secret(db, "cispay_merchant_id", SecretCategory.PAYMENTS, SHOP_ID)
    await set_secret(db, "cispay_api_key", SecretCategory.PAYMENTS, API_KEY)
    await db.commit()


async def _payment(db, user, *, status="pending", payment_method="sbp", usd_amount=None):
    payment = Payment(
        user_id=user.id,
        amount=Decimal("100.00"),
        currency="RUB",
        provider="cispay",
        external_id=PAYMENT_ID,
        provider_amount=PROVIDER_AMOUNT,
        provider_order_id=ORDER_ID,
        status=status,
        payment_type="balance",
        payment_method=payment_method,
        usd_amount=usd_amount,
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)
    return payment


def _status_result(*, status="PAID", is_sandbox=_MISSING, **overrides):
    result = {
        "id": PAYMENT_ID,
        "order_id": ORDER_ID,
        "amount": 10250,
        "currency": "RUB",
        "payment_method": "SBP",
        "method_selection_required": False,
        "status": status,
    }
    if is_sandbox is not _MISSING:
        result["is_sandbox"] = is_sandbox
    result.update(overrides)
    return result


def _crypto_status_result(*, status="PAID", is_sandbox=_MISSING, **overrides):
    result = {
        "id": PAYMENT_ID,
        "order_id": ORDER_ID,
        "amount": 114,
        "currency": "USD",
        "source_currency": "RUB",
        "source_amount": 10250,
        "fx_rate": str(PROVIDER_FX_RATE),
        "payment_method": "CRYPTO",
        "method_selection_required": False,
        "status": status,
    }
    if is_sandbox is not _MISSING:
        result["is_sandbox"] = is_sandbox
    result.update(overrides)
    return result


def _webhook_payload(*, status="PAID", is_sandbox=_MISSING):
    payload = {
        "store_id": SHOP_ID,
        "id": PAYMENT_ID,
        "order_id": ORDER_ID,
        "payment_method": "SBP",
        "status": status,
        "amount": 10250,
        "currency": "RUB",
    }
    if is_sandbox is not _MISSING:
        payload["is_sandbox"] = is_sandbox
    return payload


def _crypto_webhook_payload(*, status="PAID", is_sandbox=_MISSING, **overrides):
    payload = {
        "store_id": SHOP_ID,
        "id": PAYMENT_ID,
        "order_id": ORDER_ID,
        "payment_method": "CRYPTO",
        "status": status,
        "amount": 114,
        "currency": "USD",
        "source_currency": "RUB",
        "source_amount": 10250,
    }
    if is_sandbox is not _MISSING:
        payload["is_sandbox"] = is_sandbox
    payload.update(overrides)
    return payload


def _signature(raw_body: bytes) -> str:
    return hmac.new(API_KEY.encode(), raw_body, hashlib.sha256).hexdigest()


async def _post_webhook(client, payload: dict):
    raw_body = json.dumps(payload, separators=(",", ":")).encode()
    return await client.post(
        "/api/cispay",
        content=raw_body,
        headers={"Content-Type": "application/json", "X-Signature": _signature(raw_body)},
    )


def test_webhook_signature_is_byte_exact():
    raw_body = b'{ "status": "PAID" }'
    signature = _signature(raw_body)

    assert cispay.verify_webhook_signature(raw_body, signature, API_KEY)
    assert not cispay.verify_webhook_signature(raw_body + b" ", signature, API_KEY)
    assert not cispay.verify_webhook_signature(raw_body, None, API_KEY)


@pytest.mark.parametrize(
    ("method_key", "provider_method"),
    [("sbp", "SBP"), ("card_mir", "CARD")],
)
async def test_create_invoice_pins_selected_method_and_amount(monkeypatch, method_key, provider_method):
    requests = []
    real_client = httpx.AsyncClient

    def handler(request):
        requests.append(request)
        sent = json.loads(request.content)
        return httpx.Response(
            201,
            json={
                "id": PAYMENT_ID,
                "order_id": ORDER_ID,
                "amount": sent["amount"],
                "currency": "RUB",
                "status": "PENDING",
                "charged_amount": sent["amount"],
                "payment_url": CHECKOUT_URL,
            },
        )

    monkeypatch.setattr(
        cispay.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    result = await cispay.create_invoice(
        credentials=cispay.CisPayCredentials(SHOP_ID, API_KEY),
        amount_rub=Decimal("100.00"),
        markup_pct=Decimal("2.5"),
        order_id=ORDER_ID,
        method_key=method_key,
        customer_id="17",
        description="Test payment",
        payload=ORDER_ID,
    )

    body = json.loads(requests[0].content)
    assert requests[0].method == "POST"
    assert str(requests[0].url) == "https://api.cispay.app/payments"
    assert requests[0].headers["X-Shop-ID"] == SHOP_ID
    assert requests[0].headers["X-Api-Key"] == API_KEY
    assert body["payment_method"] == provider_method
    assert body["amount"] == 10250
    assert body["order_id"] == ORDER_ID
    if method_key == "sbp":
        assert body["customer_id"] == "17"
    else:
        assert "customer_id" not in body
    assert result["provider_amount"] == PROVIDER_AMOUNT
    assert result["display_amount"] == PROVIDER_AMOUNT
    assert result["method_key"] == method_key
    assert result["url"] == CHECKOUT_URL


async def test_create_crypto_invoice_uses_rub_source_and_returns_usd_display(monkeypatch):
    requests = []
    real_client = httpx.AsyncClient

    def handler(request):
        requests.append(request)
        sent = json.loads(request.content)
        return httpx.Response(
            201,
            json={
                "id": PAYMENT_ID,
                "order_id": ORDER_ID,
                "amount": 114,
                "currency": "USD",
                "source_currency": "RUB",
                "source_amount": sent["amount"],
                "fx_rate": float(PROVIDER_FX_RATE),
                "status": "PENDING",
                "charged_amount": 114,
                "payment_url": CHECKOUT_URL,
            },
        )

    monkeypatch.setattr(
        cispay.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    result = await cispay.create_invoice(
        credentials=cispay.CisPayCredentials(SHOP_ID, API_KEY),
        amount_rub=Decimal("100.00"),
        markup_pct=Decimal("2.5"),
        order_id=ORDER_ID,
        method_key="crypto",
        customer_id="17",
        description="Test payment",
        payload=ORDER_ID,
    )

    body = json.loads(requests[0].content)
    assert body["payment_method"] == "CRYPTO"
    assert body["currency"] == "RUB"
    assert body["amount"] == 10250
    assert "customer_id" not in body
    assert result["provider_amount"] == PROVIDER_AMOUNT
    assert result["usd_amount"] == PROVIDER_USD_AMOUNT
    assert result["fx_rate"] == PROVIDER_FX_RATE
    assert result["display_amount"] == PROVIDER_USD_AMOUNT
    assert result["display_currency"] == "USD"
    assert result["method_key"] == "crypto"


async def test_cispay_crypto_invoice_persists_usd_amount_rate_and_display(db, make_user, monkeypatch):
    await _configure(db)
    user = await make_user()
    payment = checkout.topup_payment(
        user,
        amount=Decimal("100.00"),
        provider="cispay",
        currency="RUB",
        payment_method="crypto",
    )
    db.add(payment)
    await db.flush()

    async def credentials(*_args, **_kwargs):
        return cispay.CisPayCredentials(SHOP_ID, API_KEY)

    async def create_invoice(**_kwargs):
        return {
            "transaction_id": PAYMENT_ID,
            "order_id": ORDER_ID,
            "url": CHECKOUT_URL,
            "method_key": "crypto",
            "rub_amount": Decimal("100.00"),
            "provider_amount": PROVIDER_AMOUNT,
            "display_amount": PROVIDER_USD_AMOUNT,
            "display_currency": "USD",
            "markup_percent": Decimal("2.5"),
            "usd_amount": PROVIDER_USD_AMOUNT,
            "fx_rate": PROVIDER_FX_RATE,
        }

    monkeypatch.setattr(payment_invoice.cispay_svc, "get_credentials", credentials)
    monkeypatch.setattr(payment_invoice.cispay_svc, "create_invoice", create_invoice)

    result = await payment_invoice.create_cispay_invoice(
        db,
        payment,
        user=user,
        amount_rub=Decimal("100.00"),
        method_key="crypto",
        invoice_type="topup",
        tariff_name=None,
        markup_pct=Decimal("2.5"),
    )

    await db.refresh(payment)
    assert result["display_currency"] == "USD"
    assert payment.provider_amount == PROVIDER_AMOUNT
    assert payment.usd_amount == PROVIDER_USD_AMOUNT
    assert payment.usd_rub_rate_at_payment == PROVIDER_FX_RATE
    assert payment.settles_in_rub is False
    assert payment.display_amount == PROVIDER_USD_AMOUNT
    assert payment.display_currency == "USD"


@pytest.mark.parametrize(
    "overrides",
    [
        {"source_currency": None},
        {"source_amount": 10249},
        {"fx_rate": None},
        {"fx_rate": 0},
        {"currency": "EUR"},
    ],
)
async def test_create_crypto_invoice_rejects_mismatched_source_identity(monkeypatch, overrides):
    real_client = httpx.AsyncClient

    def handler(request):
        sent = json.loads(request.content)
        response = {
            "id": PAYMENT_ID,
            "order_id": ORDER_ID,
            "amount": 114,
            "currency": "USD",
            "source_currency": "RUB",
            "source_amount": sent["amount"],
            "fx_rate": float(PROVIDER_FX_RATE),
            "status": "PENDING",
            "charged_amount": 114,
            "payment_url": CHECKOUT_URL,
        }
        response.update(overrides)
        return httpx.Response(201, json=response)

    monkeypatch.setattr(
        cispay.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    with pytest.raises(cispay.CisPayError, match="cispay_invalid_invoice"):
        await cispay.create_invoice(
            credentials=cispay.CisPayCredentials(SHOP_ID, API_KEY),
            amount_rub=Decimal("100.00"),
            markup_pct=Decimal("2.5"),
            order_id=ORDER_ID,
            method_key="crypto",
            customer_id="17",
            description="Test payment",
            payload=ORDER_ID,
        )


async def test_provider_minimum_validation_is_mapped_to_payment_error(monkeypatch):
    real_client = httpx.AsyncClient

    def handler(_request):
        return httpx.Response(
            422,
            json={
                "detail": [
                    {
                        "loc": ["body", "amount"],
                        "msg": "Input should be greater than or equal to 500",
                        "type": "greater_than_equal",
                        "ctx": {"ge": 500},
                    }
                ]
            },
        )

    monkeypatch.setattr(
        cispay.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    with pytest.raises(cispay.CisPayError, match="payment_amount_below_minimum"):
        await cispay.create_invoice(
            credentials=cispay.CisPayCredentials(SHOP_ID, API_KEY),
            amount_rub=Decimal("100.00"),
            markup_pct=Decimal("0"),
            order_id=ORDER_ID,
            method_key="crypto",
            customer_id="17",
            description="Test payment",
            payload=ORDER_ID,
        )


async def test_confirmed_minimum_rejection_notifies_error_log_and_releases_invoice(
    db, client, make_user, cabinet_auth, monkeypatch, caplog,
):
    import logging

    await _configure(db)
    user = await make_user(telegram_id=740000099)
    db.add(PaymentMethod(provider="cispay", method_key="sbp", display_name_ru="SBP", display_name_en="SBP",
                         enabled=True, scope="both", priority=0, min_amount_rub=500, markup_percent=Decimal("0")))
    await db.commit()
    real_client = httpx.AsyncClient

    def handler(_request):
        return httpx.Response(422, json={"detail": [{"loc": ["body", "amount"],
            "msg": "Input should be greater than or equal to 500", "type": "greater_than_equal", "ctx": {"ge": 500}}]})

    monkeypatch.setattr(cispay.httpx, "AsyncClient",
                        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    with caplog.at_level(logging.ERROR):
        response = await client.post("/api/me/balance/topup/cispay", headers=cabinet_auth(user),
                                     json={"amount": "1.00", "payment_method": "sbp"})
    assert response.status_code == 400 and response.json()["detail"] == "payment_amount_below_minimum"
    assert any("cisPay rejected invoice amount below the provider minimum" in record.message
               for record in caplog.records)
    payment = (await db.scalars(select(Payment).where(Payment.user_id == user.id))).one()
    assert payment.status == "failed"


@pytest.mark.parametrize("is_sandbox", [True, False])
async def test_status_requires_explicit_sandbox_boolean(monkeypatch, is_sandbox):
    async def request(*_args, **_kwargs):
        return _status_result(is_sandbox=is_sandbox)

    monkeypatch.setattr(cispay, "_request", request)
    expected = cispay.ExpectedPayment(PAYMENT_ID, ORDER_ID, PROVIDER_AMOUNT, "SBP")

    status = await cispay.get_payment_status(cispay.CisPayCredentials(SHOP_ID, API_KEY), expected)

    assert status == ("FAILED" if is_sandbox else "PAID")


@pytest.mark.parametrize("marker", [_MISSING, None, "false", 0])
async def test_status_rejects_missing_or_invalid_sandbox_marker(monkeypatch, marker):
    async def request(*_args, **_kwargs):
        return _status_result(is_sandbox=marker)

    monkeypatch.setattr(cispay, "_request", request)
    expected = cispay.ExpectedPayment(PAYMENT_ID, ORDER_ID, PROVIDER_AMOUNT, "SBP")

    with pytest.raises(cispay.CisPayError, match="cispay_invalid_provider_response"):
        await cispay.get_payment_status(cispay.CisPayCredentials(SHOP_ID, API_KEY), expected)


@pytest.mark.parametrize(
    "overrides",
    [
        {"id": "invalid-id"},
        {"order_id": "another-order"},
        {"amount": 10249},
        {"currency": "USD"},
        {"payment_method": "CARD"},
        {"status": "UNKNOWN"},
        {"method_selection_required": True},
    ],
)
async def test_status_rejects_provider_identity_amount_and_method_mismatch(monkeypatch, overrides):
    async def request(*_args, **_kwargs):
        result = _status_result(is_sandbox=False)
        result.update(overrides)
        return result

    monkeypatch.setattr(cispay, "_request", request)
    expected = cispay.ExpectedPayment(PAYMENT_ID, ORDER_ID, PROVIDER_AMOUNT, "SBP")

    with pytest.raises(cispay.CisPayError):
        await cispay.get_payment_status(cispay.CisPayCredentials(SHOP_ID, API_KEY), expected)


async def test_crypto_recovery_checks_rub_identity_and_records_provider_usd(monkeypatch):
    async def request(*_args, **_kwargs):
        return _crypto_status_result(is_sandbox=False)

    monkeypatch.setattr(cispay, "_request", request)
    expected = cispay.ExpectedPayment(PAYMENT_ID, ORDER_ID, PROVIDER_AMOUNT, "CRYPTO", None)
    credentials = cispay.CisPayCredentials(SHOP_ID, API_KEY)
    result, usd, rate = await cispay.fetch_payment_status(credentials, expected, recover_crypto=True)
    assert result == "PAID" and usd == PROVIDER_USD_AMOUNT and rate == PROVIDER_FX_RATE
    with pytest.raises(cispay.CisPayError):
        await cispay.get_payment_status(credentials, expected)


async def test_lookup_payment_by_order_requires_matching_order(monkeypatch):
    calls = []

    async def request(*_args, **kwargs):
        calls.append(kwargs["params"])
        return _crypto_status_result(is_sandbox=False)

    monkeypatch.setattr(cispay, "_request", request)
    credentials = cispay.CisPayCredentials(SHOP_ID, API_KEY)
    assert await cispay.lookup_payment_id_by_order(credentials, ORDER_ID) == PAYMENT_ID
    assert calls == [{"order_id": ORDER_ID}]
    with pytest.raises(cispay.CisPayError):
        await cispay.lookup_payment_id_by_order(credentials, "other-order")


async def test_crypto_status_uses_source_amount_and_stored_usd_identity(monkeypatch):
    async def request(*_args, **_kwargs):
        return _crypto_status_result(is_sandbox=False)

    monkeypatch.setattr(cispay, "_request", request)
    expected = cispay.ExpectedPayment(
        PAYMENT_ID, ORDER_ID, PROVIDER_AMOUNT, "CRYPTO", PROVIDER_USD_AMOUNT,
    )

    status = await cispay.get_payment_status(cispay.CisPayCredentials(SHOP_ID, API_KEY), expected)

    assert status == "PAID"


@pytest.mark.parametrize(
    "overrides",
    [
        {"source_currency": "USD"},
        {"source_amount": 10249},
        {"amount": 115},
        {"currency": "EUR"},
        {"payment_method": "CARD"},
        {"fx_rate": 0},
        {"status": "UNKNOWN"},
        {"method_selection_required": True},
    ],
)
async def test_crypto_status_rejects_identity_or_amount_mismatch(monkeypatch, overrides):
    async def request(*_args, **_kwargs):
        result = _crypto_status_result(is_sandbox=False)
        result.update(overrides)
        return result

    monkeypatch.setattr(cispay, "_request", request)
    expected = cispay.ExpectedPayment(
        PAYMENT_ID, ORDER_ID, PROVIDER_AMOUNT, "CRYPTO", PROVIDER_USD_AMOUNT,
    )

    with pytest.raises(cispay.CisPayError):
        await cispay.get_payment_status(cispay.CisPayCredentials(SHOP_ID, API_KEY), expected)


async def test_webhook_acknowledges_sandbox_without_queueing(db, client, make_user, monkeypatch):
    await _configure(db)
    user = await make_user()
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    response = await _post_webhook(client, _webhook_payload(is_sandbox=True))

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert queued == []
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "pending"
    assert payment.status_check_requested_at is None
    assert user.balance == Decimal("0")


@pytest.mark.parametrize("marker", [_MISSING, None, "false", 0])
async def test_webhook_rejects_missing_or_invalid_sandbox_marker_without_queueing(
    db, client, make_user, monkeypatch, marker,
):
    await _configure(db)
    user = await make_user()
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    response = await _post_webhook(client, _webhook_payload(is_sandbox=marker))

    assert response.status_code == 400
    assert response.json()["detail"] == "invalid_payment_webhook"
    assert queued == []
    await db.refresh(payment)
    assert payment.status_check_requested_at is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"store_id": "371d2198-f468-499e-878f-a9f855c70745"},
        {"amount": 10249},
        {"currency": "USD"},
        {"payment_method": "CARD"},
        {"status": "UNKNOWN"},
    ],
)
async def test_webhook_rejects_signed_but_mismatched_payment_without_queueing(
    db, client, make_user, monkeypatch, overrides,
):
    await _configure(db)
    user = await make_user()
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    payload = _webhook_payload(is_sandbox=False)
    payload.update(overrides)
    response = await _post_webhook(client, payload)

    assert response.status_code == 400
    assert response.json()["detail"] == "invalid_payment_webhook"
    assert queued == []
    await db.refresh(payment)
    assert payment.status_check_requested_at is None


async def test_crypto_webhook_with_source_amount_queues_check(
    db, client, make_user, monkeypatch,
):
    await _configure(db)
    user = await make_user()
    payment = await _payment(
        db, user, payment_method="crypto", usd_amount=PROVIDER_USD_AMOUNT,
    )
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    response = await _post_webhook(
        client, _crypto_webhook_payload(is_sandbox=False),
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert queued == [payment.id]
    await db.refresh(payment)
    assert payment.status_check_requested_at is not None


async def test_crypto_webhook_with_usd_amount_without_source_fields_queues_check(
    db, client, make_user, monkeypatch,
):
    await _configure(db)
    user = await make_user()
    payment = await _payment(
        db, user, payment_method="crypto", usd_amount=PROVIDER_USD_AMOUNT,
    )
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)
    payload = _crypto_webhook_payload(is_sandbox=False)
    payload.pop("source_currency")
    payload.pop("source_amount")

    response = await _post_webhook(client, payload)

    assert response.status_code == 200
    assert queued == [payment.id]


@pytest.mark.parametrize(
    "overrides",
    [
        {"source_currency": "USD"},
        {"source_amount": 10249},
        {"amount": 115},
        {"currency": "EUR"},
        {"payment_method": "CARD"},
    ],
)
async def test_crypto_webhook_rejects_mismatched_amount_or_method(
    db, client, make_user, monkeypatch, overrides,
):
    await _configure(db)
    user = await make_user()
    payment = await _payment(
        db, user, payment_method="crypto", usd_amount=PROVIDER_USD_AMOUNT,
    )
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)
    payload = _crypto_webhook_payload(is_sandbox=False)
    payload.update(overrides)

    response = await _post_webhook(client, payload)

    assert response.status_code == 400
    assert response.json()["detail"] == "invalid_payment_webhook"
    assert queued == []
    await db.refresh(payment)
    assert payment.status_check_requested_at is None


async def test_paid_status_without_sandbox_marker_cannot_credit_balance(
    db, make_user, monkeypatch,
):
    await _configure(db)
    user = await make_user()
    payment = await _payment(db, user)

    async def request(*_args, **_kwargs):
        return _status_result(is_sandbox=_MISSING)

    monkeypatch.setattr(cispay, "_request", request)

    result = await payment_checker.check_payment_by_id(payment.id, "manual_check")

    await db.refresh(payment)
    await db.refresh(user)
    assert result == "error"
    assert payment.status == "pending"
    assert payment.provider_confirmed_status is None
    assert user.balance == Decimal("0")


async def test_sandbox_paid_status_is_never_settled(db, make_user, monkeypatch):
    await _configure(db)
    user = await make_user()
    payment = await _payment(db, user)

    async def request(*_args, **_kwargs):
        return _status_result(is_sandbox=True)

    monkeypatch.setattr(cispay, "_request", request)

    result = await payment_checker.check_payment_by_id(payment.id, "manual_check")

    await db.refresh(payment)
    await db.refresh(user)
    assert result == "failed"
    assert payment.status == "failed"
    assert payment.provider_confirmed_status == "FAILED"
    assert user.balance == Decimal("0")


async def test_paid_live_status_completes_balance_payment(db, make_user, monkeypatch):
    await _configure(db)
    user = await make_user()
    payment = await _payment(db, user)

    async def request(*_args, **_kwargs):
        return _status_result(is_sandbox=False)

    monkeypatch.setattr(cispay, "_request", request)

    result = await payment_checker.check_payment_by_id(payment.id, "manual_check")

    await db.refresh(payment)
    await db.refresh(user)
    assert result == "completed"
    assert payment.status == "completed"
    assert payment.provider_confirmed_status == "PAID"
    assert user.balance == Decimal("100.00")


@pytest.mark.parametrize("surface", ["site", "bot"])
async def test_cispay_topup_ignores_legacy_admin_minimum(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch, surface,
):
    user = await make_user(telegram_id=740000001)
    db.add(
        PaymentMethod(
            provider="cispay",
            method_key="crypto",
            display_name_ru="USDT",
            display_name_en="USDT",
            enabled=True,
            scope="both",
            priority=0,
            min_amount_rub=500,
            markup_percent=Decimal("0"),
        )
    )
    await db.commit()
    await _configure(db)
    calls = []
    async def create_invoice(**kwargs):
        calls.append(kwargs["amount_rub"])
        return {"transaction_id": PAYMENT_ID, "order_id": ORDER_ID, "url": CHECKOUT_URL,
                "method_key": kwargs["method_key"], "rub_amount": Decimal("100"),
                "provider_amount": Decimal("100"), "display_amount": Decimal("100"),
                "display_currency": "RUB", "markup_percent": Decimal("0")}
    monkeypatch.setattr(payment_invoice.cispay_svc, "create_invoice", create_invoice)

    if surface == "site":
        response = await client.post(
            "/api/me/balance/topup/cispay",
            json={"amount": "100.00", "payment_method": "crypto"},
            headers=cabinet_auth(user),
        )
    else:
        response = await client.post(
            "/api/payments/cispay/topup",
            json={
                "telegram_id": user.telegram_id,
                "amount_rub": "100.00",
                "payment_method": "crypto",
            },
            headers=internal_auth,
        )

    assert response.status_code == 200, response.text
    assert calls == [Decimal("100.00")]


@pytest.mark.parametrize("legacy_method", ["mir_card", "card"])
async def test_cispay_topup_accepts_legacy_method_keys_and_stores_card_mir(
    db, client, make_user, cabinet_auth, monkeypatch, legacy_method,
):
    await _configure(db)
    user = await make_user()
    db.add(
        PaymentMethod(
            provider="cispay",
            method_key="card_mir",
            display_name_ru="CARD MIR",
            display_name_en="CARD MIR",
            enabled=True,
            scope="both",
            priority=0,
            min_amount_rub=100,
            markup_percent=Decimal("0"),
        )
    )
    await db.commit()

    sent_methods = []

    async def credentials(*_args, **_kwargs):
        return cispay.CisPayCredentials(SHOP_ID, API_KEY)

    async def create_invoice(**kwargs):
        sent_methods.append(kwargs["method_key"])
        return {
            "transaction_id": PAYMENT_ID,
            "order_id": ORDER_ID,
            "url": CHECKOUT_URL,
            "method_key": kwargs["method_key"],
            "rub_amount": Decimal("100.00"),
            "provider_amount": PROVIDER_AMOUNT,
            "display_amount": Decimal("100.00"),
            "display_currency": "RUB",
            "markup_percent": Decimal("0"),
        }

    monkeypatch.setattr(payment_invoice.cispay_svc, "get_credentials", credentials)
    monkeypatch.setattr(payment_invoice.cispay_svc, "create_invoice", create_invoice)

    response = await client.post(
        "/api/me/balance/topup/cispay",
        json={"amount": "100.00", "payment_method": legacy_method},
        headers=cabinet_auth(user),
    )

    assert response.status_code == 200
    assert sent_methods == ["card_mir"]
    assert response.json()["method_key"] == "card_mir"


async def test_paid_live_crypto_status_completes_balance_payment(db, make_user, monkeypatch):
    await _configure(db)
    user = await make_user()
    payment = await _payment(
        db, user, payment_method="crypto", usd_amount=PROVIDER_USD_AMOUNT,
    )

    async def request(*_args, **_kwargs):
        return _crypto_status_result(is_sandbox=False)

    monkeypatch.setattr(cispay, "_request", request)

    result = await payment_checker.check_payment_by_id(payment.id, "manual_check")

    await db.refresh(payment)
    await db.refresh(user)
    assert result == "completed"
    assert payment.status == "completed"
    assert payment.provider_confirmed_status == "PAID"
    assert user.balance == Decimal("100.00")


async def test_refund_webhook_is_verified_and_debits_balance_only_once(
    db, client, make_user, monkeypatch,
):
    await _configure(db)
    user = await make_user()
    user.balance = Decimal("100.00")
    payment = await _payment(db, user, status="completed")
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    response = await _post_webhook(
        client,
        _webhook_payload(status="REFUNDED", is_sandbox=False),
    )

    assert response.status_code == 200
    assert queued == [payment.id]
    await db.refresh(payment)
    assert payment.status_check_requested_at is not None

    async def request(*_args, **_kwargs):
        return _status_result(status="REFUNDED", is_sandbox=False)

    monkeypatch.setattr(cispay, "_request", request)
    result = await payment_checker.check_payment_by_id(payment.id, "webhook")

    await db.refresh(payment)
    await db.refresh(user)
    assert result == "refunded"
    assert payment.status == "refunded"
    assert payment.provider_dispute_status == "REFUNDED"
    assert payment.status_check_requested_at is None
    assert user.balance == Decimal("0")

    repeated = await payment_checker.check_payment_by_id(payment.id, "webhook")
    await db.refresh(user)
    assert repeated == "refunded"
    assert user.balance == Decimal("0")


@pytest.mark.parametrize(("method_key", "amount"), [("sbp", "9.99"), ("card_mir", "49.99")])
async def test_cispay_small_amount_reaches_provider(monkeypatch, method_key, amount):
    sent = []
    async def request(*args, **kwargs):
        body = kwargs["json"]
        sent.append(body["amount"])
        return {"id": PAYMENT_ID, "order_id": ORDER_ID, "amount": body["amount"],
                "status": "PENDING", "charged_amount": body["amount"], "payment_url": CHECKOUT_URL}
    monkeypatch.setattr(cispay, "_request", request)
    await cispay.create_invoice(
        credentials=cispay.CisPayCredentials(SHOP_ID, API_KEY), amount_rub=Decimal(amount),
        markup_pct=Decimal("0"), order_id=ORDER_ID, method_key=method_key,
        customer_id="17", description="Test payment", payload=ORDER_ID,
    )
    assert sent == [int(Decimal(amount) * 100)]


@pytest.mark.parametrize(("method_key", "amount"), [("sbp", "10.00"), ("card_mir", "50.00")])
async def test_cispay_ruble_minimum_accepts_boundary(monkeypatch, method_key, amount):
    async def request(*args, **kwargs):
        sent = kwargs["json"]
        return {"id": PAYMENT_ID, "order_id": ORDER_ID, "amount": sent["amount"],
                "status": "PENDING", "charged_amount": sent["amount"], "payment_url": CHECKOUT_URL}

    monkeypatch.setattr(cispay, "_request", request)
    invoice = await cispay.create_invoice(
        credentials=cispay.CisPayCredentials(SHOP_ID, API_KEY), amount_rub=Decimal(amount),
        markup_pct=Decimal("0"), order_id=ORDER_ID, method_key=method_key,
        customer_id="17", description="Test payment", payload=ORDER_ID,
    )
    assert invoice["provider_amount"] == Decimal(amount)


async def test_sbp_minimum_is_checked_against_provider_amount_after_markup(monkeypatch):
    async def request(*args, **kwargs):
        sent = kwargs["json"]
        assert sent["amount"] == 1000
        return {"id": PAYMENT_ID, "order_id": ORDER_ID, "amount": sent["amount"],
                "status": "PENDING", "charged_amount": sent["amount"], "payment_url": CHECKOUT_URL}

    monkeypatch.setattr(cispay, "_request", request)
    invoice = await cispay.create_invoice(
        credentials=cispay.CisPayCredentials(SHOP_ID, API_KEY), amount_rub=Decimal("8.00"),
        markup_pct=Decimal("25"), order_id=ORDER_ID, method_key="sbp",
        customer_id="17", description="Test payment", payload=ORDER_ID,
    )
    assert invoice["provider_amount"] == Decimal("10.00")
