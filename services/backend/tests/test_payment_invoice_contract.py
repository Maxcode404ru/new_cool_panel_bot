from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import Payment, PaymentMethod, PaymentMethodOption, Plan, PlanPeriod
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


async def _heleket_method(db, *, enabled=True, min_amount=100, currency_enabled=True):
    method = PaymentMethod(
        provider="heleket", method_key="crypto", display_name_ru="Крипто", display_name_en="Crypto",
        enabled=enabled, scope="both", priority=30, min_amount_rub=min_amount,
        markup_percent=Decimal("0"),
    )
    db.add(method)
    await db.flush()
    db.add(
        PaymentMethodOption(
            payment_method_id=method.id, option_key="USDT", display_name="USDT",
            enabled=currency_enabled, min_amount_rub=min_amount, markup_percent=Decimal("2.50"),
        )
    )
    await db.commit()
    await db.refresh(method, attribute_names=["options"])
    return method


async def _platega_method(db, *, enabled=True, min_amount=100, method_id=2):
    method = PaymentMethod(
        provider="platega", method_key=platega_svc.METHOD_SLUGS[method_id],
        display_name_ru="СБП", display_name_en="SBP", enabled=enabled, scope="both",
        priority=10, min_amount_rub=min_amount, markup_percent=Decimal("1.00"),
    )
    db.add(method)
    await db.commit()
    await db.refresh(method)
    return method


async def _plan(
    db, *, plan_type="periodic", short_name="pro", name_ru="Pro", name_en="Pro",
):
    plan = Plan(
        name="pro", short_name=short_name, price=PLAN_PRICE, duration_days=30, plan_type=plan_type,
        name_ru=name_ru, name_en=name_en, device_limit_default=3, is_active=True,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=PLAN_PRICE)
    db.add(period)
    await db.commit()
    await db.refresh(period)
    return plan, period


def _heleket_ok(**overrides):
    result = {
        "url": "https://pay.heleket.test/invoice/1", "uuid": "hel-uuid-1",
        "qr_data": "qr", "display_amount": 3.21, "markup_percent": 2.5,
    }
    result.update(overrides)

    async def _create_invoice(**kwargs):
        _create_invoice.calls.append(kwargs)
        return result

    _create_invoice.calls = []
    return _create_invoice


def _platega_ok(**overrides):
    result = {
        "url": "https://pay.platega.test/t/1", "transaction_id": "plg-tx-1", "qr_data": "qr",
        "method_id": 2, "method_name": "SBP", "rub_amount": 300.0, "display_amount": 300.0,
        "display_currency": "RUB", "markup_percent": 1.0,
    }
    result.update(overrides)

    async def _create_invoice(**kwargs):
        _create_invoice.calls.append(kwargs)
        return result

    _create_invoice.calls = []
    return _create_invoice


def _raises(exc):
    async def _create_invoice(**kwargs):
        raise exc

    return _create_invoice


async def _only_payment(db) -> Payment:
    payments = (await db.execute(select(Payment))).scalars().all()
    assert len(payments) == 1, f"expected exactly one payment row, got {len(payments)}"
    return payments[0]


# ─── Heleket, subscription ───────────────────────────────────────────────────

async def test_heleket_subscription_cabinet_creates_pending_payment(
    db, client, make_user, cabinet_auth, monkeypatch
):
    await _heleket_method(db)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100001, username="buyer")
    create = _heleket_ok()
    monkeypatch.setattr(heleket_svc, "create_invoice", create)

    response = await client.post(
        "/api/me/subscription/purchase/heleket",
        json={"plan_id": plan.id, "period_id": period.id, "currency": "usdt"},
        headers=cabinet_auth(user),
    )

    assert response.status_code == 200
    body = response.json()
    payment = await _only_payment(db)
    assert body == {
        "payment_id": payment.id,
        "payment_uuid": str(payment.uuid),
        "payment_url": "https://pay.heleket.test/invoice/1",
        "order_id": payment.external_id,
        "heleket_uuid": "hel-uuid-1",
        "qr_data": "qr",
        "currency": "USDT",
        "rub_amount": 300.0,
        "crypto_amount": 3.21,
        "markup_percent": 2.5,
        "recreate_after_seconds": 0,
    }
    assert (payment.provider, payment.status, payment.payment_type) == ("heleket", "pending", "subscription")
    assert (payment.plan_id, payment.plan_period_id) == (plan.id, period.id)
    assert payment.amount == PLAN_PRICE
    assert payment.external_id.startswith("ttx_")
    assert payment.payment_method == "usdt"
    assert create.calls[0]["markup_pct"] == 2.5
    assert create.calls[0]["amount_rub"] == 300.0
    detail = await client.get(f"/api/me/payments/{body['payment_uuid']}", headers=cabinet_auth(user))
    assert detail.status_code == 200 and detail.json()["id"] == payment.id


async def test_heleket_subscription_bot_creates_pending_payment(
    db, client, make_user, internal_auth, monkeypatch
):
    await _heleket_method(db)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100002, username="botbuyer")
    monkeypatch.setattr(heleket_svc, "create_invoice", _heleket_ok())

    response = await client.post(
        "/api/payments/heleket/create",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id, "currency": "USDT"},
        headers=internal_auth,
    )

    assert response.status_code == 200
    payment = await _only_payment(db)
    assert (payment.provider, payment.status, payment.payment_type) == ("heleket", "pending", "subscription")
    assert payment.amount == PLAN_PRICE
    assert response.json()["order_id"] == payment.external_id
    assert payment.external_id.startswith("ttx_")


async def test_heleket_subscription_requires_authentication(db, client, make_user):
    await _heleket_method(db)
    plan, period = await _plan(db)
    await make_user(telegram_id=500100003)

    cabinet = await client.post(
        "/api/me/subscription/purchase/heleket",
        json={"plan_id": plan.id, "period_id": period.id, "currency": "USDT"},
    )
    bot = await client.post(
        "/api/payments/heleket/create",
        json={"telegram_id": 500100003, "plan_id": plan.id, "period_id": period.id, "currency": "USDT"},
    )

    assert cabinet.status_code == 401
    assert bot.status_code == 403


async def test_heleket_provider_failure_records_failed_reservations_on_both_surfaces(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch
):
    await _heleket_method(db)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100004)
    monkeypatch.setattr(heleket_svc, "create_invoice", _raises(heleket_svc.HeleketError("upstream 500 from heleket")))

    cabinet = await client.post(
        "/api/me/subscription/purchase/heleket",
        json={"plan_id": plan.id, "period_id": period.id, "currency": "USDT"},
        headers=cabinet_auth(user),
    )
    assert cabinet.status_code == 502
    assert cabinet.json()["detail"] == "Payment provider error — try again later"
    assert [p.status for p in (await db.execute(select(Payment))).scalars().all()] == ["failed"]

    bot = await client.post(
        "/api/payments/heleket/create",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id, "currency": "USDT"},
        headers=internal_auth,
    )
    assert bot.status_code == 502
    assert bot.json()["detail"] == "Payment provider error — try again later"

    assert [p.status for p in (await db.execute(select(Payment).order_by(Payment.id))).scalars().all()] == ["failed", "failed"]

async def test_heleket_subscription_rejects_disabled_method_and_currency(
    db, client, make_user, cabinet_auth, internal_auth
):
    method = await _heleket_method(db, currency_enabled=False)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100005)

    payload = {"plan_id": plan.id, "period_id": period.id, "currency": "USDT"}
    disabled_currency = await client.post(
        "/api/me/subscription/purchase/heleket", json=payload, headers=cabinet_auth(user)
    )
    assert disabled_currency.status_code == 400
    assert disabled_currency.json()["detail"] == "Currency USDT not enabled"

    method.enabled = False
    await db.commit()
    disabled_method = await client.post(
        "/api/me/subscription/purchase/heleket", json=payload, headers=cabinet_auth(user)
    )
    assert disabled_method.status_code == 503
    assert disabled_method.json()["detail"] == "Heleket disabled"

    bot_disabled = await client.post(
        "/api/payments/heleket/create",
        json={"telegram_id": user.telegram_id, **payload},
        headers=internal_auth,
    )
    assert bot_disabled.status_code == 503

    assert (await db.execute(select(Payment))).scalars().all() == []


async def test_subscription_purchase_refused_while_remnawave_is_offline(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch
):
    await _heleket_method(db)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100006)
    monkeypatch.setattr(health, "remnawave_online", False)

    cabinet = await client.post(
        "/api/me/subscription/purchase/heleket",
        json={"plan_id": plan.id, "period_id": period.id, "currency": "USDT"},
        headers=cabinet_auth(user),
    )
    bot = await client.post(
        "/api/payments/heleket/create",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id, "currency": "USDT"},
        headers=internal_auth,
    )

    assert cabinet.status_code == 503 and cabinet.json()["detail"] == "Remnawave unavailable"
    assert bot.status_code == 503
    assert (await db.execute(select(Payment))).scalars().all() == []


async def test_payment_recreate_cooldown_returns_429_with_remaining_seconds(
    db, client, make_user, cabinet_auth, monkeypatch
):
    from app.config import settings

    await _heleket_method(db)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100007)
    monkeypatch.setattr(heleket_svc, "create_invoice", _heleket_ok())
    monkeypatch.setattr(settings, "payment_recreate_cooldown_seconds", 60)

    payload = {"plan_id": plan.id, "period_id": period.id, "currency": "USDT"}
    first = await client.post(
        "/api/me/subscription/purchase/heleket", json=payload, headers=cabinet_auth(user)
    )
    second = await client.post(
        "/api/me/subscription/purchase/heleket", json=payload, headers=cabinet_auth(user)
    )

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json()["detail"].startswith("cooldown:")


# ─── Platega, subscription ───────────────────────────────────────────────────

async def test_platega_subscription_creates_pending_payment_on_both_surfaces(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch
):
    await _platega_method(db)
    plan, period = await _plan(db, short_name="legacy-standard", name_ru="Стандарт")
    user = await make_user(telegram_id=500100008, username="plg")
    create = _platega_ok()
    monkeypatch.setattr(platega_svc, "create_invoice", create)

    cabinet = await client.post(
        "/api/me/subscription/purchase/platega",
        json={"plan_id": plan.id, "period_id": period.id, "method_id": 2},
        headers=cabinet_auth(user),
    )
    assert cabinet.status_code == 200
    body = cabinet.json()
    assert body["transaction_id"] == "plg-tx-1"
    assert body["method_name"] == "SBP"
    assert body["markup_percent"] == 1.0

    payment = await _only_payment(db)
    await db.refresh(payment)
    assert body["payment_uuid"] == str(payment.uuid)
    assert (payment.provider, payment.status, payment.payment_type) == ("platega", "pending", "subscription")
    assert payment.payment_method == platega_svc.METHOD_SLUGS[2]
    assert payment.external_id == "plg-tx-1"
    assert create.calls[0]["payment_type"] == "subscription"
    assert create.calls[0]["tariff_name"] == "Стандарт"
    assert create.calls[0]["customer_key"] == "500100008@telegram.org"
    assert payment.platega_customer_key == "500100008@telegram.org"
    await db.refresh(user)
    assert user.platega_customer_key == "500100008@telegram.org"

    bot = await client.post(
        "/api/payments/platega/create",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id, "method_id": 2},
        headers=internal_auth,
    )
    assert bot.status_code == 200
    assert bot.json()["transaction_id"] == "plg-tx-1"


async def test_platega_removed_method_ids_are_rejected_before_provider_call(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch
):
    await _platega_method(db)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100010)
    create = _platega_ok()
    monkeypatch.setattr(platega_svc, "create_invoice", create)

    cabinet = await client.post(
        "/api/me/subscription/purchase/platega",
        json={"plan_id": plan.id, "period_id": period.id, "method_id": 12},
        headers=cabinet_auth(user),
    )
    bot = await client.post(
        "/api/payments/platega/create",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id, "method_id": 3},
        headers=internal_auth,
    )

    assert cabinet.status_code == bot.status_code == 400
    assert cabinet.json()["detail"] == "payment_method_unavailable"
    assert bot.json()["detail"] == "payment_method_unavailable"
    assert cabinet.headers["X-Error-Number"] == "E2037"
    assert bot.headers["X-Error-Number"] == "E2037"
    assert create.calls == []
    assert (await db.execute(select(Payment))).scalars().all() == []


async def test_platega_provider_failure_records_failed_reservations_on_both_surfaces(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch
):
    await _platega_method(db)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100009)
    monkeypatch.setattr(platega_svc, "create_invoice", _raises(platega_svc.PlategaError("platega said no")))

    cabinet = await client.post(
        "/api/me/subscription/purchase/platega",
        json={"plan_id": plan.id, "period_id": period.id, "method_id": 2},
        headers=cabinet_auth(user),
    )
    bot = await client.post(
        "/api/payments/platega/create",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id, "method_id": 2},
        headers=internal_auth,
    )

    assert cabinet.status_code == bot.status_code == 502
    assert cabinet.json()["detail"] == "Payment provider error — try again later"
    assert bot.json()["detail"] == "Payment provider error — try again later"

    assert [p.status for p in (await db.execute(select(Payment).order_by(Payment.id))).scalars().all()] == ["failed", "failed"]


async def test_cabinet_checkout_rejects_non_periodic_plan_but_bot_accepts_legacy_purchase(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch
):
    await _heleket_method(db)
    plan, period = await _plan(db, plan_type="legacy")
    user = await make_user(telegram_id=500100010)
    monkeypatch.setattr(heleket_svc, "create_invoice", _heleket_ok())

    cabinet = await client.post(
        "/api/me/subscription/purchase/heleket",
        json={"plan_id": plan.id, "period_id": period.id, "currency": "USDT"},
        headers=cabinet_auth(user),
    )
    assert cabinet.status_code == 400
    assert cabinet.json()["detail"] == "Only periodic plans support cabinet checkout"

    bot = await client.post(
        "/api/payments/heleket/create",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id, "currency": "USDT"},
        headers=internal_auth,
    )
    assert bot.status_code == 200
    payment = await _only_payment(db)
    assert payment.plan_period_id is None
    assert payment.amount == PLAN_PRICE


# ─── Balance top-up ──────────────────────────────────────────────────────────

async def test_heleket_topup_creates_balance_payment_on_both_surfaces(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch
):
    await _heleket_method(db)
    user = await make_user(telegram_id=500100011)
    create = _heleket_ok()
    monkeypatch.setattr(heleket_svc, "create_invoice", create)

    cabinet = await client.post(
        "/api/me/balance/topup/heleket",
        json={"amount": "500.00", "currency": "USDT"},
        headers=cabinet_auth(user),
    )
    assert cabinet.status_code == 200
    payment = await _only_payment(db)
    assert (payment.payment_type, payment.plan_id, payment.amount) == ("balance", None, Decimal("500.00"))
    assert cabinet.json()["rub_amount"] == 500.0
    assert cabinet.json()["payment_uuid"] == str(payment.uuid)

    bot = await client.post(
        "/api/payments/heleket/topup",
        json={"telegram_id": user.telegram_id, "amount_rub": 500, "currency": "USDT"},
        headers=internal_auth,
    )
    assert bot.status_code == 200
    assert create.calls[-1]["amount_rub"] == 500.0


async def test_topup_ignores_legacy_minimum_on_both_surfaces(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch
):
    await _heleket_method(db, min_amount=250)
    create = _heleket_ok()
    monkeypatch.setattr(heleket_svc, "create_invoice", create)
    user = await make_user(telegram_id=500100012)

    cabinet = await client.post(
        "/api/me/balance/topup/heleket",
        json={"amount": "100.00", "currency": "USDT"},
        headers=cabinet_auth(user),
    )
    bot = await client.post(
        "/api/payments/heleket/topup",
        json={"telegram_id": user.telegram_id, "amount_rub": 100, "currency": "USDT"},
        headers=internal_auth,
    )

    assert cabinet.status_code == bot.status_code == 200
    assert [call["amount_rub"] for call in create.calls] == [100.0, 100.0]


async def test_topup_maximum_is_enforced_on_both_surfaces(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch
):
    from app.config import settings

    await _heleket_method(db)
    user = await make_user(telegram_id=500100013)
    monkeypatch.setattr(settings, "balance_topup_max_amount", 1000)
    monkeypatch.setattr(heleket_svc, "create_invoice", _heleket_ok())

    cabinet = await client.post(
        "/api/me/balance/topup/heleket",
        json={"amount": "5000.00", "currency": "USDT"},
        headers=cabinet_auth(user),
    )
    assert cabinet.status_code == 400
    assert cabinet.json()["detail"] == "Amount above maximum 1000"

    bot = await client.post(
        "/api/payments/heleket/topup",
        json={"telegram_id": user.telegram_id, "amount_rub": 5000, "currency": "USDT"},
        headers=internal_auth,
    )
    assert bot.status_code == 400
    assert bot.json()["detail"] == "payment_amount_above_maximum"


@pytest.mark.parametrize("amount", [0, -10, "NaN", "Infinity"])
async def test_bot_topup_rejects_non_positive_or_non_finite_amounts(
    db, client, make_user, internal_auth, monkeypatch, amount
):
    await _heleket_method(db)
    await _platega_method(db)
    user = await make_user(telegram_id=500100015)
    monkeypatch.setattr(heleket_svc, "create_invoice", _heleket_ok())
    monkeypatch.setattr(platega_svc, "create_invoice", _platega_ok())

    heleket = await client.post(
        "/api/payments/heleket/topup",
        json={"telegram_id": user.telegram_id, "amount_rub": amount, "currency": "USDT"},
        headers=internal_auth,
    )
    platega = await client.post(
        "/api/payments/platega/topup",
        json={"telegram_id": user.telegram_id, "amount_rub": amount, "method_id": 2},
        headers=internal_auth,
    )

    assert (heleket.status_code, platega.status_code) == (422, 422)


async def test_platega_topup_creates_balance_payment_on_both_surfaces(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch
):
    await _platega_method(db)
    user = await make_user(telegram_id=500100014, username="plgtopup")
    create = _platega_ok()
    monkeypatch.setattr(platega_svc, "create_invoice", create)

    cabinet = await client.post(
        "/api/me/balance/topup/platega",
        json={"amount": "700.00", "method_id": 2},
        headers=cabinet_auth(user),
    )
    assert cabinet.status_code == 200
    payment = await _only_payment(db)
    assert (payment.payment_type, payment.currency, payment.amount) == ("balance", "RUB", Decimal("700.00"))
    assert payment.external_id == "plg-tx-1"
    assert cabinet.json()["payment_uuid"] == str(payment.uuid)
    assert create.calls[0]["payment_type"] == "topup"
    assert create.calls[0]["tariff_name"] is None

    bot = await client.post(
        "/api/payments/platega/topup",
        json={"telegram_id": user.telegram_id, "amount_rub": 700, "method_id": 2},
        headers=internal_auth,
    )
    assert bot.status_code == 200
    assert create.calls[-1]["payment_type"] == "topup"


async def test_topup_endpoints_require_authentication(db, client, make_user):
    await _heleket_method(db)
    await make_user(telegram_id=500100015)

    cabinet = await client.post("/api/me/balance/topup/heleket", json={"amount": "500.00", "currency": "USDT"})
    bot = await client.post(
        "/api/payments/heleket/topup",
        json={"telegram_id": 500100015, "amount_rub": 500, "currency": "USDT"},
    )

    assert cabinet.status_code == 401
    assert bot.status_code == 403


# ─── Shortfall top-up ────────────────────────────────────────────────────────

async def test_shortfall_topup_reserves_the_pending_purchase_on_the_payment(
    db, client, make_user, cabinet_auth, monkeypatch
):
    await _heleket_method(db, min_amount=100)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100016, balance=Decimal("50.00"))
    create = _heleket_ok()
    monkeypatch.setattr(heleket_svc, "create_invoice", create)

    response = await client.post(
        "/api/me/subscription/purchase/topup-shortfall",
        json={"plan_id": plan.id, "period_id": period.id, "payment_method": "crypto", "payment_provider": "heleket"},
        headers=cabinet_auth(user),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "heleket"
    assert body["shortfall_rub"] == 250.0
    assert body["topup_amount_rub"] == 250.0

    payment = await _only_payment(db)
    await db.refresh(payment)
    assert (payment.payment_type, payment.status, payment.plan_id) == ("balance", "pending", None)
    assert payment.amount == Decimal("250.00")
    assert payment.pending_purchase_plan_id == plan.id
    assert payment.pending_purchase_period_id == period.id
    assert payment.external_id.startswith("ttx_")
    assert payment.payment_url == "https://pay.heleket.test/invoice/1"
    assert body["payment_uuid"] == str(payment.uuid)
    detail = await client.get(f"/api/me/payments/{body['payment_uuid']}", headers=cabinet_auth(user))
    assert detail.status_code == 200 and detail.json()["kind"] == "shortfall"


async def test_platega_shortfall_topup_returns_payment_uuid(db, client, make_user, cabinet_auth, monkeypatch):
    await _platega_method(db)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100031, balance=Decimal("50.00"))
    monkeypatch.setattr(platega_svc, "create_invoice", _platega_ok())

    response = await client.post(
        "/api/me/subscription/purchase/topup-shortfall",
        json={
            "plan_id": plan.id, "period_id": period.id,
            "payment_method": platega_svc.METHOD_SLUGS[2], "payment_provider": "platega",
        },
        headers=cabinet_auth(user),
    )

    assert response.status_code == 200, response.text
    payment = await _only_payment(db)
    assert response.json()["payment_uuid"] == str(payment.uuid)
    detail = await client.get(f"/api/me/payments/{payment.uuid}", headers=cabinet_auth(user))
    assert detail.status_code == 200 and detail.json()["id"] == payment.id


async def test_shortfall_topup_uses_the_selected_heleket_currency_and_networks(
    db, client, make_user, cabinet_auth, monkeypatch
):
    method = PaymentMethod(
        provider="heleket",
        method_key="crypto",
        display_name_ru="Крипто",
        display_name_en="Crypto",
        enabled=True,
        scope="both",
        priority=30,
        min_amount_rub=100,
        markup_percent=Decimal("0"),
    )
    db.add(method)
    await db.flush()
    db.add_all(
        [
            PaymentMethodOption(
                payment_method_id=method.id,
                option_key="USDT:TRC20",
                display_name="USDT TRC20",
                enabled=True,
                min_amount_rub=100,
                markup_percent=Decimal("0"),
            ),
            PaymentMethodOption(
                payment_method_id=method.id,
                option_key="USDT:TON",
                display_name="USDT TON",
                enabled=True,
                min_amount_rub=100,
                markup_percent=Decimal("0"),
            ),
        ]
    )
    await db.commit()
    await db.refresh(method, attribute_names=["options"])
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100020, balance=Decimal("50.00"))
    create = _heleket_ok()
    monkeypatch.setattr(heleket_svc, "create_invoice", create)

    response = await client.post(
        "/api/me/subscription/purchase/topup-shortfall",
        json={
            "plan_id": plan.id,
            "period_id": period.id,
            "payment_method": "crypto",
            "payment_provider": "heleket",
            "payment_currency": "USDT:TON",
        },
        headers=cabinet_auth(user),
    )

    assert response.status_code == 200, response.text
    assert response.json()["currency"] == "USDT"
    payment = await _only_payment(db)
    assert payment.currency == "USDT"
    assert payment.payment_method == "crypto"
    assert create.calls[0]["currency"] == "USDT"
    assert create.calls[0]["networks"] == ["tron", "ton"]


async def test_shortfall_topup_rejects_disabled_or_unknown_heleket_currency(
    db, client, make_user, cabinet_auth, monkeypatch
):
    method = await _heleket_method(db, min_amount=100)
    db.add(
        PaymentMethodOption(
            payment_method_id=method.id,
            option_key="USDT:TRC20",
            display_name="USDT TRC20",
            enabled=False,
            min_amount_rub=100,
            markup_percent=Decimal("0"),
        )
    )
    await db.commit()
    await db.refresh(method, attribute_names=["options"])
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100021, balance=Decimal("50.00"))
    create = _heleket_ok()
    monkeypatch.setattr(heleket_svc, "create_invoice", create)

    response = await client.post(
        "/api/me/subscription/purchase/topup-shortfall",
        json={
            "plan_id": plan.id,
            "period_id": period.id,
            "payment_method": "crypto",
            "payment_provider": "heleket",
            "payment_currency": "USDT:TRC20",
        },
        headers=cabinet_auth(user),
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Currency USDT:TRC20 not enabled"
    assert create.calls == []
    assert (await db.execute(select(Payment))).scalars().all() == []


async def test_shortfall_topup_is_not_raised_to_legacy_minimum(
    db, client, make_user, cabinet_auth, monkeypatch
):
    await _heleket_method(db, min_amount=400)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100017, balance=Decimal("290.00"))
    monkeypatch.setattr(heleket_svc, "create_invoice", _heleket_ok())

    response = await client.post(
        "/api/me/subscription/purchase/topup-shortfall",
        json={"plan_id": plan.id, "period_id": period.id, "payment_method": "crypto", "payment_provider": "heleket"},
        headers=cabinet_auth(user),
    )

    assert response.status_code == 200
    assert response.json()["shortfall_rub"] == 10.0
    assert response.json()["topup_amount_rub"] == 10.0
    payment = await _only_payment(db)
    assert payment.amount == Decimal("10.00")


async def test_shortfall_topup_refused_when_balance_already_covers_the_price(
    db, client, make_user, cabinet_auth
):
    await _heleket_method(db)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100018, balance=Decimal("1000.00"))

    response = await client.post(
        "/api/me/subscription/purchase/topup-shortfall",
        json={"plan_id": plan.id, "period_id": period.id, "payment_method": "crypto", "payment_provider": "heleket"},
        headers=cabinet_auth(user),
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "sufficient_balance"
    assert (await db.execute(select(Payment))).scalars().all() == []


async def test_shortfall_topup_provider_failure_records_failed_reservation(
    db, client, make_user, cabinet_auth, monkeypatch
):
    await _heleket_method(db)
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100019, balance=Decimal("50.00"))
    monkeypatch.setattr(heleket_svc, "create_invoice", _raises(heleket_svc.HeleketError("no invoice for you")))

    response = await client.post(
        "/api/me/subscription/purchase/topup-shortfall",
        json={"plan_id": plan.id, "period_id": period.id, "payment_method": "crypto", "payment_provider": "heleket"},
        headers=cabinet_auth(user),
    )

    assert response.status_code == 502
    assert response.json()["detail"] == "Payment provider error — try again later"
    assert [p.status for p in (await db.execute(select(Payment))).scalars().all()] == ["failed"]


async def test_heleket_lets_the_payer_choose_among_enabled_networks(
    db, client, make_user, cabinet_auth, monkeypatch
):
    method = PaymentMethod(
        provider="heleket", method_key="crypto", display_name_ru="Крипто", display_name_en="Crypto",
        enabled=True, scope="both", priority=30, min_amount_rub=100, markup_percent=Decimal("0"),
    )
    db.add(method)
    await db.flush()
    db.add(
        PaymentMethodOption(
            payment_method_id=method.id, option_key="USDT:ARBITRUM", display_name="USDT Arbitrum",
            enabled=True, min_amount_rub=100, markup_percent=Decimal("0"),
        )
    )
    for key, enabled in (("USDT:TRC20", True), ("USDT:TON", True), ("USDT:BEP20", False), ("BTC:BITCOIN", True)):
        db.add(
            PaymentMethodOption(
                payment_method_id=method.id, option_key=key, display_name=key,
                enabled=enabled, min_amount_rub=100, markup_percent=Decimal("0"),
            )
        )
    await db.commit()
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100099, username="network")
    create = _heleket_ok()
    monkeypatch.setattr(heleket_svc, "create_invoice", create)

    response = await client.post(
        "/api/me/subscription/purchase/heleket",
        json={"plan_id": plan.id, "period_id": period.id, "currency": "usdt:arbitrum"},
        headers=cabinet_auth(user),
    )

    assert response.status_code == 200, response.text
    assert response.json()["currency"] == "USDT"
    payment = await _only_payment(db)
    assert payment.currency == "USDT"
    assert create.calls[0]["currency"] == "USDT"
    assert create.calls[0]["networks"] == ["arbitrum", "tron", "ton"]


async def test_heleket_plain_currency_option_allows_every_network(
    db, client, make_user, internal_auth, monkeypatch
):
    method = await _heleket_method(db)
    db.add(
        PaymentMethodOption(
            payment_method_id=method.id, option_key="USDT:TRC20", display_name="USDT TRC20",
            enabled=True, min_amount_rub=100, markup_percent=Decimal("0"),
        )
    )
    await db.commit()
    await db.refresh(method, attribute_names=["options"])
    plan, period = await _plan(db)
    user = await make_user(telegram_id=500100098, username="plain")
    create = _heleket_ok()
    monkeypatch.setattr(heleket_svc, "create_invoice", create)

    response = await client.post(
        "/api/payments/heleket/create",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id, "currency": "USDT:TRC20"},
        headers=internal_auth,
    )

    assert response.status_code == 200, response.text
    assert create.calls[0]["currency"] == "USDT"
    assert create.calls[0]["networks"] is None
