from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import Payment, PaymentMethod, PaymentMethodOption, Plan, PlanPeriod, PromoCode
from app.services import heleket as heleket_svc
from app.services import platega as platega_svc
from app.services.health import health

PLAN_PRICE = Decimal("300.00")


@pytest.fixture(autouse=True)
def _remnawave_online(monkeypatch):
    monkeypatch.setattr(health, "remnawave_online", True)


@pytest.fixture(autouse=True)
def _providers_never_called(monkeypatch):
    async def _fail(**kwargs):
        raise AssertionError("a payment provider was called for a banned user")

    monkeypatch.setattr(heleket_svc, "create_invoice", _fail)
    monkeypatch.setattr(platega_svc, "create_invoice", _fail)


async def _payment_methods(db):
    heleket = PaymentMethod(
        provider="heleket", method_key="crypto", display_name_ru="Крипто", display_name_en="Crypto",
        enabled=True, scope="both", priority=30, min_amount_rub=100, markup_percent=Decimal("0"),
    )
    platega = PaymentMethod(
        provider="platega", method_key=platega_svc.METHOD_SLUGS[2], display_name_ru="СБП",
        display_name_en="SBP", enabled=True, scope="both", priority=10, min_amount_rub=100,
        markup_percent=Decimal("0"),
    )
    db.add_all([heleket, platega])
    await db.flush()
    db.add(
        PaymentMethodOption(
            payment_method_id=heleket.id, option_key="USDT", display_name="USDT",
            enabled=True, min_amount_rub=100, markup_percent=Decimal("0"),
        )
    )
    await db.commit()


async def _plan(db):
    plan = Plan(
        name="pro", short_name="pro", price=PLAN_PRICE, duration_days=30, plan_type="periodic",
        name_ru="Pro", name_en="Pro", device_limit_default=3, device_limit_max=10,
        device_addon_price_per_30_days=Decimal("10.00"), is_active=True,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=PLAN_PRICE)
    db.add(period)
    await db.commit()
    await db.refresh(period)
    return plan, period


def _requests(telegram_id: int, plan_id: int, period_id: int) -> list[tuple[str, dict]]:
    return [
        ("/api/payments/heleket/create",
         {"telegram_id": telegram_id, "plan_id": plan_id, "period_id": period_id, "currency": "USDT"}),
        ("/api/payments/platega/create",
         {"telegram_id": telegram_id, "plan_id": plan_id, "period_id": period_id, "method_id": 2}),
        ("/api/payments/heleket/topup",
         {"telegram_id": telegram_id, "amount_rub": 500, "currency": "USDT"}),
        ("/api/payments/platega/topup",
         {"telegram_id": telegram_id, "amount_rub": 500, "method_id": 2}),
        ("/api/payments/balance/purchase",
         {"telegram_id": telegram_id, "plan_id": plan_id, "period_id": period_id}),
        ("/api/payments/device-addon/purchase",
         {"telegram_id": telegram_id, "quantity": 1}),
        ("/api/payments/device-addon/decrease",
         {"telegram_id": telegram_id, "target_count": 0}),
        ("/api/promo/apply",
         {"telegram_id": telegram_id, "code": "WELCOME"}),
    ]


async def test_banned_user_is_refused_on_every_paying_endpoint(
    db, client, make_user, internal_auth
):
    await _payment_methods(db)
    plan, period = await _plan(db)
    db.add(
        PromoCode(
            code="WELCOME", promo_type="balance_topup", balance_amount=Decimal("100.00"),
            is_active=True, expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        )
    )
    user = await make_user(
        telegram_id=700100001, balance=Decimal("5000.00"), is_banned=True, ban_reason="abuse"
    )
    await db.commit()

    refused = []
    for path, payload in _requests(user.telegram_id, plan.id, period.id):
        response = await client.post(path, json=payload, headers=internal_auth)
        refused.append((path, response.status_code, response.json().get("detail")))

    assert refused == [(path, 403, "user_banned") for path, _ in _requests(user.telegram_id, plan.id, period.id)]

    assert (await db.execute(select(Payment))).scalars().all() == []
    await db.refresh(user)
    assert user.balance == Decimal("5000.00")
    assert user.subscription_expires_at is None


async def test_active_user_is_unaffected(db, client, make_user, internal_auth, monkeypatch):
    await _payment_methods(db)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=700100002, balance=Decimal("5000.00"))

    async def _provision(*args, db=None, user=None, **kwargs):
        return user

    monkeypatch.setattr("app.services.user.subscriptions.provision_remnawave", _provision)

    response = await client.post(
        "/api/payments/balance/purchase",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id},
        headers=internal_auth,
    )

    assert response.status_code == 200
    payment = (await db.execute(select(Payment))).scalars().one()
    assert payment.status == "completed"


async def test_expired_temporary_ban_lifts_instead_of_refusing(
    db, client, make_user, internal_auth, monkeypatch
):
    await _payment_methods(db)
    plan, period = await _plan(db)
    user = await make_user(
        telegram_id=700100003, balance=Decimal("5000.00"), is_banned=True,
        ban_until=datetime.now(timezone.utc) - timedelta(hours=1),
    )

    async def _provision(*args, db=None, user=None, **kwargs):
        return user

    monkeypatch.setattr("app.services.user.subscriptions.provision_remnawave", _provision)

    response = await client.post(
        "/api/payments/balance/purchase",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id},
        headers=internal_auth,
    )

    assert response.status_code == 200
    await db.refresh(user)
    assert user.is_banned is False


async def test_quotes_still_answer_a_banned_user(db, client, make_user, internal_auth):
    await _payment_methods(db)
    plan, period = await _plan(db)
    user = await make_user(
        telegram_id=700100004, balance=Decimal("100.00"), is_banned=True,
        current_plan_name=plan.name,
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
        subscription_status="active",
    )

    subscription = await client.post(
        "/api/payments/subscription/quote",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id},
        headers=internal_auth,
    )
    device_addon = await client.post(
        "/api/payments/device-addon/quote",
        json={"telegram_id": user.telegram_id, "quantity": 1},
        headers=internal_auth,
    )

    assert subscription.status_code == 200
    assert device_addon.status_code == 200
    assert (await db.execute(select(Payment))).scalars().all() == []


async def test_the_gate_does_not_replace_authentication(db, client, make_user):
    user = await make_user(telegram_id=700100005, is_banned=True)

    response = await client.post(
        "/api/payments/heleket/topup",
        json={"telegram_id": user.telegram_id, "amount_rub": 500, "currency": "USDT"},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Forbidden"


# ─── Telegram Stars ──────────────────────────────────────────────────────────

async def test_banned_user_keeps_stars_subscription_charge_as_balance(
    db, client, make_user, internal_auth
):
    from app.models import LegacyStarsRate
    plan, period = await _plan(db)
    db.add(LegacyStarsRate(id=1, rate_to_rub=Decimal("1.0")))
    await db.commit()
    user = await make_user(telegram_id=700100006, balance=Decimal("0.00"), is_banned=True)

    topup = await client.post(
        "/api/payments/stars/topup",
        json={"telegram_id": user.telegram_id, "stars_amount": 100, "telegram_charge_id": "chg-new-1"},
        headers=internal_auth,
    )
    activate = await client.post(
        "/api/payments/stars/activate",
        json={
            "telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id,
            "stars_amount": 100, "telegram_charge_id": "chg-new-2",
        },
        headers=internal_auth,
    )

    assert topup.status_code == 200
    assert activate.status_code == 409 and activate.json()["detail"] == "payment_refunded_to_balance"
    assert len((await db.execute(select(Payment))).scalars().all()) == 3
    await db.refresh(user)
    assert user.balance == Decimal("200.00")


async def test_redelivery_of_a_charge_processed_before_the_ban_still_succeeds(
    db, client, make_user, internal_auth
):
    user = await make_user(telegram_id=700100007, balance=Decimal("250.00"))
    already_processed = Payment(
        user_id=user.id, plan_id=None, amount=Decimal("250.00"), currency="XTR",
        provider="telegram_stars", external_id="chg-old-1", status="completed",
        payment_type="balance", payment_method="stars",
    )
    db.add(already_processed)
    await db.commit()

    user.is_banned = True
    await db.commit()

    response = await client.post(
        "/api/payments/stars/topup",
        json={"telegram_id": user.telegram_id, "stars_amount": 100, "telegram_charge_id": "chg-old-1"},
        headers=internal_auth,
    )

    assert response.status_code == 200
    assert len((await db.execute(select(Payment))).scalars().all()) == 1
    await db.refresh(user)
    assert user.balance == Decimal("250.00")
