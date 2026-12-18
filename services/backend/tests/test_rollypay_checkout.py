from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.api.v1 import me_rollypay, payments_rollypay
from app.config import settings
from app.models import Payment, PaymentMethod, Plan, PlanPeriod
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

    async def require_method(db, method_key, *, scope):
        return SimpleNamespace(
            scope=scope,
            markup_percent=Decimal("2.50"),
            min_amount_rub=Decimal("10.00"),
        )

    async def create_invoice(
        db, payment, *, user, amount_rub, method_key, invoice_type, markup_pct
    ):
        provider_uuid = f"pay_{uuid4().hex}"
        provider_order_id = f"ttx_{uuid4().hex}"
        expires_at = datetime.now(timezone.utc).replace(microsecond=0)
        provider_amount = (
            Decimal(str(amount_rub)) * (Decimal(1) + markup_pct / Decimal(100))
        ).quantize(Decimal("0.01"))
        payment.external_id = provider_uuid
        payment.payment_url = "https://pay.rollypay.io/pay/" + provider_uuid
        payment.provider_amount = provider_amount
        payment.provider_order_id = provider_order_id
        payment.display_amount = provider_amount
        payment.display_currency = "RUB"
        payment.provider_expires_at = expires_at
        db.add(payment)
        await db.commit()
        return {
            "transaction_id": provider_uuid,
            "order_id": provider_order_id,
            "url": payment.payment_url,
            "method_key": method_key,
            "rub_amount": Decimal(str(amount_rub)),
            "provider_amount": provider_amount,
            "display_amount": provider_amount,
            "display_currency": "RUB",
            "markup_percent": markup_pct,
            "expires_at": expires_at,
        }

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", no_maintenance)
    monkeypatch.setattr(health, "remnawave_online", True)
    monkeypatch.setattr(settings, "payment_recreate_cooldown_seconds", 0)
    monkeypatch.setattr(checkout, "require_rollypay_method", require_method)
    monkeypatch.setattr(checkout, "require_topup_within_maximum", no_topup_maximum)
    monkeypatch.setattr(checkout, "refresh_membership_for_pricing", lambda *args, **kwargs: _none())
    monkeypatch.setattr(me_rollypay, "require_provider_enabled", provider_enabled)
    monkeypatch.setattr(payments_rollypay, "require_provider_enabled", provider_enabled)
    monkeypatch.setattr(me_rollypay, "check_payment_cooldown", no_cooldown)
    monkeypatch.setattr(payments_rollypay, "check_payment_cooldown", no_cooldown)
    monkeypatch.setattr(payment_invoice, "create_rollypay_invoice", create_invoice)


async def _none():
    return None


async def _plan_with_period(db, *, price=Decimal("100.00")):
    plan = Plan(
        name="rollypay-plan",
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


async def test_cabinet_subscription_creates_rollypay_payment_with_selected_method(
    db, client, make_user, cabinet_auth,
):
    user = await make_user(telegram_id=500400001)
    plan, period = await _plan_with_period(db)

    response = await client.post(
        "/api/me/subscription/purchase/rollypay",
        json={
            "plan_id": plan.id,
            "period_id": period.id,
            "payment_method": "card_mir",
            "device_addon_quantity": 1,
        },
        headers=cabinet_auth(user),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    payment = await db.scalar(select(Payment).where(Payment.user_id == user.id))
    assert payment is not None
    assert payment.provider == "rollypay"
    assert payment.payment_type == "subscription"
    assert payment.payment_method == "card_mir"
    assert payment.amount == Decimal("110.20")
    assert payment.provider_amount == Decimal("112.96")
    assert payment.device_addon_quantity == 1
    assert body["method_key"] == "card_mir"
    assert body["payment_uuid"] == str(payment.uuid)
    assert body["transaction_id"] == payment.external_id
    assert body["rub_amount"] == "110.20"
    assert body["display_amount"] == "112.96"
    assert body["display_currency"] == "RUB"


async def test_cabinet_subscription_accepts_legacy_card_alias(
    db, client, make_user, cabinet_auth,
):
    user = await make_user(telegram_id=500400002)
    plan, period = await _plan_with_period(db)

    response = await client.post(
        "/api/me/subscription/purchase/rollypay",
        json={
            "plan_id": plan.id,
            "period_id": period.id,
            "payment_method": "card",
        },
        headers=cabinet_auth(user),
    )

    assert response.status_code == 200, response.text
    payment = await db.scalar(select(Payment).where(Payment.user_id == user.id))
    assert payment.payment_method == "card_mir"
    assert response.json()["method_key"] == "card_mir"


@pytest.mark.parametrize(
    ("surface", "path", "amount_field"),
    [
        ("site", "/api/me/balance/topup/rollypay", "amount"),
        ("bot", "/api/payments/rollypay/topup", "amount_rub"),
    ],
)
async def test_topup_uses_selected_method_and_rub_account_amount(
    db, client, make_user, cabinet_auth, internal_auth, surface, path, amount_field,
):
    user = await make_user(telegram_id=500400003)
    body = {amount_field: "100.00", "payment_method": "crypto"}
    headers = cabinet_auth(user) if surface == "site" else internal_auth
    if surface == "bot":
        body["telegram_id"] = user.telegram_id

    response = await client.post(path, json=body, headers=headers)

    assert response.status_code == 200, response.text
    payment = await db.scalar(select(Payment).where(Payment.user_id == user.id))
    assert payment is not None
    assert payment.provider == "rollypay"
    assert payment.payment_type == "balance"
    assert payment.payment_method == "crypto"
    assert payment.currency == "RUB"
    assert payment.amount == Decimal("100.00")
    assert response.json()["method_key"] == "crypto"


async def test_bot_subscription_allows_omitted_period(db, client, make_user, internal_auth):
    user = await make_user(telegram_id=500400004)
    plan, _ = await _plan_with_period(db)

    response = await client.post(
        "/api/payments/rollypay/create",
        json={
            "telegram_id": user.telegram_id,
            "plan_id": plan.id,
            "payment_method": "sbp",
        },
        headers=internal_auth,
    )

    assert response.status_code == 200, response.text
    payment = await db.scalar(select(Payment).where(Payment.user_id == user.id))
    assert payment is not None
    assert payment.provider == "rollypay"
    assert payment.payment_type == "subscription"
    assert payment.payment_method == "sbp"
    assert payment.plan_period_id is None


@pytest.mark.parametrize("amount", ["0", "-1", "NaN", "1.001", "12345678901.00"])
async def test_invalid_topup_amount_is_rejected(client, make_user, cabinet_auth, amount):
    user = await make_user(telegram_id=500400005)
    response = await client.post(
        "/api/me/balance/topup/rollypay",
        json={"amount": amount, "payment_method": "sbp"},
        headers=cabinet_auth(user),
    )
    assert response.status_code == 422


async def test_shortfall_creates_rollypay_topup_and_keeps_purchase_snapshot(
    db, client, make_user, cabinet_auth,
):
    plan, period = await _plan_with_period(db)
    method = PaymentMethod(
        provider="rollypay",
        method_key="sbp",
        display_name_ru="SBP",
        display_name_en="SBP",
        enabled=True,
        scope="both",
        priority=0,
        min_amount_rub=10,
        markup_percent=Decimal("2.50"),
    )
    db.add(method)
    user = await make_user(telegram_id=500400008, balance=Decimal("40.00"))
    await db.commit()

    response = await client.post(
        "/api/me/subscription/purchase/topup-shortfall",
        json={
            "plan_id": plan.id,
            "period_id": period.id,
            "payment_method": "sbp",
            "payment_provider": "rollypay",
        },
        headers=cabinet_auth(user),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider"] == "rollypay"
    assert body["method_key"] == "sbp"
    assert body["payment_url"].startswith("https://pay.rollypay.io/")
    assert Decimal(str(body["shortfall_rub"])) == Decimal("60.00")
    assert Decimal(str(body["topup_amount_rub"])) == Decimal("60.00")

    payment = await db.scalar(select(Payment).where(Payment.uuid == body["payment_uuid"]))
    assert payment is not None
    assert payment.provider == "rollypay"
    assert payment.payment_type == "balance"
    assert payment.payment_method == "sbp"
    assert payment.amount == Decimal("60.00")
    assert payment.pending_purchase_plan_id == plan.id
    assert payment.pending_purchase_period_id == period.id


async def test_checkout_endpoints_require_authentication(client, make_user):
    user = await make_user(telegram_id=500400009)
    cabinet = await client.post(
        "/api/me/balance/topup/rollypay",
        json={"amount": "100.00", "payment_method": "sbp"},
    )
    bot = await client.post(
        "/api/payments/rollypay/topup",
        json={"telegram_id": user.telegram_id, "amount_rub": "100.00", "payment_method": "sbp"},
    )
    assert cabinet.status_code == 401
    assert bot.status_code == 403
