import asyncio
import base64
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.v1.admin_integrations import (
    AdminS3SettingsUpdate,
    AdminTelegramSettingsUpdate,
    update_admin_s3_settings,
    update_admin_telegram_settings,
)
from app.api.v1.admin_payment_providers import AdminPaymentProviderUpdate, update_admin_payment_provider
from app.config import settings
from app.models import (
    AdminIntegrationSettings,
    ApplicationSecret,
    AuthProviderSetting,
    PaymentProviderSettings,
)
from app.services.payment_provider_settings import (
    DEFAULT_TEMPLATES,
    default_snapshot,
    localized_description,
    validate_template,
)
from app.services.runtime_settings import _ENV_SECRET_MAP, refresh_runtime_settings
from app.services.secret_encryption import ALL_SECRET_CATEGORIES, SecretCategory, decrypt_secret, encrypt_secret
from app.services.secret_store import set_secret


def _key(byte: int) -> str:
    return base64.b64encode(bytes([byte]) * 32).decode()


async def test_secret_ciphertext_is_bound_to_its_category(monkeypatch):
    monkeypatch.setattr(settings, "app_encryption_key_telegram", _key(1))
    monkeypatch.setattr(settings, "app_encryption_key_payments", _key(2))

    ciphertext = encrypt_secret("telegram-value", SecretCategory.TELEGRAM)
    assert decrypt_secret(ciphertext, SecretCategory.TELEGRAM) == "telegram-value"
    with pytest.raises(ValueError, match="category mismatch"):
        decrypt_secret(ciphertext, SecretCategory.PAYMENTS)


async def test_platega_default_description_uses_database_user_number(make_user):
    user = await make_user(language_code="en")
    description = localized_description(default_snapshot("platega"), "topup", user)
    assert description == f"Account balance top-up: {user.id}"


async def test_platega_default_subscription_description_uses_tariff_wording(make_user):
    user = await make_user(language_code="ru")
    description = localized_description(default_snapshot("platega"), "subscription", user)
    assert description == f"Оплата тарифа аккаунта: {user.id}"


async def test_platega_description_uses_the_user_locale_and_identity(make_user):
    user = await make_user(language_code="en", telegram_id=None, username="alice")
    snapshot = default_snapshot("platega")
    snapshot = snapshot.__class__(
        provider=snapshot.provider,
        webhook_path=snapshot.webhook_path,
        subscription_templates={"ru": "RU {db_number}", "en": "EN {email} {telegram_username}"},
        topup_templates=snapshot.topup_templates,
        stars_to_rub_rate=snapshot.stars_to_rub_rate,
    )
    assert localized_description(snapshot, "subscription", user, "alice@example.com") == "EN alice@example.com alice"


def test_payment_template_rejects_unknown_placeholders():
    with pytest.raises(ValueError, match="unknown_payment_description_placeholder"):
        validate_template("Payment {password}")


async def test_admin_s3_settings_store_credentials_without_returning_them(db, make_user, monkeypatch):
    monkeypatch.setattr(settings, "app_encryption_key_storage", _key(3))
    admin = await make_user(telegram_id=910000001)

    output = await update_admin_s3_settings(
        AdminS3SettingsUpdate(
            enabled=True,
            url="https://s3.example.test",
            bucket="backups",
            access_key="access-value",
            secret_key="secret-value",
            backup_password="backup-password",
        ),
        db=db,
        session={"user_id": admin.id},
    )

    assert output.status == "ready"
    assert output.backup_password_configured is True
    assert not hasattr(output, "access_key")
    access = await db.get(ApplicationSecret, "s3_backup_access")
    secret = await db.get(ApplicationSecret, "s3_backup_secret")
    backup_password = await db.get(ApplicationSecret, "database_backup_password")
    assert access and access.ciphertext and "access-value" not in access.ciphertext
    assert secret and secret.ciphertext and "secret-value" not in secret.ciphertext
    assert backup_password and backup_password.ciphertext and "backup-password" not in backup_password.ciphertext


async def test_admin_telegram_settings_store_the_technical_token(monkeypatch, db, make_user):
    monkeypatch.setattr(settings, "app_encryption_key_telegram", _key(4))

    async def no_username(_bot):
        return None

    monkeypatch.setattr("app.api.v1.admin_integrations.telegram_bots.get_bot_username", no_username)
    admin = await make_user(telegram_id=910000002)

    output = await update_admin_telegram_settings(
        AdminTelegramSettingsUpdate(technical_bot_token="123456:technical"),
        db=db,
        session={"user_id": admin.id},
    )

    assert output.technical_bot_configured is True
    row = await db.get(ApplicationSecret, "technical_bot_token")
    assert row and row.ciphertext and "123456:technical" not in row.ciphertext


async def test_admin_payment_provider_settings_store_provider_credentials(monkeypatch, db, make_user):
    monkeypatch.setattr(settings, "app_encryption_key_payments", _key(5))
    admin = await make_user(telegram_id=910000003)

    output = await update_admin_payment_provider(
        "platega",
        AdminPaymentProviderUpdate(
            merchant_id="merchant-value",
            api_key="api-value",
            description_subscription_en="Subscription {db_number}",
        ),
        db=db,
        session={"user_id": admin.id},
    )

    assert output.merchant_id_configured is True
    assert output.api_key_configured is True
    assert output.description_subscription_en == "Subscription {db_number}"
    assert await db.get(PaymentProviderSettings, "platega") is not None


async def test_startup_mirrors_the_env_jwt_secret_over_a_different_stored_one(monkeypatch, db):
    _isolate_runtime_settings(monkeypatch)
    await set_secret(db, "jwt_secret", SecretCategory.SESSION, "generated-secret-" + "g" * 32)
    await db.commit()
    shared = "frontend-shared-secret-" + "s" * 32
    monkeypatch.setattr(settings, "jwt_secret", shared)

    await refresh_runtime_settings(db)

    row = await db.get(ApplicationSecret, "jwt_secret", populate_existing=True)
    assert decrypt_secret(row.ciphertext, SecretCategory.SESSION) == shared
    assert settings.jwt_secret == shared


async def test_runtime_refresh_never_replaces_the_env_jwt_secret(monkeypatch, db):
    _isolate_runtime_settings(monkeypatch)
    await set_secret(db, "jwt_secret", SecretCategory.SESSION, "generated-secret-" + "g" * 32)
    await db.commit()
    shared = "frontend-shared-secret-" + "s" * 32
    monkeypatch.setattr(settings, "jwt_secret", shared)

    await refresh_runtime_settings(db, import_legacy=False)

    assert settings.jwt_secret == shared


@pytest.mark.parametrize("value", ["", "change_me_jwt_secret_min_32_chars", "short-secret"])
async def test_an_invalid_env_jwt_secret_is_never_stored(monkeypatch, db, value):
    _isolate_runtime_settings(monkeypatch)
    monkeypatch.setattr(settings, "jwt_secret", value)

    await refresh_runtime_settings(db)

    assert await db.get(ApplicationSecret, "jwt_secret") is None


async def test_payment_webhook_paths_cannot_collide(db, make_user):
    admin = await make_user(telegram_id=910000004)

    with pytest.raises(HTTPException) as exc_info:
        await update_admin_payment_provider(
            "platega",
            AdminPaymentProviderUpdate(webhook_path="/api/heleket"),
            db=db,
            session={"user_id": admin.id},
        )

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "duplicate_payment_webhook_path"


_RUNTIME_SETTING_NAMES = (
    "remnawave_url",
    "s3_backup_enabled",
    "s3_backup_url",
    "s3_backup_bucket",
    "s3_backup_bucket_dir",
    "s3_backup_region",
    "platega_webhook_path",
    "platega_description_subscription",
    "platega_description_topup",
    "heleket_webhook_path",
    "stars_to_rub_rate",
)


_LEGACY_JWT = "legacy-session-secret-" + "x" * 32


def _isolate_runtime_settings(monkeypatch) -> None:
    for index, category in enumerate(ALL_SECRET_CATEGORIES, start=10):
        monkeypatch.setattr(settings, f"app_encryption_key_{category}", _key(index))
    for name in _RUNTIME_SETTING_NAMES:
        monkeypatch.setattr(settings, name, getattr(settings, name))
    for _name, _category, setting_name in _ENV_SECRET_MAP:
        monkeypatch.setattr(settings, setting_name, "")
    monkeypatch.setattr(settings, "s3_backup_url", "")
    monkeypatch.setattr(settings, "s3_backup_bucket", "")
    monkeypatch.setattr(settings, "s3_backup_enabled", False)
    monkeypatch.setattr(settings, "jwt_secret", _LEGACY_JWT)


async def _seed_migration_defaults(db, *, updated_by_user_id=None) -> None:
    db.add(AdminIntegrationSettings(
        id=1, s3_enabled=False, s3_bucket_dir="ttxvpn-backup", s3_region="us-east-1",
        updated_by_user_id=updated_by_user_id,
    ))
    db.add(PaymentProviderSettings(
        provider="heleket", webhook_path="/api/heleket", updated_by_user_id=updated_by_user_id,
    ))
    db.add(PaymentProviderSettings(
        provider="platega",
        webhook_path="/api/platega",
        description_subscription_ru=DEFAULT_TEMPLATES["subscription"]["ru"],
        description_topup_ru=DEFAULT_TEMPLATES["topup"]["ru"],
        updated_by_user_id=updated_by_user_id,
    ))
    db.add(PaymentProviderSettings(
        provider="stars", webhook_path="", stars_to_rub_rate=Decimal("1.0"),
        updated_by_user_id=updated_by_user_id,
    ))
    await db.commit()


def _use_production_legacy_values(monkeypatch) -> None:
    monkeypatch.setattr(settings, "s3_backup_bucket_dir", "prod-dumps")
    monkeypatch.setattr(settings, "s3_backup_region", "ru-1")
    monkeypatch.setattr(settings, "heleket_webhook_path", "/api/pay/heleket")
    monkeypatch.setattr(settings, "platega_description_subscription", "Подписка {telegram_id}")
    monkeypatch.setattr(settings, "platega_description_topup", "Пополнения баланса аккаунта: {telegram_id}")
    monkeypatch.setattr(settings, "stars_to_rub_rate", 1.35)


async def test_legacy_provider_env_fields_are_not_imported(db):
    injected = ("google_client_id", "google_client_secret")
    for name, value in zip(injected, ("env-client-id", "env-client-secret")):
        object.__setattr__(settings, name, value)
    try:
        await refresh_runtime_settings(db)
        assert await db.scalar(select(AuthProviderSetting)) is None
    finally:
        for name in injected:
            try:
                object.__delattr__(settings, name)
            except AttributeError:
                pass


async def test_legacy_backup_environment_is_not_imported(monkeypatch, db):
    _isolate_runtime_settings(monkeypatch)
    monkeypatch.setattr(settings, "s3_backup_enabled", True)
    monkeypatch.setattr(settings, "s3_backup_url", "https://s3.invalid")
    monkeypatch.setattr(settings, "s3_backup_bucket", "ignored-bucket")
    monkeypatch.setattr(settings, "s3_backup_access", "ignored-access")
    monkeypatch.setattr(settings, "s3_backup_secret", "ignored-secret")
    monkeypatch.setattr(settings, "database_backup_password", "ignored-password")
    await refresh_runtime_settings(db)
    integration = await db.get(AdminIntegrationSettings, 1)
    assert not integration.s3_enabled and not integration.s3_bucket
    for name in ("s3_backup_access", "s3_backup_secret", "database_backup_password"):
        assert await db.get(ApplicationSecret, name) is None


async def test_legacy_values_replace_untouched_migration_defaults(monkeypatch, db):
    _isolate_runtime_settings(monkeypatch)
    await _seed_migration_defaults(db)
    _use_production_legacy_values(monkeypatch)

    await refresh_runtime_settings(db)

    integration = await db.get(AdminIntegrationSettings, 1, populate_existing=True)
    heleket = await db.get(PaymentProviderSettings, "heleket", populate_existing=True)
    platega = await db.get(PaymentProviderSettings, "platega", populate_existing=True)
    stars = await db.get(PaymentProviderSettings, "stars", populate_existing=True)
    assert (integration.s3_bucket_dir, integration.s3_region) == ("ttxvpn-backup", "us-east-1")
    assert heleket.webhook_path == "/api/pay/heleket"
    assert platega.webhook_path == "/api/platega"
    assert platega.description_subscription_ru == "Подписка {telegram_id}"
    assert platega.description_topup_ru == DEFAULT_TEMPLATES["topup"]["ru"]
    assert stars.stars_to_rub_rate == Decimal("1.35")


async def test_administrator_values_are_never_replaced_by_legacy_values(monkeypatch, db, make_user):
    _isolate_runtime_settings(monkeypatch)
    admin = await make_user(telegram_id=910000011)
    await _seed_migration_defaults(db, updated_by_user_id=admin.id)
    _use_production_legacy_values(monkeypatch)

    await refresh_runtime_settings(db)

    integration = await db.get(AdminIntegrationSettings, 1, populate_existing=True)
    heleket = await db.get(PaymentProviderSettings, "heleket", populate_existing=True)
    platega = await db.get(PaymentProviderSettings, "platega", populate_existing=True)
    stars = await db.get(PaymentProviderSettings, "stars", populate_existing=True)
    assert (integration.s3_bucket_dir, integration.s3_region) == ("ttxvpn-backup", "us-east-1")
    assert heleket.webhook_path == "/api/heleket"
    assert platega.description_subscription_ru == DEFAULT_TEMPLATES["subscription"]["ru"]
    assert stars.stars_to_rub_rate == Decimal("1.0")


async def test_concurrent_startups_import_legacy_configuration_once(monkeypatch, db):
    _isolate_runtime_settings(monkeypatch)
    legacy_jwt = _LEGACY_JWT
    monkeypatch.setattr(settings, "platega_api_key", "legacy-platega-key")
    monkeypatch.setattr(settings, "remnawave_url", "https://panel.example.test")

    sessions = async_sessionmaker(db.bind, expire_on_commit=False, class_=AsyncSession)

    async def _start_worker():
        async with sessions() as session:
            await refresh_runtime_settings(session)

    await asyncio.gather(*(_start_worker() for _ in range(4)))

    names = sorted((await db.execute(select(ApplicationSecret.name))).scalars().all())
    assert names == ["jwt_secret", "platega_api_key"]
    row = await db.get(ApplicationSecret, "jwt_secret")
    assert decrypt_secret(row.ciphertext, SecretCategory.SESSION) == legacy_jwt
    assert settings.jwt_secret == legacy_jwt
