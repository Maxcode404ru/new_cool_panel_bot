from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import Payment, PaymentMethod, PaymentMethodOption, Plan, PlanPeriod
from app.services import community_discount
from app.services import heleket as heleket_svc
from app.services import platega as platega_svc
from app.services.health import health

PLAN_PRICE = Decimal("300.00")


# ─── Fixtures ────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _remnawave_online(monkeypatch):
    monkeypatch.setattr(health, "remnawave_online", True)


@pytest.fixture(autouse=True)
def _no_maintenance(monkeypatch):
    async def _quiet(*args, **kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _quiet)


@pytest.fixture(autouse=True)
def _no_payment_cooldown(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "payment_recreate_cooldown_seconds", 0)


@pytest.fixture
def provisioned(monkeypatch):
    calls = []

    async def _provision(*args, db=None, user=None, expire_at=None, **kwargs):
        calls.append({"user_id": user.id, "expire_at": expire_at, **kwargs})
        user.subscription_expires_at = expire_at
        user.subscription_status = "active"
        return user

    monkeypatch.setattr("app.services.user.subscriptions.provision_remnawave", _provision)
    return calls


async def _plan(db, *, plan_type="periodic", name="pro"):
    plan = Plan(
        name=name, short_name=name, price=PLAN_PRICE, duration_days=30, plan_type=plan_type,
        name_ru="Pro", name_en="Pro", device_limit_default=3, is_active=True,
        device_addon_price_per_30_days=Decimal("50.00"), device_limit_max=6,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=PLAN_PRICE)
    db.add(period)
    await db.commit()
    await db.refresh(period)
    return plan, period


async def _heleket_method(db):
    method = PaymentMethod(
        provider="heleket", method_key="crypto", display_name_ru="Крипто", display_name_en="Crypto",
        enabled=True, scope="both", priority=30, min_amount_rub=100, markup_percent=Decimal("0"),
    )
    db.add(method)
    await db.flush()
    db.add(PaymentMethodOption(
        payment_method_id=method.id, option_key="USDT", display_name="USDT",
        enabled=True, min_amount_rub=100, markup_percent=Decimal("2.50"),
    ))
    await db.commit()


async def _platega_method(db):
    db.add(PaymentMethod(
        provider="platega", method_key=platega_svc.METHOD_SLUGS[2], display_name_ru="СБП",
        display_name_en="SBP", enabled=True, scope="both", priority=10, min_amount_rub=100,
        markup_percent=Decimal("1.00"),
    ))
    await db.commit()


def _heleket_ok():
    async def _create_invoice(**kwargs):
        return {
            "url": "https://pay.heleket.test/invoice/1", "uuid": "hel-uuid-1",
            "qr_data": "qr", "display_amount": 3.21, "markup_percent": 2.5,
        }

    return _create_invoice


def _platega_ok():
    async def _create_invoice(**kwargs):
        return {
            "url": "https://pay.platega.test/t/1", "transaction_id": "plg-tx-1", "qr_data": "qr",
            "method_id": 2, "method_name": "SBP", "rub_amount": 300.0, "display_amount": 300.0,
            "display_currency": "RUB", "markup_percent": 1.0,
        }

    return _create_invoice


def _payment_fields(payment: Payment) -> dict:
    return {
        "plan_period_id": payment.plan_period_id,
        "amount": payment.amount,
        "currency": payment.currency,
        "provider": payment.provider,
        "status": payment.status,
        "payment_type": payment.payment_type,
        "payment_method": payment.payment_method,
        "promo_code": payment.promo_code,
        "device_addon_quantity": payment.device_addon_quantity,
        "device_addon_target": payment.device_addon_target,
    }


# ─── Balance purchase ────────────────────────────────────────────────────────

async def test_balance_purchase_debits_balance_and_completes_on_both_surfaces(
    db, client, make_user, cabinet_auth, internal_auth, provisioned
):
    plan, period = await _plan(db)
    cabinet_user = await make_user(telegram_id=810000001, balance=Decimal("1000.00"))
    bot_user = await make_user(telegram_id=810000002, balance=Decimal("1000.00"))

    cabinet = await client.post(
        "/api/me/subscription/purchase/balance",
        json={"plan_id": plan.id, "period_id": period.id, "device_addon_quantity": 1},
        headers=cabinet_auth(cabinet_user),
    )
    bot = await client.post(
        "/api/payments/balance/purchase",
        json={"telegram_id": bot_user.telegram_id, "plan_id": plan.id, "period_id": period.id},
        headers=internal_auth,
    )

    assert cabinet.status_code == 200, cabinet.text
    assert bot.status_code == 200, bot.text
    assert cabinet.json()["status"] == "completed"
    assert cabinet.json()["subscription_expires_at"] is not None
    assert bot.json()["telegram_id"] == bot_user.telegram_id

    payments = {
        p.user_id: p for p in (await db.execute(select(Payment))).scalars().all()
    }
    assert _payment_fields(payments[cabinet_user.id]) == {
        "plan_period_id": period.id, "amount": Decimal("350.10"), "currency": "RUB",
        "provider": "balance", "status": "completed", "payment_type": "subscription",
        "payment_method": "balance", "promo_code": None, "device_addon_quantity": 1,
        "device_addon_target": 1,
    }
    assert _payment_fields(payments[bot_user.id]) == {
        "plan_period_id": period.id, "amount": Decimal("300.00"), "currency": "RUB",
        "provider": "balance", "status": "completed", "payment_type": "subscription",
        "payment_method": "balance", "promo_code": None, "device_addon_quantity": 0,
        "device_addon_target": 0,
    }
    await db.refresh(cabinet_user)
    await db.refresh(bot_user)
    assert cabinet_user.balance == Decimal("649.90")
    assert bot_user.balance == Decimal("700.00")
    assert len(provisioned) == 2


async def test_balance_purchase_reports_shortfall_on_both_surfaces(
    db, client, make_user, cabinet_auth, internal_auth, provisioned
):
    plan, period = await _plan(db)
    user = await make_user(telegram_id=810000003, balance=Decimal("100.00"))

    cabinet = await client.post(
        "/api/me/subscription/purchase/balance",
        json={"plan_id": plan.id, "period_id": period.id},
        headers=cabinet_auth(user),
    )
    bot = await client.post(
        "/api/payments/balance/purchase",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id},
        headers=internal_auth,
    )

    expected = {"code": "insufficient_balance", "price": "300.00", "required_topup": "200.00"}
    assert cabinet.status_code == bot.status_code == 402
    assert cabinet.json()["detail"] == bot.json()["detail"] == expected
    assert (await db.execute(select(Payment))).scalars().all() == []
    await db.refresh(user)
    assert user.balance == Decimal("100.00")
    assert provisioned == []


async def test_balance_purchase_refused_while_remnawave_offline(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch
):
    monkeypatch.setattr(health, "remnawave_online", False)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=810000004, balance=Decimal("1000.00"))

    cabinet = await client.post(
        "/api/me/subscription/purchase/balance",
        json={"plan_id": plan.id, "period_id": period.id},
        headers=cabinet_auth(user),
    )
    bot = await client.post(
        "/api/payments/balance/purchase",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id},
        headers=internal_auth,
    )

    assert cabinet.status_code == bot.status_code == 503
    assert cabinet.json()["detail"] == bot.json()["detail"] == "Remnawave unavailable"


async def test_bot_balance_purchase_without_period_uses_the_legacy_plan_price(
    db, client, make_user, internal_auth, provisioned
):
    plan, _ = await _plan(db)
    user = await make_user(telegram_id=810000005, balance=Decimal("1000.00"))

    response = await client.post(
        "/api/payments/balance/purchase",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id},
        headers=internal_auth,
    )

    assert response.status_code == 200, response.text
    payment = (await db.execute(select(Payment))).scalars().one()
    assert payment.plan_period_id is None
    assert payment.amount == Decimal("300.00")
    assert payment.status == "completed"


# ─── Plan and period resolution ──────────────────────────────────────────────

async def test_unknown_plan_and_period_are_404_on_both_surfaces(
    db, client, make_user, cabinet_auth, internal_auth
):
    plan, period = await _plan(db)
    user = await make_user(telegram_id=810000006, balance=Decimal("1000.00"))

    responses = [
        await client.post(
            "/api/me/subscription/purchase/balance",
            json={"plan_id": plan.id + 999, "period_id": period.id},
            headers=cabinet_auth(user),
        ),
        await client.post(
            "/api/payments/balance/purchase",
            json={"telegram_id": user.telegram_id, "plan_id": plan.id + 999, "period_id": period.id},
            headers=internal_auth,
        ),
        await client.post(
            "/api/me/subscription/purchase/balance",
            json={"plan_id": plan.id, "period_id": period.id + 999},
            headers=cabinet_auth(user),
        ),
        await client.post(
            "/api/payments/balance/purchase",
            json={"telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id + 999},
            headers=internal_auth,
        ),
    ]

    assert [(r.status_code, r.json()["detail"]) for r in responses] == [
        (404, "Plan not found"), (404, "Plan not found"),
        (404, "Plan period not found"), (404, "Plan period not found"),
    ]


async def test_cabinet_shortfall_topup_without_period_is_404(db, client, make_user, cabinet_auth):
    plan, _ = await _plan(db)
    await _platega_method(db)
    user = await make_user(telegram_id=810000016, balance=Decimal("0.00"))

    response = await client.post(
        "/api/me/subscription/purchase/topup-shortfall",
        json={"plan_id": plan.id, "payment_provider": "platega", "payment_method": platega_svc.METHOD_SLUGS[2]},
        headers=cabinet_auth(user),
    )

    assert (response.status_code, response.json()["detail"]) == (404, "Plan period not found")


async def test_unknown_bot_user_is_404(db, client, internal_auth):
    plan, period = await _plan(db)

    response = await client.post(
        "/api/payments/balance/purchase",
        json={"telegram_id": 810009999, "plan_id": plan.id, "period_id": period.id},
        headers=internal_auth,
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"


# ─── Community membership ────────────────────────────────────────────────────

@pytest.mark.parametrize("surface", ["cabinet_quote", "bot_quote", "cabinet_heleket", "bot_heleket"])
async def test_community_membership_outage_is_503_with_retry_after(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch, surface
):
    await _heleket_method(db)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=810000007, balance=Decimal("1000.00"))

    async def _unavailable(*args, **kwargs):
        raise community_discount.CommunityMembershipUnavailable()

    monkeypatch.setattr(community_discount, "refresh_for_pricing", _unavailable)
    body = {"plan_id": plan.id, "period_id": period.id}
    if surface.startswith("bot"):
        body["telegram_id"] = user.telegram_id
        headers = internal_auth
        path = "/api/payments/" + ("subscription/quote" if surface.endswith("quote") else "heleket/create")
    else:
        headers = cabinet_auth(user)
        path = "/api/me/subscription/" + ("quote" if surface.endswith("quote") else "purchase/heleket")

    response = await client.post(path, json=body, headers=headers)

    assert response.status_code == 503
    assert response.json()["detail"] == "community_membership_unavailable"
    assert response.headers["retry-after"] == "30"
    assert (await db.execute(select(Payment))).scalars().all() == []


# ─── Invoices ────────────────────────────────────────────────────────────────

async def test_invoice_rows_match_between_surfaces(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch
):
    await _heleket_method(db)
    await _platega_method(db)
    plan, period = await _plan(db)
    cabinet_user = await make_user(telegram_id=810000008)
    bot_user = await make_user(telegram_id=810000009)
    monkeypatch.setattr(heleket_svc, "create_invoice", _heleket_ok())
    monkeypatch.setattr(platega_svc, "create_invoice", _platega_ok())

    for provider, extra in (("heleket", {"currency": "USDT"}), ("platega", {"method_id": 2})):
        cabinet = await client.post(
            f"/api/me/subscription/purchase/{provider}",
            json={"plan_id": plan.id, "period_id": period.id, **extra},
            headers=cabinet_auth(cabinet_user),
        )
        bot = await client.post(
            f"/api/payments/{provider}/create",
            json={"telegram_id": bot_user.telegram_id, "plan_id": plan.id, "period_id": period.id, **extra},
            headers=internal_auth,
        )
        assert cabinet.status_code == 200, cabinet.text
        assert bot.status_code == 200, bot.text

    rows = (await db.execute(select(Payment).order_by(Payment.id))).scalars().all()
    fields = [(p.user_id == cabinet_user.id, _payment_fields(p)) for p in rows]
    heleket = {
        "plan_period_id": period.id, "amount": PLAN_PRICE, "currency": "USDT", "provider": "heleket",
        "status": "pending", "payment_type": "subscription", "payment_method": "usdt",
        "promo_code": None, "device_addon_quantity": 0, "device_addon_target": 0,
    }
    platega = {**heleket, "currency": "RUB", "provider": "platega", "payment_method": "sbp"}
    assert fields == [(True, heleket), (False, heleket), (True, platega), (False, platega)]
    assert all(p.external_id for p in rows)


async def test_cabinet_cooldown_is_checked_before_pricing_errors(
    db, client, make_user, cabinet_auth, monkeypatch
):
    from app.config import settings

    await _heleket_method(db)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=810000010)
    db.add(Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=PLAN_PRICE,
        currency="USDT", provider="heleket", status="pending", payment_type="subscription",
        payment_method="usdt", created_at=datetime.now(timezone.utc) - timedelta(seconds=5),
    ))
    await db.commit()
    monkeypatch.setattr(settings, "payment_recreate_cooldown_seconds", 600)

    response = await client.post(
        "/api/me/subscription/purchase/heleket",
        json={"plan_id": plan.id, "period_id": period.id, "currency": "USDT", "device_addon_quantity": 99},
        headers=cabinet_auth(user),
    )

    assert response.status_code == 429


# ─── Device add-on ───────────────────────────────────────────────────────────

async def test_device_addon_routes_require_a_current_plan_on_both_surfaces(
    db, client, make_user, cabinet_auth, internal_auth
):
    await _plan(db)
    user = await make_user(telegram_id=810000011, balance=Decimal("1000.00"))
    ghost = await make_user(
        telegram_id=810000012, balance=Decimal("1000.00"), current_plan_name="deleted-plan",
    )

    responses = []
    for target in (user, ghost):
        responses.append(await client.post(
            "/api/me/device-addon/purchase", json={"quantity": 1}, headers=cabinet_auth(target),
        ))
        responses.append(await client.post(
            "/api/me/device-addon/quote", json={"quantity": 1}, headers=cabinet_auth(target),
        ))
        responses.append(await client.post(
            "/api/payments/device-addon/purchase",
            json={"telegram_id": target.telegram_id, "quantity": 1}, headers=internal_auth,
        ))
        responses.append(await client.post(
            "/api/payments/device-addon/quote",
            json={"telegram_id": target.telegram_id, "quantity": 1}, headers=internal_auth,
        ))

    assert [(r.status_code, r.json()["detail"]) for r in responses] == [
        (409, "no_active_subscription")
    ] * 8
