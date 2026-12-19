from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.api.v1 import me_2328pay, payments_2328pay
from app.config import settings
from app.models import Payment, Plan, PlanPeriod
from app.services import payment_invoice
from app.services.health import health
from app.services.user import checkout


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    async def no_maintenance(*args, **kwargs):
        return False

    async def provider_enabled(*args, **kwargs):
        return None

    async def no_cooldown(*args, **kwargs):
        return None

    async def no_topup_maximum(*args, **kwargs):
        return None

    async def usd_fields(*args, **kwargs):
        return {
            "settles_in_rub": False,
            "usd_amount": Decimal("1.00"),
            "usd_rub_rate_at_payment": Decimal("100.0000"),
        }

    async def require_method(db, *, scope):
        return SimpleNamespace(
            scope=scope,
            markup_percent=Decimal("2.50"),
            min_amount_rub=Decimal("10.00"),
        )

    async def create_invoice(db, payment, *, user, amount_rub, invoice_type, markup_pct):
        provider_uuid = str(uuid4())
        provider_order_id = f"ttx_{uuid4().hex}"
        expires_at = datetime.now(timezone.utc)
        provider_amount = (
            amount_rub * (Decimal(1) + markup_pct / Decimal(100))
        ).quantize(Decimal("0.01"))
        payment.external_id = provider_uuid
        payment.payment_url = "https://2328.io/pay/" + provider_uuid
        payment.provider_amount = provider_amount
        payment.provider_order_id = provider_order_id
        payment.display_amount = Decimal("1.025")
        payment.display_currency = "USDT"
        payment.provider_expires_at = expires_at
        db.add(payment)
        await db.commit()
        return {
            "payment_uuid": provider_uuid,
            "url": payment.payment_url,
            "qr_data": None,
            "method_key": "crypto",
            "rub_amount": amount_rub,
            "display_amount": payment.display_amount,
            "display_currency": payment.display_currency,
            "markup_percent": markup_pct,
            "provider_amount": payment.provider_amount,
            "provider_order_id": provider_order_id,
            "expires_at": expires_at,
        }

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", no_maintenance)
    monkeypatch.setattr(health, "remnawave_online", True)
    monkeypatch.setattr(settings, "payment_recreate_cooldown_seconds", 0)
    monkeypatch.setattr(checkout, "require_2328pay_method", require_method, raising=False)
    monkeypatch.setattr(checkout, "require_topup_within_maximum", no_topup_maximum)
    monkeypatch.setattr(checkout, "refresh_membership_for_pricing", lambda *args, **kwargs: _none())
    monkeypatch.setattr(me_2328pay, "require_provider_enabled", provider_enabled)
    monkeypatch.setattr(payments_2328pay, "require_provider_enabled", provider_enabled)
    monkeypatch.setattr(me_2328pay, "check_payment_cooldown", no_cooldown)
    monkeypatch.setattr(payments_2328pay, "check_payment_cooldown", no_cooldown)
    monkeypatch.setattr(me_2328pay, "compute_payment_usd_fields", usd_fields)
    monkeypatch.setattr(payments_2328pay, "compute_payment_usd_fields", usd_fields)
    monkeypatch.setattr(payment_invoice, "create_2328pay_invoice", create_invoice, raising=False)


async def _none():
    return None


async def _plan_with_period(db, *, price=Decimal("100.00")):
    plan = Plan(
        name="2328pay-plan",
        name_ru="Тариф",
        name_en="Plan",
        price=price,
        duration_days=30,
        plan_type="periodic",
        device_limit_default=3,
        device_limit_max=10,
        device_addon_price_per_30_days=Decimal("10.00"),
        is_active=True,
    )
    db.add(plan)
    await db.flush()
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=price)
    db.add(period)
    await db.commit()
    return plan, period


async def test_cabinet_subscription_creates_crypto_payment_and_returns_provider_uuid(
    db, client, make_user, cabinet_auth,
):
    user = await make_user(telegram_id=500232801)
    plan, period = await _plan_with_period(db)

    response = await client.post(
        "/api/me/subscription/purchase/2328pay",
        json={
            "plan_id": plan.id,
            "period_id": period.id,
            "device_addon_quantity": 1,
        },
        headers=cabinet_auth(user),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    payment = await db.scalar(select(Payment).where(Payment.user_id == user.id))
    assert payment is not None
    assert payment.provider == "2328pay"
    assert payment.payment_type == "subscription"
    assert payment.payment_method == "crypto"
    assert payment.amount == Decimal("110.20")
    assert payment.device_addon_quantity == 1
    assert payment.settles_in_rub is False
    assert body["provider"] == "2328pay"
    assert body["method_key"] == "crypto"
    assert body["payment_uuid"] == str(payment.uuid)
    assert body["provider_uuid"] == payment.external_id
    assert body["payment_url"] == payment.payment_url
    assert body["rub_amount"] == "110.20"
    assert body["display_currency"] == "USDT"


@pytest.mark.parametrize(
    ("surface", "path", "amount_field"),
    [
        ("site", "/api/me/balance/topup/2328pay", "amount"),
        ("bot", "/api/payments/2328pay/topup", "amount_rub"),
    ],
)
async def test_topup_uses_fixed_crypto_method_and_rub_account_amount(
    db, client, make_user, cabinet_auth, internal_auth, surface, path, amount_field,
):
    user = await make_user(telegram_id=500232802)
    body = {amount_field: "100.00"}
    headers = cabinet_auth(user) if surface == "site" else internal_auth
    if surface == "bot":
        body["telegram_id"] = user.telegram_id

    response = await client.post(path, json=body, headers=headers)

    assert response.status_code == 200, response.text
    payment = await db.scalar(select(Payment).where(Payment.user_id == user.id))
    assert payment is not None
    assert payment.provider == "2328pay"
    assert payment.payment_type == "balance"
    assert payment.payment_method == "crypto"
    assert payment.currency == "RUB"
    assert payment.amount == Decimal("100.00")
    assert payment.settles_in_rub is False
    assert response.json()["rub_amount"] == "100.00"


async def test_bot_subscription_allows_omitted_period(
    db, client, make_user, internal_auth,
):
    user = await make_user(telegram_id=500232803)
    plan, _ = await _plan_with_period(db)

    response = await client.post(
        "/api/payments/2328pay/create",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id},
        headers=internal_auth,
    )

    assert response.status_code == 200, response.text
    payment = await db.scalar(select(Payment).where(Payment.user_id == user.id))
    assert payment is not None
    assert payment.provider == "2328pay"
    assert payment.payment_type == "subscription"
    assert payment.payment_method == "crypto"
    assert payment.plan_period_id is None


@pytest.mark.parametrize("amount", ["0", "-1", "NaN", "1.001", "12345678901.00"])
async def test_invalid_topup_amount_is_rejected(client, make_user, cabinet_auth, amount):
    user = await make_user(telegram_id=500232804)
    response = await client.post(
        "/api/me/balance/topup/2328pay",
        json={"amount": amount},
        headers=cabinet_auth(user),
    )
    assert response.status_code == 422


async def test_payment_check_enforces_provider_ownership_and_internal_auth(
    db, client, make_user, internal_auth, monkeypatch,
):
    owner = await make_user(telegram_id=500232805)
    other = await make_user(telegram_id=500232806)
    payment = Payment(
        user_id=owner.id,
        amount=Decimal("100.00"),
        provider="2328pay",
        currency="RUB",
        status="pending",
        payment_type="balance",
        payment_method="crypto",
    )
    db.add(payment)
    await db.commit()

    @dataclass(frozen=True)
    class Checked:
        status: str
        payment_type: str
        retry_after: int | None = None

    async def checked_status(db, payment):
        return Checked("completed", "balance")

    monkeypatch.setattr(payment_invoice, "check_payment_status", checked_status)
    wrong_owner = await client.post(
        f"/api/payments/2328pay/check/{payment.id}",
        params={"telegram_id": other.telegram_id},
        headers=internal_auth,
    )
    assert wrong_owner.status_code == 404

    response = await client.post(
        f"/api/payments/2328pay/check/{payment.id}",
        params={"telegram_id": owner.telegram_id},
        headers=internal_auth,
    )
    assert response.status_code == 200
    assert response.json() == {
        "status": "completed",
        "payment_type": "balance",
        "retry_after": None,
        "reason": None,
    }


async def test_checkout_routes_require_surface_auth(client):
    assert (
        await client.post(
            "/api/me/balance/topup/2328pay", json={"amount": "100.00"}
        )
    ).status_code == 401
    assert (
        await client.post(
            "/api/payments/2328pay/topup",
            json={"telegram_id": 1, "amount_rub": "100.00"},
        )
    ).status_code == 403
