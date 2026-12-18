from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import settings
from app.models import ExternalLogin, Payment, PaymentProviderSettings, Plan, PlanPeriod
from app.services import cispay, payment_checker
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import set_secret
from app.services.user.identity import fallback_identity_email
from app.services.user.provisioning import prepare_remnawave_push

SHOP_ID = "b78d330b-7ad9-42c7-b3c4-b002682dca73"
API_KEY = "cis_sec_test_key"
PAYMENT_ID = "a3e30212-f4d8-4f96-a97c-b42efef33719"
ORDER_ID = "ttx-cispay-order"
PROVIDER_AMOUNT = Decimal("102.50")

EXPIRE_AT = datetime.now(timezone.utc) + timedelta(days=30)


@pytest.fixture(autouse=True)
def _isolate_payment_followups(monkeypatch, db):
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", factory)

    async def _quiet(*_args, **_kwargs):
        return None

    monkeypatch.setattr(payment_checker.notify, "_send", _quiet)


@pytest.fixture
def public_https_origin(monkeypatch):
    monkeypatch.setattr(settings, "allowed_origins", "https://vpn.twentur.com")


# ─── Fallback email format ────────────────────────────────────────────────────

async def test_fallback_identity_email_uses_public_https_origin(make_user, public_https_origin):
    user = await make_user()
    assert fallback_identity_email(user) == f"ttx{user.id}@vpn.twentur.com"


async def test_fallback_identity_email_uses_site_origin_without_https(make_user, monkeypatch):
    monkeypatch.setattr(settings, "allowed_origins", "http://cabinet.local:3000")
    user = await make_user()
    assert fallback_identity_email(user) == f"ttx{user.id}@cabinet.local"


# ─── Remnawave push identity ──────────────────────────────────────────────────

async def test_push_without_identity_uses_fallback_email(db, make_user, public_https_origin):
    user = await make_user(telegram_id=None)

    push = await prepare_remnawave_push(db, user, EXPIRE_AT)

    assert push.telegram_id is None
    assert push.email == f"ttx{user.id}@vpn.twentur.com"


async def test_push_prefers_verified_openid_email(db, make_user, public_https_origin):
    user = await make_user(telegram_id=None)
    db.add(ExternalLogin(
        provider="yandex", provider_subject="y-1", user_id=user.id,
        email="user@yandex.ru", email_verified=True,
    ))
    await db.commit()

    push = await prepare_remnawave_push(db, user, EXPIRE_AT)

    assert push.telegram_id is None
    assert push.email == "user@yandex.ru"


async def test_push_with_telegram_id_omits_email(db, make_user):
    user = await make_user(telegram_id=730000001)

    push = await prepare_remnawave_push(db, user, EXPIRE_AT)

    assert push.telegram_id == 730000001
    assert push.email is None


# ─── Payment finalization regression ─────────────────────────────────────────

async def test_confirmed_subscription_payment_finalizes_without_user_identity(
    db, make_user, public_https_origin, monkeypatch,
):
    db.add(PaymentProviderSettings(provider="cispay", webhook_path="/api/cispay"))
    await set_secret(db, "cispay_merchant_id", SecretCategory.PAYMENTS, SHOP_ID)
    await set_secret(db, "cispay_api_key", SecretCategory.PAYMENTS, API_KEY)
    plan = Plan(
        name="pro", short_name="pro", price=Decimal("300.00"), duration_days=30,
        plan_type="periodic", name_ru="Pro", name_en="Pro", device_limit_default=3, is_active=True,
    )
    db.add(plan)
    await db.flush()
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal("300.00"))
    db.add(period)
    user = await make_user(telegram_id=None)
    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id,
        amount=Decimal("300.00"), currency="RUB", provider="cispay",
        external_id=PAYMENT_ID, provider_amount=PROVIDER_AMOUNT, provider_order_id=ORDER_ID,
        status="pending", payment_type="subscription", payment_method="sbp",
    )
    db.add(payment)
    await db.commit()

    async def request(*_args, **_kwargs):
        return {
            "id": PAYMENT_ID, "order_id": ORDER_ID, "amount": 10250, "currency": "RUB",
            "payment_method": "SBP", "method_selection_required": False,
            "status": "PAID", "is_sandbox": False,
        }

    monkeypatch.setattr(cispay, "_request", request)

    async def fake_create_user(*, username, expire_at, telegram_id=None, email=None, **_kwargs):
        assert username == f"ttx{user.id}"
        assert telegram_id is None
        assert email == f"ttx{user.id}@vpn.twentur.com"
        return {
            "id": 777, "username": username, "shortUuid": "abc123",
            "subscriptionUrl": "https://sub.example.com/get/abc123",
            "status": "ACTIVE", "expireAt": expire_at.isoformat(),
            "trafficLimitBytes": None, "userTraffic": {"usedTrafficBytes": 0},
        }

    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)

    result = await payment_checker.check_payment_by_id(payment.id, "manual_check")

    await db.refresh(payment)
    await db.refresh(user)
    assert result == "completed"
    assert payment.status == "completed"
    assert payment.confirmation_method == "manual_check"
    assert user.subscription_status == "active"
    assert user.subscription_expires_at is not None
    assert user.current_plan_name == "pro"
    assert user.remnawave_numeric_id == 777
