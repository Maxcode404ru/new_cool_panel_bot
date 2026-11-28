from dataclasses import dataclass
from string import Formatter

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PaymentProviderSettings, User


DEFAULT_WEBHOOK_PATHS = {
    "2328pay": "/api/2328pay",
    "cispay": "/api/cispay",
    "rollypay": "/api/rollypay",
    "moxin": "/api/moxin",
    "heleket": "/api/heleket",
    "platega": "/api/platega",
    "stars": "",
}
DEFAULT_TEMPLATES = {
    "subscription": {
        "ru": "Оплата тарифа аккаунта: {db_number}",
        "en": "Account subscription payment: {db_number}",
    },
    "topup": {
        "ru": "Пополнения баланса аккаунта: {db_number}",
        "en": "Account balance top-up: {db_number}",
    },
}
ALLOWED_TEMPLATE_FIELDS = {"db_number", "telegram_id", "telegram_username", "email"}
_PAYMENT_PROVIDER_LOCK_NAMESPACE = 9142


@dataclass(frozen=True)
class PaymentProviderSnapshot:
    provider: str
    webhook_path: str
    subscription_templates: dict[str, str]
    topup_templates: dict[str, str]
    stars_to_rub_rate: float | None


def default_snapshot(provider: str) -> PaymentProviderSnapshot:
    return PaymentProviderSnapshot(
        provider=provider,
        webhook_path=DEFAULT_WEBHOOK_PATHS.get(provider, ""),
        subscription_templates=dict(DEFAULT_TEMPLATES["subscription"]),
        topup_templates=dict(DEFAULT_TEMPLATES["topup"]),
        stars_to_rub_rate=1.0 if provider == "stars" else None,
    )


def validate_template(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 1000:
        raise ValueError("invalid_payment_description_template")
    try:
        fields = list(Formatter().parse(value))
    except ValueError as exc:
        raise ValueError("invalid_payment_description_template") from exc
    for _, field, spec, conversion in fields:
        if field is not None and (field not in ALLOWED_TEMPLATE_FIELDS or spec or conversion):
            raise ValueError("unknown_payment_description_placeholder")
    return value


def validate_webhook_path(value: str) -> str:
    value = value.strip()
    if not value.startswith("/api/") or len(value) > 256 or "?" in value or "#" in value:
        raise ValueError("invalid_payment_webhook_path")
    if "//" in value or any(part in {".", ".."} for part in value.split("/")):
        raise ValueError("invalid_payment_webhook_path")
    return value


async def get_provider_snapshot(db: AsyncSession, provider: str) -> PaymentProviderSnapshot:
    defaults = default_snapshot(provider)
    row = await db.get(PaymentProviderSettings, provider)
    if row is None:
        return defaults
    return PaymentProviderSnapshot(
        provider=provider,
        webhook_path=row.webhook_path,
        subscription_templates={
            "ru": row.description_subscription_ru or defaults.subscription_templates["ru"],
            "en": row.description_subscription_en or defaults.subscription_templates["en"],
        },
        topup_templates={
            "ru": row.description_topup_ru or defaults.topup_templates["ru"],
            "en": row.description_topup_en or defaults.topup_templates["en"],
        },
        stars_to_rub_rate=float(row.stars_to_rub_rate) if row.stars_to_rub_rate is not None else defaults.stars_to_rub_rate,
    )


async def is_provider_enabled(db: AsyncSession, provider: str) -> bool:
    row = await db.get(PaymentProviderSettings, provider)
    return row.enabled if row is not None else provider != "rollypay"


async def lock_provider_mutations(db: AsyncSession, providers: tuple[str, ...] | list[str]) -> None:
    if providers:
        await db.execute(
            select(func.pg_advisory_xact_lock(_PAYMENT_PROVIDER_LOCK_NAMESPACE, 1))
        )


async def require_provider_enabled(db: AsyncSession, provider: str) -> None:
    if not await is_provider_enabled(db, provider):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="payment_provider_disabled",
        )


def render_description(template: str, user: User, email: str | None = None) -> str:
    values = {
        "db_number": str(user.id),
        "telegram_id": str(user.telegram_id or ""),
        "telegram_username": user.username or "",
        "email": email or "",
    }
    return template.format_map(values)


def localized_description(
    snapshot: PaymentProviderSnapshot,
    kind: str,
    user: User,
    email: str | None = None,
) -> str:
    templates = snapshot.subscription_templates if kind == "subscription" else snapshot.topup_templates
    language = (user.language_code or "ru").lower().split("-", 1)[0]
    template = templates.get(language) or templates.get("ru") or DEFAULT_TEMPLATES[kind]["ru"]
    return render_description(template, user, email)
