from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminPaymentSettings


DEFAULT_PAYMENT_WEBHOOK_BASE_URL = "https://payment.example.com"
DEFAULT_PAYMENT_CHECK_INTERVAL_MINUTES = 10
DEFAULT_PAYMENT_CHECK_MAX_HOURS = 24
DEFAULT_PAYMENT_CHECK_COOLDOWN_SECONDS = 60
DEFAULT_PAYMENT_RECREATE_COOLDOWN_SECONDS = 60
DEFAULT_BALANCE_TOPUP_MAX_AMOUNT = 1_000_000


@dataclass(frozen=True)
class PaymentSettingsSnapshot:
    webhook_base_url: str
    check_interval_minutes: int
    check_max_hours: int
    check_cooldown_seconds: int
    recreate_cooldown_seconds: int
    balance_topup_max_amount: int
    updated_at: datetime | None = None


def default_payment_settings() -> PaymentSettingsSnapshot:
    return PaymentSettingsSnapshot(
        webhook_base_url=DEFAULT_PAYMENT_WEBHOOK_BASE_URL,
        check_interval_minutes=DEFAULT_PAYMENT_CHECK_INTERVAL_MINUTES,
        check_max_hours=DEFAULT_PAYMENT_CHECK_MAX_HOURS,
        check_cooldown_seconds=DEFAULT_PAYMENT_CHECK_COOLDOWN_SECONDS,
        recreate_cooldown_seconds=DEFAULT_PAYMENT_RECREATE_COOLDOWN_SECONDS,
        balance_topup_max_amount=DEFAULT_BALANCE_TOPUP_MAX_AMOUNT,
    )


def validate_webhook_base_url(value: str) -> str:
    normalized = value.strip().rstrip("/")
    if not normalized or len(normalized) > 512 or any(char.isspace() for char in normalized):
        raise ValueError("invalid_payment_webhook_base_url")

    try:
        parsed = urlsplit(normalized)
        hostname = parsed.hostname
        parsed.port
    except ValueError as exc:
        raise ValueError("invalid_payment_webhook_base_url") from exc

    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not parsed.netloc
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("invalid_payment_webhook_base_url")
    return normalized


def _legacy_payment_settings() -> PaymentSettingsSnapshot:
    from app.config import settings

    webhook_base_url = getattr(settings, "payment_webhook_base_url", "") or DEFAULT_PAYMENT_WEBHOOK_BASE_URL
    try:
        webhook_base_url = validate_webhook_base_url(webhook_base_url)
    except ValueError:
        webhook_base_url = DEFAULT_PAYMENT_WEBHOOK_BASE_URL
    return PaymentSettingsSnapshot(
        webhook_base_url=webhook_base_url,
        check_interval_minutes=int(getattr(settings, "payment_check_interval_minutes", DEFAULT_PAYMENT_CHECK_INTERVAL_MINUTES)),
        check_max_hours=int(getattr(settings, "payment_check_max_hours", DEFAULT_PAYMENT_CHECK_MAX_HOURS)),
        check_cooldown_seconds=int(
            getattr(settings, "payment_check_cooldown_seconds", DEFAULT_PAYMENT_CHECK_COOLDOWN_SECONDS)
        ),
        recreate_cooldown_seconds=int(
            getattr(settings, "payment_recreate_cooldown_seconds", DEFAULT_PAYMENT_RECREATE_COOLDOWN_SECONDS)
        ),
        balance_topup_max_amount=int(
            getattr(settings, "balance_topup_max_amount", DEFAULT_BALANCE_TOPUP_MAX_AMOUNT)
        ),
    )


def _from_row(row: AdminPaymentSettings) -> PaymentSettingsSnapshot:
    return PaymentSettingsSnapshot(
        webhook_base_url=row.webhook_base_url,
        check_interval_minutes=row.check_interval_minutes,
        check_max_hours=row.check_max_hours,
        check_cooldown_seconds=row.check_cooldown_seconds,
        recreate_cooldown_seconds=row.recreate_cooldown_seconds,
        balance_topup_max_amount=row.balance_topup_max_amount,
        updated_at=row.updated_at,
    )


async def get_payment_settings(db: AsyncSession) -> PaymentSettingsSnapshot:
    row = await db.get(AdminPaymentSettings, 1, populate_existing=True)
    return _from_row(row) if row is not None else _legacy_payment_settings()
