from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.api.v1.admin_payment_methods import (
    AdminPaymentMethodCreate,
    AdminPaymentMethodOrder,
    AdminPaymentMethodUpdate,
    create_admin_payment_method,
    list_admin_payment_methods,
    reorder_admin_payment_methods,
    update_admin_payment_method,
)
from app.api.v1.me_payments import (
    CabinetShortfallTopupRequest,
    purchase_me_subscription_topup_shortfall,
)
from app.models import Payment, PaymentMethod, PaymentMethodOption
from app.services import payment_invoice
from app.services.health import health
from app.services import telegram_auth
from app.config import settings
from sqlalchemy import select


async def _create_method(db, provider: str, method_key: str, **overrides) -> object:
    values = {
        "provider": provider,
        "method_key": method_key,
        "min_amount_rub": 100,
        "markup_percent": Decimal("1.50"),
    }
    values.update(overrides)
    return await create_admin_payment_method(AdminPaymentMethodCreate(**values), db=db)


async def test_payment_methods_are_empty_until_created_by_an_admin(db):
    assert await list_admin_payment_methods(db=db) == []


async def test_admin_payment_method_http_endpoint_uses_admin_auth(
    client, cabinet_auth, make_user, monkeypatch
):
    admin = await make_user(telegram_id=930000000)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    telegram_auth.parse_owner_id.cache_clear()
    response = await client.post(
        "/api/admin/payment-methods",
        json={"provider": "platega", "method_key": "sbp", "min_amount_rub": 100, "markup_percent": "1.50"},
        headers=cabinet_auth(admin),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "platega" and body["method_key"] == "sbp" and body["options"] == []
    assert body["min_amount_rub"] == 0
    telegram_auth.parse_owner_id.cache_clear()


async def test_legacy_payment_minimum_fields_are_optional_and_ignored(
    client, db, cabinet_auth, make_user, monkeypatch,
):
    admin = await make_user(telegram_id=930000001)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    telegram_auth.parse_owner_id.cache_clear()
    headers = cabinet_auth(admin)
    created = await client.post("/api/admin/payment-methods", headers=headers, json={
        "provider": "platega", "method_key": "sbp", "markup_percent": "1.50",
    })
    assert created.status_code == 200 and created.json()["min_amount_rub"] == 0
    method_id = created.json()["id"]
    changed = await client.patch(f"/api/admin/payment-methods/{method_id}", headers=headers,
                                 json={"min_amount_rub": 500})
    assert changed.status_code == 200 and changed.json()["min_amount_rub"] == 0
    method = await db.get(PaymentMethod, method_id)
    assert method.min_amount_rub == 0
    telegram_auth.parse_owner_id.cache_clear()


@pytest.mark.parametrize(
    ("provider", "method_key", "expected_name"),
    [
        ("platega", "sbp", "SBP"),
        ("platega", "card_mir", "CARD MIR"),
        ("platega", "crypto", "CRYPTO"),
        ("moxin", "sbp", "SBP"),
        ("moxin", "crypto", "CRYPTO"),
        ("heleket", "crypto", "CRYPTO"),
        ("stars", "stars", "STARS"),
        ("cispay", "sbp", "SBP"),
        ("cispay", "card_mir", "CARD MIR"),
        ("cispay", "crypto", "CRYPTO"),
        ("rollypay", "sbp", "SBP"),
        ("rollypay", "card_mir", "CARD MIR"),
        ("rollypay", "crypto", "CRYPTO"),
    ],
)
async def test_admin_can_create_supported_payment_method_pairs(
    db, provider, method_key, expected_name
):
    method = await _create_method(db, provider, method_key)

    assert method.provider == provider
    assert method.method_key == method_key
    assert method.display_name_ru == expected_name
    assert method.display_name_en == expected_name
    if provider == "heleket":
        assert [option.option_key for option in method.options] == ["USDT"]
    else:
        assert method.options == []


@pytest.mark.parametrize(
    ("provider", "method_key"),
    [
        ("platega", "card"),
        ("platega", "erip"),
        ("platega", "world_card"),
        ("cispay", "erip"),
        ("moxin", "card"),
    ],
)
async def test_admin_rejects_removed_payment_method_keys(db, provider, method_key):
    with pytest.raises(HTTPException) as exc_info:
        await _create_method(db, provider, method_key)

    assert exc_info.value.status_code == 422
    assert exc_info.value.detail == "invalid_payment_method_key"


async def test_admin_ignores_removed_card_brand_scope_field(db):
    method = await _create_method(db, "cispay", "card_mir", card_brand_scope="mir")

    assert method.method_key == "card_mir"
    assert not hasattr(method, "card_brand_scope")


@pytest.mark.parametrize(
    ("provider", "legacy_key", "canonical_key"),
    [
        ("cispay", "mir_card", "card_mir"),
        ("cispay", "card", "card_mir"),
        ("platega", "ru_card", "card_mir"),
        ("rollypay", "mir_card", "card_mir"),
        ("rollypay", "card", "card_mir"),
    ],
)
async def test_admin_create_accepts_legacy_method_keys_and_stores_canonical(
    db, provider, legacy_key, canonical_key
):
    method = await _create_method(db, provider, legacy_key)

    assert method.method_key == canonical_key


@pytest.mark.parametrize(
    ("values", "detail"),
    [
        ({"provider": "unknown", "method_key": "crypto"}, "invalid_payment_method_provider"),
        ({"provider": "stars", "method_key": "crypto"}, "invalid_payment_method_provider"),
        ({"provider": "platega", "method_key": "unknown"}, "invalid_payment_method_key"),
        ({"provider": "platega", "method_key": "sbp", "min_amount_rub": -1}, "invalid_payment_method_amount"),
        ({"provider": "platega", "method_key": "sbp", "markup_percent": Decimal("1000")}, "invalid_payment_method_markup"),
        ({"provider": "platega", "method_key": "sbp", "rate_to_rub": Decimal("1")}, "invalid_stars_rate"),
        ({"provider": "stars", "method_key": "stars", "rate_to_rub": Decimal("0")}, "invalid_stars_rate"),
    ],
)
async def test_admin_create_rejects_invalid_payment_method_values(db, values, detail):
    defaults = {
        "provider": "platega",
        "method_key": "sbp",
        "min_amount_rub": 100,
        "markup_percent": Decimal("0"),
    }
    defaults.update(values)

    with pytest.raises(HTTPException) as exc_info:
        await create_admin_payment_method(AdminPaymentMethodCreate(**defaults), db=db)

    assert exc_info.value.status_code == 422
    assert exc_info.value.detail == detail


async def test_duplicate_payment_method_pair_returns_conflict(db):
    await _create_method(db, "platega", "sbp")

    with pytest.raises(HTTPException) as exc_info:
        await _create_method(db, "platega", "sbp")

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "duplicate_payment_method"


async def test_switching_crypto_provider_creates_heleket_option(db):
    method = await _create_method(db, "platega", "crypto")

    updated = await update_admin_payment_method(
        method.id,
        AdminPaymentMethodUpdate(provider="heleket"),
        db=db,
    )

    assert updated.provider == "heleket"
    assert [option.option_key for option in updated.options] == ["USDT"]


async def test_switching_crypto_provider_rejects_duplicate_pair(db):
    await _create_method(db, "platega", "crypto")
    heleket = await _create_method(db, "heleket", "crypto")

    with pytest.raises(HTTPException) as exc_info:
        await update_admin_payment_method(
            heleket.id,
            AdminPaymentMethodUpdate(provider="platega"),
            db=db,
        )

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "duplicate_payment_method"


async def test_payment_method_order_is_persisted_and_returned_in_order(db):
    first = await _create_method(db, "platega", "sbp")
    second = await _create_method(db, "platega", "card_mir")
    third = await _create_method(db, "stars", "stars", min_amount_rub=0, markup_percent=Decimal("0"))

    ordered = await reorder_admin_payment_methods(
        AdminPaymentMethodOrder(method_ids=[third.id, first.id, second.id]),
        db=db,
    )

    assert [method.id for method in ordered] == [third.id, first.id, second.id]
    assert [method.id for method in await list_admin_payment_methods(db=db)] == [third.id, first.id, second.id]


async def test_payment_method_order_rejects_unknown_and_stale_lists_atomically(db):
    first = await _create_method(db, "platega", "sbp")
    second = await _create_method(db, "platega", "card_mir")
    before = [method.id for method in await list_admin_payment_methods(db=db)]

    with pytest.raises(HTTPException) as unknown_info:
        await reorder_admin_payment_methods(
            AdminPaymentMethodOrder(method_ids=[first.id, 999999]),
            db=db,
        )
    assert unknown_info.value.status_code == 404
    assert unknown_info.value.detail == "payment_method_not_found"

    with pytest.raises(HTTPException) as stale_info:
        await reorder_admin_payment_methods(
            AdminPaymentMethodOrder(method_ids=[first.id, first.id]),
            db=db,
        )
    assert stale_info.value.status_code == 409
    assert stale_info.value.detail == "stale_payment_method_order"
    assert [method.id for method in await list_admin_payment_methods(db=db)] == before
    assert second.id in before


async def _make_shortfall_fixture(db, make_user, provider: str, *, with_option: bool = False):
    from tests.test_payment_methods import _make_plan_and_period

    plan, period = await _make_plan_and_period(db, price=Decimal("300.00"))
    user = await make_user(telegram_id=930000001, balance=Decimal("50.00"))
    method = PaymentMethod(
        provider=provider,
        method_key="crypto",
        display_name_ru="Crypto",
        display_name_en="Crypto",
        enabled=True,
        scope="site",
        priority=0,
        min_amount_rub=100,
        markup_percent=Decimal("0"),
    )
    db.add(method)
    await db.flush()
    if with_option:
        db.add(
            PaymentMethodOption(
                payment_method_id=method.id,
                option_key="USDT:TRC20",
                display_name="USDT (TRC20)",
                enabled=True,
                min_amount_rub=100,
                markup_percent=Decimal("2.5"),
            )
        )
    await db.commit()
    return plan, period, user


async def test_shortfall_selects_platega_crypto_without_heleket_fallback(db, make_user, monkeypatch):
    plan, period, user = await _make_shortfall_fixture(db, make_user, "platega")
    heleket = PaymentMethod(
        provider="heleket",
        method_key="crypto",
        display_name_ru="Heleket Crypto",
        display_name_en="Heleket Crypto",
        enabled=True,
        scope="site",
        priority=0,
        min_amount_rub=100,
        markup_percent=Decimal("0"),
    )
    db.add(heleket)
    await db.commit()
    calls = []

    async def fake_platega(db, payment, **kwargs):
        calls.append(("platega", kwargs["method_id"]))
        db.add(payment)
        await db.flush()
        payment.payment_url = "https://platega.example/tx"
        await db.commit()
        return {
            "url": payment.payment_url,
            "transaction_id": "tx-platega",
            "qr_data": None,
            "method_id": kwargs["method_id"],
            "method_name": "CRYPTO",
            "rub_amount": float(payment.amount),
            "display_amount": 1.0,
            "display_currency": "USDT",
            "markup_percent": kwargs["markup_pct"],
        }

    async def fail_heleket(*args, **kwargs):
        raise AssertionError("shortfall selected Heleket unexpectedly")

    monkeypatch.setattr(payment_invoice, "create_platega_invoice", fake_platega)
    monkeypatch.setattr(payment_invoice, "create_heleket_invoice", fail_heleket)
    monkeypatch.setattr(health, "remnawave_online", True)

    response = await purchase_me_subscription_topup_shortfall(
        CabinetShortfallTopupRequest(
            plan_id=plan.id,
            period_id=period.id,
            payment_method="crypto",
            payment_provider="platega",
        ),
        session={"user_id": user.id},
        db=db,
    )

    assert calls == [("platega", 13)]
    assert response.provider == "platega"
    assert response.method_key == "crypto"

    payment = await db.scalar(select(Payment).where(Payment.id == response.payment_id))
    assert payment is not None
    assert payment.provider == "platega"


async def test_shortfall_heleket_lets_the_payer_choose_the_network(db, make_user, monkeypatch):
    plan, period, user = await _make_shortfall_fixture(db, make_user, "heleket", with_option=True)
    calls = []

    async def fake_heleket(db, payment, **kwargs):
        calls.append((kwargs["currency"], kwargs["networks"]))
        db.add(payment)
        await db.flush()
        payment.payment_url = "https://heleket.example/order"
        await db.commit()
        return {
            "url": payment.payment_url,
            "display_amount": 1.0,
            "markup_percent": kwargs["markup_pct"],
            "qr_data": None,
        }

    monkeypatch.setattr(payment_invoice, "create_heleket_invoice", fake_heleket)
    monkeypatch.setattr(health, "remnawave_online", True)

    response = await purchase_me_subscription_topup_shortfall(
        CabinetShortfallTopupRequest(
            plan_id=plan.id,
            period_id=period.id,
            payment_method="crypto",
            payment_provider="heleket",
        ),
        session={"user_id": user.id},
        db=db,
    )

    assert calls == [("USDT", ["tron"])]
    assert response.provider == "heleket"
    assert response.currency == "USDT"
