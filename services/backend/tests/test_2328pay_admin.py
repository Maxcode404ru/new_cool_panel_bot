from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.v1.admin_payment_methods import (
    AdminPaymentMethodCreate,
    AdminPaymentMethodUpdate,
    create_admin_payment_method,
    update_admin_payment_method,
)
from app.api.v1.admin_payment_providers import (
    AdminPaymentProviderUpdate,
    list_admin_payment_providers,
    update_admin_payment_provider,
)
from app.models import ApplicationSecret, PaymentMethod
from app.services import telegram_auth
from app.services.secret_encryption import SecretCategory, decrypt_secret
from app.services.secret_store import get_secret

PROJECT_UUID = "d27a6b44-50a8-4e27-a908-d7e9d16e68e1"
API_KEY = "2328-admin-api-key-test"


async def _admin_headers(make_user, cabinet_auth, monkeypatch):
    admin = await make_user(telegram_id=500232880)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda _: True)
    return cabinet_auth(admin)


async def test_admin_provider_list_includes_2328pay_and_cispay_when_unconfigured(db):
    providers = await list_admin_payment_providers(db=db)

    assert [provider.provider for provider in providers] == [
        "heleket",
        "platega",
        "moxin",
        "2328pay",
        "cispay",
        "anore",
        "rollypay",
        "stars",
    ]
    pay2328_provider = next(provider for provider in providers if provider.provider == "2328pay")
    assert pay2328_provider.ready is False
    assert pay2328_provider.payment_timeout_minutes == 60
    assert not pay2328_provider.merchant_id_configured
    assert not pay2328_provider.api_key_configured
    cispay_provider = next(provider for provider in providers if provider.provider == "cispay")
    assert cispay_provider.ready is False
    assert not cispay_provider.merchant_id_configured
    assert not cispay_provider.api_key_configured


async def test_static_2328pay_webhook_path_stays_reserved_after_provider_moves(db, make_user):
    actor = await make_user()
    session = {"user_id": actor.id}
    await update_admin_payment_provider(
        "2328pay",
        AdminPaymentProviderUpdate(webhook_path="/api/custom/2328pay"),
        db=db,
        session=session,
    )

    with pytest.raises(HTTPException) as exc:
        await update_admin_payment_provider(
            "platega",
            AdminPaymentProviderUpdate(webhook_path="/api/2328pay"),
            db=db,
            session=session,
        )

    assert exc.value.status_code == 409
    assert exc.value.detail == "duplicate_payment_webhook_path"
    await db.rollback()


async def test_2328pay_credentials_are_encrypted_write_only_clearable_and_omittable(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch)
    response = await client.patch(
        "/api/admin/payment-providers/2328pay",
        json={
            "merchant_id": PROJECT_UUID,
            "api_key": API_KEY,
            "payment_timeout_minutes": 120,
        },
        headers=headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider"] == "2328pay"
    assert body["ready"] is True
    assert body["merchant_id_configured"] is True
    assert body["api_key_configured"] is True
    assert body["payment_timeout_minutes"] == 120
    serialized = response.text
    assert PROJECT_UUID not in serialized
    assert API_KEY not in serialized

    for name, value in (
        ("2328pay_merchant_id", PROJECT_UUID),
        ("2328pay_api_key", API_KEY),
    ):
        row = await db.get(ApplicationSecret, name)
        assert row is not None
        assert row.category == SecretCategory.PAYMENTS
        assert value not in row.ciphertext
        assert decrypt_secret(row.ciphertext, SecretCategory.PAYMENTS) == value

    omitted = await client.patch(
        "/api/admin/payment-providers/2328pay",
        json={"payment_timeout_minutes": 180},
        headers=headers,
    )
    assert omitted.status_code == 200, omitted.text
    assert omitted.json()["ready"] is True
    assert omitted.json()["merchant_id_configured"] is True
    assert omitted.json()["api_key_configured"] is True
    assert omitted.json()["payment_timeout_minutes"] == 180
    credentials = await get_secret(db, "2328pay_merchant_id", SecretCategory.PAYMENTS)
    assert credentials == PROJECT_UUID
    assert await get_secret(db, "2328pay_api_key", SecretCategory.PAYMENTS) == API_KEY

    cleared = await client.patch(
        "/api/admin/payment-providers/2328pay",
        json={"merchant_id": "", "api_key": ""},
        headers=headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["ready"] is False
    assert cleared.json()["merchant_id_configured"] is False
    assert cleared.json()["api_key_configured"] is False
    assert PROJECT_UUID not in cleared.text
    assert API_KEY not in cleared.text

    for name in ("2328pay_merchant_id", "2328pay_api_key"):
        row = await db.get(ApplicationSecret, name)
        assert row.ciphertext is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("merchant_id", "not-a-project-uuid"),
        ("api_key", "key with spaces"),
        ("api_key", "ключ"),
    ],
)
async def test_2328pay_rejects_invalid_credentials_without_echoing_them(
    client, make_user, cabinet_auth, monkeypatch, field, value,
):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch)

    response = await client.patch(
        "/api/admin/payment-providers/2328pay",
        json={field: value},
        headers=headers,
    )

    assert response.status_code == 422
    assert value not in response.text


async def test_2328pay_rejects_payment_timeout_above_24_hours(client, make_user, cabinet_auth, monkeypatch):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch)

    response = await client.patch(
        "/api/admin/payment-providers/2328pay",
        json={"payment_timeout_minutes": 1441},
        headers=headers,
    )

    assert response.status_code == 422


async def test_2328pay_allows_crypto_method_and_provider_switch_cascades_enabled_state(db, make_user):
    method = await create_admin_payment_method(
        AdminPaymentMethodCreate(
            provider="platega",
            method_key="crypto",
            min_amount_rub=100,
            markup_percent=Decimal("1.50"),
        ),
        db=db,
    )

    updated_method = await update_admin_payment_method(
        method.id,
        AdminPaymentMethodUpdate(provider="2328pay"),
        db=db,
    )

    assert updated_method.provider == "2328pay"
    assert updated_method.method_key == "crypto"
    assert updated_method.enabled is True
    assert updated_method.options == []

    with pytest.raises(HTTPException) as exc:
        await create_admin_payment_method(
            AdminPaymentMethodCreate(
                provider="2328pay",
                method_key="sbp",
                min_amount_rub=100,
                markup_percent=Decimal("0"),
            ),
            db=db,
        )
    assert exc.value.status_code == 422
    assert exc.value.detail == "invalid_payment_method_provider"

    actor = await make_user()
    await update_admin_payment_provider(
        "2328pay",
        AdminPaymentProviderUpdate(enabled=False),
        db=db,
        session={"user_id": actor.id},
    )
    await db.refresh(method)
    assert method.enabled is False

    await update_admin_payment_provider(
        "2328pay",
        AdminPaymentProviderUpdate(enabled=True),
        db=db,
        session={"user_id": actor.id},
    )
    await db.refresh(method)
    assert method.enabled is True

    stored = await db.scalar(select(PaymentMethod).where(PaymentMethod.id == method.id))
    assert stored.provider == "2328pay"
    assert stored.method_key == "crypto"
