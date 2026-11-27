import hashlib
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import text

from app.config import settings
from app.models import (
    AdminIntegrationSettings,
    AdminPaymentSettings,
    AdminReferralSettings,
    ApplicationSecret,
    AuthProviderSetting,
    PaymentProviderSettings,
)
from app.services.payment_settings import default_payment_settings, validate_webhook_base_url
from app.services.payment_provider_settings import (
    DEFAULT_TEMPLATES,
    DEFAULT_WEBHOOK_PATHS,
    validate_template,
    validate_webhook_path,
)
from app.services.referral_settings import default_referral_settings
from app.services.secret_encryption import SecretCategory, encrypt_secret
from app.services.secret_store import get_secret, import_secret_if_missing, set_secret
from app.services.telegram_auth import jwt_secret_is_valid


_ENV_SECRET_MAP = (
    ("technical_bot_token", SecretCategory.TELEGRAM, "tech_bot_token"),
    ("github_api_token", SecretCategory.INTEGRATIONS, "github_api_token"),
    ("remnawave_api_key", SecretCategory.INTEGRATIONS, "remnawave_api_key"),
    ("heleket_merchant_id", SecretCategory.PAYMENTS, "heleket_merchant_id"),
    ("heleket_api_key", SecretCategory.PAYMENTS, "heleket_api_key"),
    ("platega_merchant_id", SecretCategory.PAYMENTS, "platega_merchant_id"),
    ("platega_api_key", SecretCategory.PAYMENTS, "platega_api_key"),
    ("s3_backup_access", SecretCategory.STORAGE, "s3_backup_access"),
    ("s3_backup_secret", SecretCategory.STORAGE, "s3_backup_secret"),
    ("database_backup_password", SecretCategory.STORAGE, "database_backup_password"),
)

_BOOTSTRAP_LOCK_KEY = int.from_bytes(
    hashlib.blake2b(b"runtime_settings_bootstrap", digest_size=8).digest(),
    byteorder="big",
    signed=True,
)

_MIGRATION_S3_BUCKET_DIR = "ttxvpn-backup"
_MIGRATION_S3_REGION = "us-east-1"
_MIGRATION_STARS_RATE = Decimal("1.0")
_V120_PLATEGA_TEMPLATES = {
    "subscription": "Оплата подписки аккаунта: {telegram_id}",
    "topup": "Пополнения баланса аккаунта: {telegram_id}",
}


def _legacy_webhook_path(provider: str) -> str | None:
    value = {
        "heleket": settings.heleket_webhook_path,
        "platega": settings.platega_webhook_path,
    }.get(provider)
    if not value:
        return None
    try:
        return validate_webhook_path(value)
    except ValueError:
        return None


async def import_legacy_configuration(db) -> bool:
    changed = False
    for name, category, setting_name in _ENV_SECRET_MAP:
        value = getattr(settings, setting_name, "") or ""
        if value and not value.startswith("change_me"):
            changed = await import_secret_if_missing(db, name, category, value) or changed

    for provider in ("google", "yandex", "discord", "github"):
        client_id = getattr(settings, f"{provider}_client_id", "") or ""
        client_secret = getattr(settings, f"{provider}_client_secret", "") or ""
        if not client_id or not client_secret:
            continue
        row = await db.get(AuthProviderSetting, provider)
        if row is None:
            row = AuthProviderSetting(provider=provider, enabled=True)
            db.add(row)
            await db.flush()
            changed = True
        if not row.client_id:
            row.client_id = client_id
            changed = True
        if not row.client_secret_encrypted:
            row.client_secret_encrypted = encrypt_secret(client_secret, SecretCategory.AUTH)
            row.configured_at = row.configured_at or datetime.now(timezone.utc)
            changed = True

    integration = await db.get(AdminIntegrationSettings, 1)
    if integration is None:
        integration = AdminIntegrationSettings(id=1)
        db.add(integration)
        await db.flush()
        changed = True

    if not integration.remnawave_url and settings.remnawave_url:
        integration.remnawave_url = settings.remnawave_url
        changed = True
    untouched_integration = integration.updated_by_user_id is None
    for field, value, migration_default in (
        ("s3_url", settings.s3_backup_url, ""),
        ("s3_bucket", settings.s3_backup_bucket, ""),
        ("s3_bucket_dir", settings.s3_backup_bucket_dir, _MIGRATION_S3_BUCKET_DIR),
        ("s3_region", settings.s3_backup_region, _MIGRATION_S3_REGION),
    ):
        current = getattr(integration, field, None) or ""
        if value and value != current and (not current or (untouched_integration and current == migration_default)):
            setattr(integration, field, value)
            changed = True
    if settings.s3_backup_enabled and not integration.s3_enabled:
        integration.s3_enabled = True
        changed = True

    payment_defaults = default_payment_settings()
    payment = await db.get(AdminPaymentSettings, 1)
    if payment is None:
        payment = AdminPaymentSettings(
            id=1,
            webhook_base_url=payment_defaults.webhook_base_url,
            check_interval_minutes=payment_defaults.check_interval_minutes,
            check_max_hours=payment_defaults.check_max_hours,
            check_cooldown_seconds=payment_defaults.check_cooldown_seconds,
            recreate_cooldown_seconds=payment_defaults.recreate_cooldown_seconds,
            balance_topup_max_amount=payment_defaults.balance_topup_max_amount,
        )
        db.add(payment)
        await db.flush()
        changed = True

    if payment.updated_by_user_id is None:
        legacy_payment_values = {
            "webhook_base_url": getattr(settings, "payment_webhook_base_url", ""),
            "check_interval_minutes": getattr(settings, "payment_check_interval_minutes", None),
            "check_max_hours": getattr(settings, "payment_check_max_hours", None),
            "check_cooldown_seconds": getattr(settings, "payment_check_cooldown_seconds", None),
            "recreate_cooldown_seconds": getattr(settings, "payment_recreate_cooldown_seconds", None),
            "balance_topup_max_amount": getattr(settings, "balance_topup_max_amount", None),
        }
        payment_migration_defaults = {
            "webhook_base_url": payment_defaults.webhook_base_url,
            "check_interval_minutes": payment_defaults.check_interval_minutes,
            "check_max_hours": payment_defaults.check_max_hours,
            "check_cooldown_seconds": payment_defaults.check_cooldown_seconds,
            "recreate_cooldown_seconds": payment_defaults.recreate_cooldown_seconds,
            "balance_topup_max_amount": payment_defaults.balance_topup_max_amount,
        }
        for field, value in legacy_payment_values.items():
            if value is None or value == "":
                continue
            if field == "webhook_base_url":
                try:
                    value = validate_webhook_base_url(value)
                except ValueError:
                    continue
            current = getattr(payment, field)
            if current == value:
                continue
            if current and current != payment_migration_defaults[field]:
                continue
            setattr(payment, field, value)
            changed = True

    referral_defaults = default_referral_settings()
    referral = await db.get(AdminReferralSettings, 1)
    if referral is None:
        referral = AdminReferralSettings(
            id=1,
            cashback_percent=referral_defaults.cashback_percent,
            bonus_min_topup=referral_defaults.bonus_min_topup,
            referrer_bonus=referral_defaults.referrer_bonus,
            referred_bonus=referral_defaults.referred_bonus,
        )
        db.add(referral)
        await db.flush()
        changed = True

    if referral.updated_by_user_id is None:
        legacy_referral_values = {
            "cashback_percent": getattr(settings, "referral_cashback_percent", None),
            "bonus_min_topup": getattr(settings, "referral_bonus_min_topup", None),
            "referrer_bonus": getattr(settings, "referral_referrer_bonus", None),
            "referred_bonus": getattr(settings, "referral_referred_bonus", None),
        }
        referral_migration_defaults = {
            "cashback_percent": referral_defaults.cashback_percent,
            "bonus_min_topup": referral_defaults.bonus_min_topup,
            "referrer_bonus": referral_defaults.referrer_bonus,
            "referred_bonus": referral_defaults.referred_bonus,
        }
        for field, value in legacy_referral_values.items():
            if value is None or value == "":
                continue
            if field == "cashback_percent":
                value = Decimal(str(value))
            current = getattr(referral, field)
            if current == value:
                continue
            if current is not None and current != referral_migration_defaults[field]:
                continue
            setattr(referral, field, value)
            changed = True

    for provider in ("heleket", "platega", "moxin", "2328pay", "cispay", "stars"):
        row = await db.get(PaymentProviderSettings, provider)
        if row is None:
            row = PaymentProviderSettings(provider=provider, webhook_path=DEFAULT_WEBHOOK_PATHS[provider])
            db.add(row)
            changed = True
        untouched = row.updated_by_user_id is None

        legacy_path = _legacy_webhook_path(provider)
        if legacy_path and legacy_path != row.webhook_path and (
            not row.webhook_path or (untouched and row.webhook_path == DEFAULT_WEBHOOK_PATHS[provider])
        ):
            row.webhook_path = legacy_path
            changed = True

        if provider == "platega":
            for field, value, kind in (
                ("description_subscription_ru", settings.platega_description_subscription, "subscription"),
                ("description_topup_ru", settings.platega_description_topup, "topup"),
            ):
                current = getattr(row, field) or ""
                if not value or value == current or value == _V120_PLATEGA_TEMPLATES[kind]:
                    continue
                if current and not (untouched and current == DEFAULT_TEMPLATES[kind]["ru"]):
                    continue
                try:
                    setattr(row, field, validate_template(value))
                except ValueError:
                    continue
                changed = True

        if provider == "stars":
            legacy_rate = Decimal(str(settings.stars_to_rub_rate))
            current_rate = row.stars_to_rub_rate
            if legacy_rate > 0 and (
                current_rate is None
                or (untouched and current_rate == _MIGRATION_STARS_RATE and legacy_rate != current_rate)
            ):
                row.stars_to_rub_rate = legacy_rate
                changed = True

    if changed:
        await db.flush()
    return changed


async def _sync_jwt_secret(db) -> bool:
    value = settings.jwt_secret
    if not jwt_secret_is_valid(value):
        return False
    row = await db.get(ApplicationSecret, "jwt_secret")
    if row is not None and row.ciphertext:
        try:
            if await get_secret(db, "jwt_secret", SecretCategory.SESSION) == value:
                return False
        except ValueError:
            pass
    await set_secret(db, "jwt_secret", SecretCategory.SESSION, value)
    await db.flush()
    return True


async def refresh_runtime_settings(db, *, import_legacy: bool = True) -> None:
    if import_legacy:
        await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _BOOTSTRAP_LOCK_KEY})
        await import_legacy_configuration(db)
        await _sync_jwt_secret(db)
        await db.commit()

    for name, category, setting_name in _ENV_SECRET_MAP:
        row = await db.get(ApplicationSecret, name)
        if row is None:
            continue
        value = await get_secret(db, name, category)
        setattr(settings, setting_name, value or "")

    integration = await db.get(AdminIntegrationSettings, 1)
    if integration is not None:
        settings.remnawave_url = integration.remnawave_url or ""
        settings.s3_backup_enabled = integration.s3_enabled
        settings.s3_backup_url = integration.s3_url or ""
        settings.s3_backup_bucket = integration.s3_bucket or ""
        settings.s3_backup_bucket_dir = integration.s3_bucket_dir or "ttxvpn-backup"
        settings.s3_backup_region = integration.s3_region or "us-east-1"

    payment = await db.get(AdminPaymentSettings, 1)
    if payment is not None:
        settings.payment_webhook_base_url = payment.webhook_base_url
        settings.payment_check_interval_minutes = payment.check_interval_minutes
        settings.payment_check_max_hours = payment.check_max_hours
        settings.payment_check_cooldown_seconds = payment.check_cooldown_seconds
        settings.payment_recreate_cooldown_seconds = payment.recreate_cooldown_seconds
        settings.balance_topup_max_amount = payment.balance_topup_max_amount

    referral = await db.get(AdminReferralSettings, 1)
    if referral is not None:
        settings.referral_cashback_percent = float(referral.cashback_percent)
        settings.referral_bonus_min_topup = referral.bonus_min_topup
        settings.referral_referrer_bonus = referral.referrer_bonus
        settings.referral_referred_bonus = referral.referred_bonus

    platega = await db.get(PaymentProviderSettings, "platega")
    if platega is not None:
        settings.platega_webhook_path = platega.webhook_path
        if platega.description_subscription_ru:
            settings.platega_description_subscription = platega.description_subscription_ru
        if platega.description_topup_ru:
            settings.platega_description_topup = platega.description_topup_ru

    heleket = await db.get(PaymentProviderSettings, "heleket")
    if heleket is not None:
        settings.heleket_webhook_path = heleket.webhook_path

    stars = await db.get(PaymentProviderSettings, "stars")
    if stars is not None and stars.stars_to_rub_rate is not None:
        settings.stars_to_rub_rate = float(stars.stars_to_rub_rate)
