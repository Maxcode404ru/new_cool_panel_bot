from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AdminAuth, DB, resolve_session_user
from app.models import ApplicationSecret, PaymentProviderSettings
from app.models import PaymentMethod
from app.services import moxin as moxin_svc
from app.services import pay2328 as pay2328_svc
from app.services import cispay as cispay_svc
from app.services import anore as anore_svc
from app.services import rollypay as rollypay_svc
from app.services import payment_provider_settings as provider_svc
from app.services.runtime_settings import refresh_runtime_settings
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import set_secret

router = APIRouter(prefix="/admin/payment-providers", tags=["admin-payment-providers"])

_PROVIDERS = ("heleket", "platega", "moxin", "2328pay", "cispay", "anore", "rollypay", "stars")


class AdminPaymentProviderOut(BaseModel):
    provider: str
    enabled: bool = True
    webhook_path: str
    merchant_id_configured: bool
    api_key_configured: bool
    public_key_configured: bool = False
    webhook_secret_configured: bool = False
    cash_key_configured: bool = False
    shop_id: int | None = None
    payment_timeout_minutes: int | None = None
    auth_mode: Literal["account", "cash"] | None = None
    ready: bool | None = None
    description_subscription_ru: str | None
    description_subscription_en: str | None
    description_topup_ru: str | None
    description_topup_en: str | None
    stars_to_rub_rate: Decimal | None
    updated_at: datetime | None


class AdminPaymentProviderUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool | None = None
    merchant_id: str | None = Field(default=None, max_length=512)
    api_key: str | None = Field(default=None, max_length=4096)
    public_key: str | None = Field(default=None, max_length=4096)
    webhook_secret: str | None = Field(default=None, max_length=4096)
    cash_key: str | None = Field(default=None, max_length=4096)
    shop_id: StrictInt | None = Field(default=None, gt=0, le=2_147_483_647)
    payment_timeout_minutes: StrictInt | None = Field(
        default=None,
        ge=moxin_svc.MIN_PAYMENT_TIMEOUT_MINUTES,
        le=moxin_svc.MAX_PAYMENT_TIMEOUT_MINUTES,
    )
    webhook_path: str | None = Field(default=None, max_length=256)
    description_subscription_ru: str | None = Field(default=None, max_length=1000)
    description_subscription_en: str | None = Field(default=None, max_length=1000)
    description_topup_ru: str | None = Field(default=None, max_length=1000)
    description_topup_en: str | None = Field(default=None, max_length=1000)
    stars_to_rub_rate: Decimal | None = Field(default=None, gt=0, max_digits=10, decimal_places=4)

    @field_validator("merchant_id", "api_key", "public_key", "webhook_secret", "cash_key", mode="before")
    @classmethod
    def validate_secret_input(cls, value, info):
        limit = 512 if info.field_name == "merchant_id" else 4096
        if value is not None and (not isinstance(value, str) or len(value) > limit):
            raise HTTPException(status_code=422, detail="invalid_payment_provider_secret")
        return value


def _provider_or_404(provider: str) -> str:
    if provider not in _PROVIDERS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="unknown_payment_provider")
    return provider


async def _output(db: AsyncSession, provider: str) -> AdminPaymentProviderOut:
    row = await db.get(PaymentProviderSettings, provider)
    snapshot = await provider_svc.get_provider_snapshot(db, provider)
    merchant = await db.get(ApplicationSecret, f"{provider}_merchant_id")
    api_key = await db.get(ApplicationSecret, f"{provider}_api_key")
    public_key = await db.get(ApplicationSecret, f"{provider}_public_key")
    webhook_secret = await db.get(ApplicationSecret, f"{provider}_webhook_secret")
    cash_key = await db.get(ApplicationSecret, f"{provider}_cash_key")
    configured = {
        name: bool(secret and secret.ciphertext)
        for name, secret in (
            ("api_key", api_key), ("public_key", public_key),
            ("webhook_secret", webhook_secret), ("cash_key", cash_key),
        )
    }
    auth_mode = None
    if provider == "moxin":
        if configured["public_key"] and configured["api_key"]:
            auth_mode = "account"
        elif configured["cash_key"]:
            auth_mode = "cash"
    pay2328_ready = None
    if provider == "2328pay":
        try:
            pay2328_ready = (await pay2328_svc.get_credentials(db)).configured
        except pay2328_svc.Pay2328Error:
            pay2328_ready = False
    cispay_ready = None
    if provider == "cispay":
        try:
            cispay_ready = (await cispay_svc.get_credentials(db)).configured
        except cispay_svc.CisPayError:
            cispay_ready = False
    anore_ready = None
    if provider == "anore":
        try:
            anore_ready = (await anore_svc.get_credentials(db)).configured
        except anore_svc.AnoreError:
            anore_ready = False
    rollypay_ready = None
    if provider == "rollypay":
        try:
            rollypay_ready = (await rollypay_svc.get_credentials(db)).configured
        except rollypay_svc.RollyPayError:
            rollypay_ready = False
    return AdminPaymentProviderOut(
        provider=provider,
        enabled=row.enabled if row else True,
        webhook_path=snapshot.webhook_path,
        merchant_id_configured=bool(merchant and merchant.ciphertext),
        api_key_configured=configured["api_key"],
        public_key_configured=configured["public_key"],
        webhook_secret_configured=configured["webhook_secret"],
        cash_key_configured=configured["cash_key"],
        shop_id=row.shop_id if row else None,
        payment_timeout_minutes=(
            moxin_svc.payment_timeout_minutes(row) if provider == "moxin" else
            (row.payment_timeout_minutes or 60) if row and provider == "2328pay" else
            60 if provider == "2328pay" else None
        ),
        auth_mode=auth_mode,
        ready=(
            bool(row and row.shop_id and configured["webhook_secret"] and auth_mode)
            if provider == "moxin" else
            cispay_ready if provider == "cispay" else
            anore_ready if provider == "anore" else
            rollypay_ready if provider == "rollypay" else
            pay2328_ready
        ),
        description_subscription_ru=(row.description_subscription_ru if row else None),
        description_subscription_en=(row.description_subscription_en if row else None),
        description_topup_ru=(row.description_topup_ru if row else None),
        description_topup_en=(row.description_topup_en if row else None),
        stars_to_rub_rate=row.stars_to_rub_rate if row else snapshot.stars_to_rub_rate,
        updated_at=row.updated_at if row else None,
    )


@router.get("", response_model=list[AdminPaymentProviderOut], dependencies=[AdminAuth])
async def list_admin_payment_providers(db: AsyncSession = DB):
    return [await _output(db, provider) for provider in _PROVIDERS]


@router.get("/{provider}", response_model=AdminPaymentProviderOut, dependencies=[AdminAuth])
async def get_admin_payment_provider(provider: str, db: AsyncSession = DB):
    return await _output(db, _provider_or_404(provider))


@router.patch("/{provider}", response_model=AdminPaymentProviderOut)
async def update_admin_payment_provider(
    provider: str,
    body: AdminPaymentProviderUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
):
    provider = _provider_or_404(provider)
    if "enabled" in body.model_fields_set and body.enabled is None:
        raise HTTPException(status_code=422, detail="invalid_payment_provider_enabled")
    special_fields = {
        "shop_id", "public_key", "webhook_secret", "cash_key", "payment_timeout_minutes",
    }
    allowed_special = {
        "moxin": special_fields,
        "anore": {"shop_id", "webhook_secret"},
        "rollypay": {"webhook_secret"},
        "2328pay": {"payment_timeout_minutes"},
    }.get(provider, set())
    if (body.model_fields_set & special_fields) - allowed_special:
        detail = (
            "invalid_payment_provider_field"
            if provider in {"anore", "rollypay"}
            else "moxin_fields_only"
        )
        raise HTTPException(status_code=422, detail=detail)
    if "payment_timeout_minutes" in body.model_fields_set:
        if provider not in {"moxin", "2328pay"}:
            raise HTTPException(status_code=422, detail="invalid_payment_provider_field")
        if provider == "2328pay" and body.payment_timeout_minutes is not None and body.payment_timeout_minutes > 1440:
            raise HTTPException(status_code=422, detail="invalid_payment_timeout")
    if provider == "2328pay":
        if body.merchant_id:
            try:
                UUID(body.merchant_id)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail="invalid_payment_provider_secret") from exc
        if body.api_key and (not body.api_key.isascii() or any(ch.isspace() for ch in body.api_key)):
            raise HTTPException(status_code=422, detail="invalid_payment_provider_secret")
    if provider == "cispay":
        if body.merchant_id:
            try:
                UUID(body.merchant_id)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail="invalid_payment_provider_secret") from exc
        if body.api_key and (
            not body.api_key.startswith("cis_sec_")
            or not body.api_key.isascii()
            or any(ch.isspace() for ch in body.api_key)
        ):
            raise HTTPException(status_code=422, detail="invalid_cispay_api_key")
    if provider in {"moxin", "anore", "rollypay"} and "merchant_id" in body.model_fields_set:
        detail = (
            "moxin_uses_shop_id" if provider == "moxin"
            else "anore_uses_shop_id" if provider == "anore"
            else "rollypay_uses_api_key"
        )
        raise HTTPException(status_code=422, detail=detail)
    if provider == "moxin" and body.api_key and (not body.api_key.isascii() or not body.api_key.strip()):
        raise HTTPException(status_code=422, detail="invalid_moxin_secret")
    if provider == "anore":
        if body.api_key and (
            not body.api_key.startswith(anore_svc.API_KEY_PREFIX)
            or not body.api_key.isascii()
            or any(char.isspace() for char in body.api_key)
        ):
            raise HTTPException(status_code=422, detail="invalid_anore_api_key")
        if body.webhook_secret and (
            not body.webhook_secret.isascii()
            or not body.webhook_secret.strip()
            or any(char.isspace() for char in body.webhook_secret)
        ):
            raise HTTPException(status_code=422, detail="invalid_anore_webhook_secret")
    if provider == "rollypay":
        if body.api_key and (
            not body.api_key.startswith(rollypay_svc.API_KEY_PREFIX)
            or len(body.api_key) <= len(rollypay_svc.API_KEY_PREFIX)
            or not body.api_key.isascii()
            or any(char.isspace() for char in body.api_key)
        ):
            raise HTTPException(status_code=422, detail="invalid_rollypay_api_key")
        if body.webhook_secret and (
            not body.webhook_secret.isascii()
            or not body.webhook_secret.strip()
            or any(char.isspace() for char in body.webhook_secret)
        ):
            raise HTTPException(status_code=422, detail="invalid_rollypay_webhook_secret")
    await provider_svc.lock_provider_mutations(db, (provider,))
    row = await db.get(PaymentProviderSettings, provider)
    if row is None:
        row = PaymentProviderSettings(
            provider=provider,
            webhook_path=provider_svc.DEFAULT_WEBHOOK_PATHS[provider],
        )
        db.add(row)
        await db.flush()

    if body.webhook_path is not None:
        if provider == "stars":
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="webhook_not_supported_for_stars")
        try:
            candidate_path = provider_svc.validate_webhook_path(body.webhook_path)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        for owner, fixed_path in provider_svc.DEFAULT_WEBHOOK_PATHS.items():
            if owner != provider and fixed_path and fixed_path == candidate_path:
                raise HTTPException(status_code=409, detail="duplicate_payment_webhook_path")
        for other_provider in _PROVIDERS:
            if other_provider == provider or other_provider == "stars":
                continue
            other_snapshot = await provider_svc.get_provider_snapshot(db, other_provider)
            if other_snapshot.webhook_path == candidate_path:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="duplicate_payment_webhook_path")
        row.webhook_path = candidate_path

    for field in (
        "description_subscription_ru",
        "description_subscription_en",
        "description_topup_ru",
        "description_topup_en",
    ):
        value = getattr(body, field)
        if value is not None:
            try:
                candidate_template = provider_svc.validate_template(value)
                if provider == "cispay" and len(candidate_template) > 512:
                    raise ValueError("invalid_payment_description_template")
                setattr(row, field, candidate_template)
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    if body.stars_to_rub_rate is not None:
        if provider != "stars":
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="rate_only_for_stars")
        row.stars_to_rub_rate = body.stars_to_rub_rate

    actor = await resolve_session_user(db, session)
    if "enabled" in body.model_fields_set:
        row.enabled = body.enabled
        await db.execute(
            update(PaymentMethod)
            .where(PaymentMethod.provider == provider)
            .values(enabled=body.enabled)
            .execution_options(synchronize_session="fetch")
        )
    if "shop_id" in body.model_fields_set:
        row.shop_id = body.shop_id
    if "payment_timeout_minutes" in body.model_fields_set:
        row.payment_timeout_minutes = body.payment_timeout_minutes
    for field in ("public_key", "webhook_secret", "cash_key"):
        if field not in body.model_fields_set:
            continue
        value = getattr(body, field)
        if provider == "moxin":
            if value and (not value.isascii() or not value.strip() or any(ch.isspace() for ch in value)):
                raise HTTPException(status_code=422, detail="invalid_moxin_secret")
            if value and field == "webhook_secret" and not value.startswith(moxin_svc.WEBHOOK_SECRET_PREFIX):
                raise HTTPException(status_code=422, detail="invalid_moxin_webhook_secret")
            if value and field == "cash_key" and not value.startswith(moxin_svc.CASH_KEY_PREFIX):
                raise HTTPException(status_code=422, detail="invalid_moxin_cash_key")
        elif provider == "anore" and field == "webhook_secret":
            if value and (
                not value.isascii()
                or not value.strip()
                or any(ch.isspace() for ch in value)
            ):
                raise HTTPException(status_code=422, detail="invalid_anore_webhook_secret")
        elif provider == "rollypay" and field == "webhook_secret":
            if value and (
                not value.isascii()
                or not value.strip()
                or any(ch.isspace() for ch in value)
            ):
                raise HTTPException(status_code=422, detail="invalid_rollypay_webhook_secret")
        await set_secret(
            db, f"{provider}_{field}", SecretCategory.PAYMENTS, value or None,
            actor_user_id=actor.id if actor else None,
        )
    if "merchant_id" in body.model_fields_set:
        await set_secret(
            db,
            f"{provider}_merchant_id",
            SecretCategory.PAYMENTS,
            body.merchant_id or None,
            actor_user_id=actor.id if actor else None,
        )
    if "api_key" in body.model_fields_set:
        await set_secret(
            db,
            f"{provider}_api_key",
            SecretCategory.PAYMENTS,
            body.api_key or None,
            actor_user_id=actor.id if actor else None,
        )
    row.updated_by_user_id = actor.id if actor else None
    await db.commit()
    await db.refresh(row)
    await refresh_runtime_settings(db, import_legacy=False)
    return await _output(db, provider)
