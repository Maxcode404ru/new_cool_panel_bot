import base64
import hashlib
import hmac
import json
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models import Payment, PaymentProviderSettings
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


async def test_aml_lock_is_failed_and_never_credits(db, make_user, monkeypatch):
    await _configured(db)
    user = await make_user()
    payment = await _payment(db, user)
    _install_provider_status(monkeypatch, db, "aml_lock")

    result = await payment_checker.check_payment_by_id(payment.id, "manual_check")

    await db.refresh(payment)
    await db.refresh(user)
    assert result == "failed"
    assert payment.status == "failed"
    assert payment.provider_confirmed_status == "aml_lock"
    assert user.balance == Decimal("0")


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
