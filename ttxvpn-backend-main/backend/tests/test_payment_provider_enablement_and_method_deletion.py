from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.v1.admin_payment_methods import (
    AdminPaymentMethodCreate,
    AdminPaymentMethodUpdate,
    create_admin_payment_method,
    delete_admin_payment_method,
    list_admin_payment_methods,
    update_admin_payment_method,
)
from app.api.v1.admin_payment_providers import (
    AdminPaymentProviderUpdate,
    get_admin_payment_provider,
    list_admin_payment_providers,
    update_admin_payment_provider,
)
from app.config import settings
from app.models import Payment, PaymentMethod, PaymentMethodOption, PaymentProviderSettings
from app.services.payment_provider_settings import require_provider_enabled
from app.services import telegram_auth


def _admin_session(admin) -> dict:
    return {"user_id": admin.id}


async def test_provider_enablement_defaults_true_and_toggle_cascades_across_scopes(db, make_user):
    admin = await make_user(telegram_id=930000101)
    site_method = await create_admin_payment_method(
        AdminPaymentMethodCreate(
            provider="moxin", method_key="sbp", min_amount_rub=100,
            markup_percent=Decimal("0"), scope="site",
        ),
        db=db,
    )
    bot_method = PaymentMethod(
        provider="moxin", method_key="crypto", display_name_ru="Crypto",
        display_name_en="Crypto", enabled=True, scope="bot", priority=10,
        min_amount_rub=100, markup_percent=Decimal("0"),
    )
    other_provider_method = PaymentMethod(
        provider="platega", method_key="sbp", display_name_ru="SBP",
        display_name_en="SBP", enabled=True, scope="both", priority=11,
        min_amount_rub=100, markup_percent=Decimal("0"),
    )
    db.add_all([bot_method, other_provider_method])
    await db.commit()

    created = await update_admin_payment_provider(
        "moxin",
        AdminPaymentProviderUpdate(description_topup_en="Balance top-up"),
        db=db,
        session=_admin_session(admin),
    )
    assert created.enabled is True
    assert (await get_admin_payment_provider("moxin", db=db)).enabled is True
    assert next(p for p in await list_admin_payment_providers(db=db) if p.provider == "moxin").enabled is True
    assert (await db.get(PaymentProviderSettings, "moxin")).enabled is True

    disabled = await update_admin_payment_provider(
        "moxin", AdminPaymentProviderUpdate(enabled=False), db=db,
        session=_admin_session(admin),
    )
    assert disabled.enabled is False
    await db.refresh(site_method)
    await db.refresh(bot_method)
    await db.refresh(other_provider_method)
    assert site_method.enabled is False
    assert bot_method.enabled is False
    assert other_provider_method.enabled is True

    await update_admin_payment_provider(
        "platega", AdminPaymentProviderUpdate(enabled=False), db=db,
        session=_admin_session(admin),
    )
    moved = await update_admin_payment_method(
        bot_method.id,
        AdminPaymentMethodUpdate(provider="platega", enabled=True),
        db=db,
    )
    assert moved.provider == "platega"
    assert moved.enabled is False

    created_while_disabled = await create_admin_payment_method(
        AdminPaymentMethodCreate(
            provider="moxin", method_key="crypto", min_amount_rub=100,
            markup_percent=Decimal("0"), scope="bot",
        ),
        db=db,
    )
    assert created_while_disabled.enabled is False

    enabled = await update_admin_payment_provider(
        "moxin", AdminPaymentProviderUpdate(enabled=True), db=db,
        session=_admin_session(admin),
    )
    assert enabled.enabled is True
    assert all(method.enabled for method in await db.scalars(
        select(PaymentMethod).where(PaymentMethod.provider == "moxin")
    ))


async def test_disabled_provider_rejects_initiation_but_existing_completed_payment_remains_checkable(
    db, make_user,
):
    db.add(PaymentProviderSettings(provider="platega", enabled=False, webhook_path="/api/platega"))
    user = await make_user(telegram_id=930000102)
    completed = Payment(
        user_id=user.id, amount=Decimal("100.00"), currency="RUB", provider="platega",
        external_id="already-settled", status="completed", payment_type="balance",
        payment_method="sbp",
    )
    db.add(completed)
    await db.commit()

    with pytest.raises(HTTPException) as exc_info:
        await require_provider_enabled(db, "platega")
    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "payment_provider_disabled"

    from app.services.payment_invoice import check_payment_status

    status = await check_payment_status(db, completed)
    assert status.status == "completed"


async def test_provider_enabled_is_present_in_admin_get_list_and_patch_responses(
    client, cabinet_auth, make_user, monkeypatch,
):
    admin = await make_user(telegram_id=930000105)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    telegram_auth.parse_owner_id.cache_clear()
    headers = cabinet_auth(admin)

    single = await client.get("/api/admin/payment-providers/heleket", headers=headers)
    assert single.status_code == 200
    assert single.json()["enabled"] is True

    listed = await client.get("/api/admin/payment-providers", headers=headers)
    assert listed.status_code == 200
    assert all(provider["enabled"] == (provider["provider"] != "rollypay") for provider in listed.json())

    first_patch = await client.patch(
        "/api/admin/payment-providers/platega",
        json={"description_topup_en": "Top up"},
        headers=headers,
    )
    assert first_patch.status_code == 200
    assert first_patch.json()["enabled"] is True

    disabled = await client.patch(
        "/api/admin/payment-providers/platega", json={"enabled": False}, headers=headers,
    )
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False
    assert next(
        provider for provider in (await client.get("/api/admin/payment-providers", headers=headers)).json()
        if provider["provider"] == "platega"
    )["enabled"] is False
    telegram_auth.parse_owner_id.cache_clear()


async def test_admin_delete_removes_method_options_reindexes_and_keeps_payment_history(db, make_user):
    user = await make_user(telegram_id=930000103)
    first = await create_admin_payment_method(
        AdminPaymentMethodCreate(
            provider="heleket", method_key="crypto", min_amount_rub=100,
            markup_percent=Decimal("1.00"),
        ),
        db=db,
    )
    second = await create_admin_payment_method(
        AdminPaymentMethodCreate(
            provider="platega", method_key="sbp", min_amount_rub=100,
            markup_percent=Decimal("0"), enabled=False,
        ),
        db=db,
    )
    payment = Payment(
        user_id=user.id, amount=Decimal("250.00"), currency="USDT", provider="heleket",
        external_id="historical-payment", status="completed", payment_type="subscription",
        payment_method="crypto",
    )
    db.add(payment)
    await db.commit()

    await delete_admin_payment_method(first.id, db=db)

    assert await db.get(PaymentMethod, first.id) is None
    assert await db.scalar(
        select(PaymentMethodOption.id).where(PaymentMethodOption.payment_method_id == first.id)
    ) is None
    assert await db.get(Payment, payment.id) is not None
    remaining = await list_admin_payment_methods(db=db)
    assert [(method.id, method.enabled, method.priority) for method in remaining] == [
        (second.id, False, 0),
    ]

    await delete_admin_payment_method(second.id, db=db)
    assert await list_admin_payment_methods(db=db) == []


async def test_admin_delete_http_contract_returns_empty_204_and_not_found_404(
    client, cabinet_auth, make_user, monkeypatch,
):
    admin = await make_user(telegram_id=930000104)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    telegram_auth.parse_owner_id.cache_clear()
    headers = cabinet_auth(admin)
    created = await client.post(
        "/api/admin/payment-methods",
        json={
            "provider": "platega", "method_key": "sbp", "min_amount_rub": 100,
            "markup_percent": "0",
        },
        headers=headers,
    )
    assert created.status_code == 200
    method_id = created.json()["id"]
    assert created.json()["delete_supported"] is True
    updated = await client.patch(
        f"/api/admin/payment-methods/{method_id}",
        json={"display_name_en": "Updated SBP"},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["delete_supported"] is True
    reordered = await client.patch(
        "/api/admin/payment-methods/order", json={"method_ids": [method_id]}, headers=headers,
    )
    assert reordered.status_code == 200
    assert reordered.json()[0]["delete_supported"] is True
    assert all(item["delete_supported"] is True for item in (await client.get(
        "/api/admin/payment-methods", headers=headers
    )).json())

    deleted = await client.delete(f"/api/admin/payment-methods/{method_id}", headers=headers)
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert (await client.get("/api/admin/payment-methods", headers=headers)).json() == []

    missing = await client.delete("/api/admin/payment-methods/999999", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["detail"] == "payment_method_not_found"
    telegram_auth.parse_owner_id.cache_clear()


async def test_rollypay_credentials_are_write_only_and_enablement_requires_webhook(
    client, cabinet_auth, make_user, monkeypatch,
):
    admin = await make_user(telegram_id=930000302)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    telegram_auth.parse_owner_id.cache_clear()
    headers = cabinet_auth(admin)
    path = "/api/admin/payment-providers/rollypay"

    saved = await client.patch(path, headers=headers, json={
        "api_key": "rpk_test_only",
        "webhook_secret": "rollypay_test_secret",
    })
    assert saved.status_code == 200
    assert saved.json()["api_key_configured"]
    assert saved.json()["webhook_secret_configured"]
    assert not saved.json()["enabled"]
    assert "rpk_test_only" not in saved.text
    assert "rollypay_test_secret" not in saved.text

    from app.services import rollypay

    async def create_invoice(_client, api_key, order_id, amount, *, test, callback_url, return_url):
        assert api_key == "rpk_test_only"
        assert order_id.startswith("prisma_sandbox_")
        assert str(amount) == "100.00"
        assert test is True
        return rollypay.Invoice("pay_sandbox", "https://pay.rollypay.io/pay/tok_sandbox")

    monkeypatch.setattr(rollypay, "create_invoice", create_invoice)
    sandbox = await client.post(f"{path}/sandbox-invoice", headers=headers)
    assert sandbox.status_code == 200
    assert sandbox.json()["payment_id"] == "pay_sandbox"

    from dataclasses import replace

    from app.api.v1 import admin_payment_providers
    from app.services.payment_settings import default_payment_settings

    snapshot = default_payment_settings()

    async def configured_payment_settings(_db):
        return snapshot

    monkeypatch.setattr(admin_payment_providers, "get_payment_settings", configured_payment_settings)
    enabled = await client.patch(path, headers=headers, json={"enabled": True})
    assert enabled.status_code == 422
    assert enabled.json()["detail"] == "rollypay_webhook_url_not_configured"

    snapshot = replace(snapshot, webhook_base_url="https://hooks.example.test")
    enabled = await client.patch(path, headers=headers, json={"enabled": True})
    assert enabled.status_code == 200
    assert enabled.json()["enabled"] is True
