import json
from datetime import datetime, timezone
from decimal import Decimal

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import settings
from app.models import (
    AdminPaymentSettings,
    ApplicationSecret,
    ExchangeRate,
    Payment,
    PaymentMethod,
    PaymentProviderSettings,
    Plan,
    PlanPeriod,
)
from app.services import exchange_rate, pay2328, payment_checker, payment_invoice
from app.services.health import health
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import set_secret
from app.services.user import checkout

PROJECT_UUID = "d27a6b44-50a8-4e27-a908-d7e9d16e68e1"
API_KEY = "2328-invoice-api-key-test"
PROVIDER_UUID = "b6f6a9fb-09f4-4fb9-a897-1d2ffed50a01"
INVOICE_URL = f"https://2328.io/pay/{PROVIDER_UUID}"
EXPIRES_AT_TEXT = "2026-10-22T12:30:00Z"
EXPIRES_AT = datetime(2026, 10, 22, 12, 30, tzinfo=timezone.utc)
WEBHOOK_BASE_URL = "https://hooks.payments.test/root"
WEBHOOK_PATH = "/api/checkout/2328"


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    async def no_maintenance(*args, **kwargs):
        return False

    async def no_membership_refresh(db, user):
        return None

    async def no_notification(*args, **kwargs):
        return None

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", no_maintenance)
    monkeypatch.setattr(health, "remnawave_online", True)
    monkeypatch.setattr(settings, "payment_recreate_cooldown_seconds", 0)
    monkeypatch.setattr(checkout, "refresh_membership_for_pricing", no_membership_refresh)
    monkeypatch.setattr(payment_checker.notify, "_send", no_notification)
    monkeypatch.setattr(pay2328, "RETRY_DELAYS_SECONDS", (0.0, 0.0))


def _mock_http(monkeypatch, handler):
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        pay2328.httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(transport=httpx.MockTransport(handler), **kwargs),
    )


async def _configure_provider(
    db,
    *,
    enabled=True,
    project_uuid=PROJECT_UUID,
    api_key=API_KEY,
    description_topup_en="Top-up for @{telegram_username} / user {db_number}",
    balance_topup_max_amount=1_000_000,
    webhook_base_url=WEBHOOK_BASE_URL,
    webhook_path=WEBHOOK_PATH,
):
    db.add(
        PaymentProviderSettings(
            provider="2328pay",
            enabled=enabled,
            webhook_path=webhook_path,
            payment_timeout_minutes=45,
            description_topup_ru="Пополнение баланса аккаунта {db_number}",
            description_topup_en=description_topup_en,
        )
    )
    db.add(
        AdminPaymentSettings(
            id=1,
            webhook_base_url=webhook_base_url,
            balance_topup_max_amount=balance_topup_max_amount,
        )
    )
    if project_uuid is not None:
        await set_secret(db, "2328pay_merchant_id", SecretCategory.PAYMENTS, project_uuid)
    if api_key is not None:
        await set_secret(db, "2328pay_api_key", SecretCategory.PAYMENTS, api_key)
    await db.commit()


def _new_balance_payment(user, amount=Decimal("100.00")) -> Payment:
    return Payment(
        user_id=user.id,
        amount=amount,
        provider="2328pay",
        currency="RUB",
        status="pending",
        payment_type="balance",
        payment_method="crypto",
        settles_in_rub=False,
    )


def _invoice_result(request, *, provider_status="pending") -> dict:
    body = json.loads(request.content)
    return {
        "uuid": PROVIDER_UUID,
        "order_id": body["order_id"],
        "amount": body["amount"],
        "currency": "RUB",
        "url": INVOICE_URL,
        "expires_at": EXPIRES_AT_TEXT,
        "payer_currency": None,
        "payer_amount": None,
        "payment_status": provider_status,
        "payment_amount": None,
    }


def _api_response(result, *, status_code=200, state=0):
    return httpx.Response(status_code, json={"state": state, "result": result})


async def _payments(db) -> list[Payment]:
    return list((await db.scalars(select(Payment))).all())


@pytest.mark.parametrize("field,value", [("order_id", "wrong"), ("amount", "104.00"),
                                         ("currency", "USD"), ("payment_status", "unknown")])
async def test_lookup_by_order_rejects_mismatched_invoice(monkeypatch, field, value):
    result = {"uuid": PROVIDER_UUID, "order_id": "ttx_ref", "amount": "105.00",
              "currency": "RUB", "payment_status": "pending"}
    result[field] = value
    async def request(*_args, **_kwargs):
        return result
    monkeypatch.setattr(pay2328, "_request", request)
    with pytest.raises(pay2328.Pay2328Error):
        await pay2328.lookup_payment_by_order(object(), "ttx_ref", Decimal("105"))


async def test_2328pay_without_cached_cbr_rate_remains_non_rub_settlement(db):
    assert await db.get(ExchangeRate, 1) is None

    fields = await exchange_rate.compute_payment_usd_fields(
        db,
        "2328pay",
        Decimal("100.00"),
    )

    assert fields == {
        "settles_in_rub": False,
        "usd_amount": None,
        "usd_rub_rate_at_payment": None,
    }


async def test_create_2328pay_invoice_persists_provider_fields_and_uses_database_callback_and_language(
    db, make_user, monkeypatch,
):
    await _configure_provider(db)
    user = await make_user(telegram_id=500232811, username="invoicebuyer", language_code="en-US")
    requests = []

    def handler(request):
        requests.append(request)
        return _api_response(_invoice_result(request))

    _mock_http(monkeypatch, handler)
    monkeypatch.setattr(pay2328, "generate_qr_png_b64", lambda url: f"qr:{url}")
    payment = _new_balance_payment(user)

    result = await payment_invoice.create_2328pay_invoice(
        db,
        payment,
        user=user,
        amount_rub=Decimal("100.00"),
        invoice_type="topup",
        markup_pct=Decimal("2.50"),
    )

    assert len(requests) == 1
    request = requests[0]
    request_body = json.loads(request.content)
    assert request.url.path == "/api/v1/payment"
    assert request.headers["project"] == PROJECT_UUID
    assert len(request.headers["sign"]) == 64
    assert request_body["amount"] == "102.50"
    assert request_body["currency"] == "RUB"
    assert request_body["to_currency"] == "USDT"
    assert "network" not in request_body
    assert request_body["order_id"] == payment.provider_order_id
    assert request_body["order_id"].startswith("ttx_")
    assert request_body["description"] == f"Top-up for @invoicebuyer / user {user.id}"
    assert request_body["url_callback"] == WEBHOOK_BASE_URL + WEBHOOK_PATH
    assert request_body["price_markup"] == "0"
    assert request_body["ttl_seconds"] == 45 * 60

    stored = await db.scalar(select(Payment).where(Payment.id == payment.id))
    assert stored is not None
    assert stored.amount == Decimal("100.00")
    assert stored.provider_amount == Decimal("102.50")
    assert stored.provider_order_id == request_body["order_id"]
    assert stored.external_id == PROVIDER_UUID
    assert stored.provider_expires_at == EXPIRES_AT
    assert stored.payment_url == INVOICE_URL
    assert stored.display_amount is None
    assert stored.display_currency is None
    assert result["markup_percent"] == Decimal("2.50")
    assert result["rub_amount"] == Decimal("100.00")
    assert result["provider_amount"] == Decimal("102.50")
    assert result["display_amount"] is None
    assert result["display_currency"] is None
    assert result["qr_data"] == f"qr:{INVOICE_URL}"


@pytest.mark.parametrize(
    ("scenario", "expected_detail"),
    [
        ("missing_api_key", "2328pay_not_configured"),
        ("invalid_project_uuid", "2328pay_not_configured"),
        ("corrupt_api_key_ciphertext", "2328pay_configuration_error"),
    ],
)
async def test_create_2328pay_invoice_rejects_unconfigured_or_corrupt_credentials_without_history(
    db, make_user, monkeypatch, scenario, expected_detail,
):
    if scenario == "missing_api_key":
        await _configure_provider(db, api_key=None)
    elif scenario == "invalid_project_uuid":
        await _configure_provider(db, project_uuid="not-a-project-uuid")
    else:
        await _configure_provider(db)
        row = await db.get(ApplicationSecret, "2328pay_api_key")
        row.ciphertext = "v2:payments:1:not-base64!"
        await db.commit()
    user = await make_user(telegram_id=500232812)
    requests = []
    _mock_http(monkeypatch, lambda request: (requests.append(request), _api_response({}))[1])

    with pytest.raises(HTTPException) as exc:
        await payment_invoice.create_2328pay_invoice(
            db,
            _new_balance_payment(user),
            user=user,
            amount_rub=Decimal("100.00"),
            invoice_type="topup",
            markup_pct=Decimal("2.50"),
        )

    assert exc.value.status_code == 503
    assert exc.value.detail == expected_detail
    assert requests == []
    assert await _payments(db) == []


async def test_create_2328pay_invoice_provider_error_retains_uncertain_reservation(db, make_user, monkeypatch):
    await _configure_provider(db)
    user = await make_user(telegram_id=500232813)
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(502, json={"message": "provider unavailable"})

    _mock_http(monkeypatch, handler)

    with pytest.raises(HTTPException) as exc:
        await payment_invoice.create_2328pay_invoice(
            db,
            _new_balance_payment(user),
            user=user,
            amount_rub=Decimal("100.00"),
            invoice_type="topup",
            markup_pct=Decimal("2.50"),
        )

    assert exc.value.status_code == 502
    assert exc.value.detail == "payment_provider_error"
    assert exc.value.provider_detail == "http=502 message=provider unavailable"
    assert len(requests) == len(pay2328.RETRY_DELAYS_SECONDS) + 1
    payments = await _payments(db)
    assert len(payments) == 1 and payments[0].status == "creating"
    assert payments[0].provider_order_id and payments[0].external_id is None


async def test_create_2328pay_invoice_recovers_after_one_transient_provider_failure(db, make_user, monkeypatch):
    await _configure_provider(db)
    user = await make_user(telegram_id=500232815)
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(502, text="Bad Gateway")
        return _api_response(_invoice_result(request))

    _mock_http(monkeypatch, handler)
    monkeypatch.setattr(pay2328, "generate_qr_png_b64", lambda url: f"qr:{url}")
    payment = _new_balance_payment(user)

    result = await payment_invoice.create_2328pay_invoice(
        db,
        payment,
        user=user,
        amount_rub=Decimal("100.00"),
        invoice_type="topup",
        markup_pct=Decimal("2.50"),
    )

    assert len(requests) == 2
    assert result["payment_uuid"] == PROVIDER_UUID
    payments = await _payments(db)
    assert len(payments) == 1
    assert payments[0].external_id == PROVIDER_UUID
    assert payments[0].provider_order_id == json.loads(requests[0].content)["order_id"]


async def test_create_2328pay_invoice_disabled_provider_refuses_before_http(db, make_user, monkeypatch):
    await _configure_provider(db, enabled=False)
    user = await make_user(telegram_id=500232814)
    requests = []
    _mock_http(monkeypatch, lambda request: (requests.append(request), _api_response({}))[1])

    with pytest.raises(HTTPException) as exc:
        await payment_invoice.create_2328pay_invoice(
            db,
            _new_balance_payment(user),
            user=user,
            amount_rub=Decimal("100.00"),
            invoice_type="topup",
            markup_pct=Decimal("2.50"),
        )

    assert exc.value.status_code == 503
    assert exc.value.detail == "payment_provider_disabled"
    assert requests == []
    assert await _payments(db) == []


async def test_create_2328pay_invoice_rejects_overlong_rendered_description_before_http(
    db, make_user, monkeypatch,
):
    await _configure_provider(db, description_topup_en="x" * 501)
    user = await make_user(telegram_id=500232815, language_code="en")
    requests = []
    _mock_http(monkeypatch, lambda request: (requests.append(request), _api_response({}))[1])

    with pytest.raises(HTTPException) as exc:
        await payment_invoice.create_2328pay_invoice(
            db,
            _new_balance_payment(user),
            user=user,
            amount_rub=Decimal("100.00"),
            invoice_type="topup",
            markup_pct=Decimal("2.50"),
        )

    assert exc.value.status_code == 503
    assert exc.value.detail == "2328pay_configuration_error"
    assert requests == []
    assert await _payments(db) == []


async def _shortfall_fixture(db, make_user, *, balance_topup_max_amount=1_000_000):
    await _configure_provider(db, balance_topup_max_amount=balance_topup_max_amount)
    method = PaymentMethod(
        provider="2328pay",
        method_key="crypto",
        display_name_ru="Криптовалюта (2328 Pay)",
        display_name_en="Crypto (2328 Pay)",
        enabled=True,
        scope="site",
        priority=1,
        min_amount_rub=300,
        markup_percent=Decimal("5.00"),
    )
    plan = Plan(
        name="2328pay-shortfall",
        short_name="2328pay-shortfall",
        price=Decimal("300.00"),
        duration_days=30,
        plan_type="periodic",
        name_ru="Тариф",
        name_en="Plan",
        device_limit_default=3,
        device_limit_max=6,
        device_addon_price_per_30_days=Decimal("50.00"),
        is_active=True,
    )
    db.add_all([method, plan])
    await db.flush()
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal("300.00"))
    db.add(period)
    user = await make_user(
        telegram_id=500232816,
        username="shortfallbuyer",
        language_code="en",
        balance=Decimal("40.00"),
    )
    user.active_discount_percent = 20
    user.active_discount_plan_id = plan.id
    user.active_discount_promo_code = "PROMO20"
    await db.commit()
    return method, plan, period, user


async def test_2328pay_shortfall_persists_purchase_snapshot_and_cancel_does_not_buy(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    method, plan, period, user = await _shortfall_fixture(db, make_user)
    requests = []

    def handler(request):
        requests.append(request)
        request_body = json.loads(request.content)
        if request.url.path == "/api/v1/payment":
            return _api_response(_invoice_result(request))
        assert request.url.path == "/api/v1/payment/info"
        return _api_response(
            {
                "uuid": request_body["uuid"],
                "order_id": request_body["order_id"],
                "amount": "262.61",
                "currency": "RUB",
                "payment_status": "cancel",
            }
        )

    _mock_http(monkeypatch, handler)
    monkeypatch.setattr(pay2328, "generate_qr_png_b64", lambda url: f"qr:{url}")
    monkeypatch.setattr(
        payment_checker,
        "AsyncSessionFactory",
        async_sessionmaker(db.bind, expire_on_commit=False),
    )

    response = await client.post(
        "/api/me/subscription/purchase/topup-shortfall",
        json={
            "plan_id": plan.id,
            "period_id": period.id,
            "payment_method": "crypto",
            "payment_provider": "2328pay",
            "device_addon_quantity": 1,
        },
        headers=cabinet_auth(user),
    )

    assert response.status_code == 200, response.text
    response_body = response.json()
    assert response_body["provider"] == "2328pay"
    assert response_body["method_key"] == "crypto"
    assert response_body["payment_uuid"]
    assert response_body["payment_url"] == INVOICE_URL
    assert response_body["display_amount"] is None
    assert response_body["display_currency"] is None
    assert Decimal(str(response_body["shortfall_rub"])) == Decimal("250.10")
    assert Decimal(str(response_body["topup_amount_rub"])) == Decimal("250.10")
    assert Decimal(str(response_body["rub_amount"])) == Decimal("250.10")
    assert Decimal(str(response_body["markup_percent"])) == Decimal("5.00")

    payment = await db.scalar(select(Payment).where(Payment.uuid == response_body["payment_uuid"]))
    assert payment is not None
    assert payment.provider == "2328pay"
    assert payment.payment_type == "balance"
    assert payment.payment_method == "crypto"
    assert payment.status == "pending"
    assert payment.amount == Decimal("250.10")
    assert payment.provider_amount == Decimal("262.61")
    assert payment.external_id == PROVIDER_UUID
    assert payment.provider_order_id == json.loads(requests[0].content)["order_id"]
    assert payment.provider_expires_at == EXPIRES_AT
    assert payment.pending_purchase_plan_id == plan.id
    assert payment.pending_purchase_period_id == period.id
    assert payment.pending_purchase_promo_code == "PROMO20"
    assert payment.pending_purchase_device_addon_quantity == 1
    assert payment.pending_purchase_consumed_at is None
    assert method.min_amount_rub == 300

    invoice_body = json.loads(requests[0].content)
    assert invoice_body["amount"] == "262.61"
    assert invoice_body["description"] == f"Top-up for @shortfallbuyer / user {user.id}"
    assert invoice_body["url_callback"] == WEBHOOK_BASE_URL + WEBHOOK_PATH

    await db.refresh(user)
    assert user.balance == Decimal("40.00")
    assert user.subscription_expires_at is None
    await db.commit()

    result = await payment_checker.check_payment_by_id(payment.id, "manual_check")

    assert result == "pending"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "pending"
    assert payment.provider_confirmed_status is None
    assert payment.provider_dispute_status == "cancel"
    assert payment.pending_purchase_consumed_at is None
    assert user.balance == Decimal("40.00")
    assert user.subscription_expires_at is None
    assert user.current_plan_name is None
    assert len(await _payments(db)) == 1
    assert requests[1].url.path == "/api/v1/payment/info"


async def test_2328pay_shortfall_above_maximum_refuses_before_invoice_and_history(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    _, plan, period, user = await _shortfall_fixture(db, make_user, balance_topup_max_amount=249)
    requests = []
    _mock_http(monkeypatch, lambda request: (requests.append(request), _api_response({}))[1])

    response = await client.post(
        "/api/me/subscription/purchase/topup-shortfall",
        json={
            "plan_id": plan.id,
            "period_id": period.id,
            "payment_method": "crypto",
            "payment_provider": "2328pay",
            "device_addon_quantity": 1,
        },
        headers=cabinet_auth(user),
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "payment_amount_above_maximum"
    assert requests == []
    assert await _payments(db) == []
    await db.refresh(user)
    assert user.balance == Decimal("40.00")
