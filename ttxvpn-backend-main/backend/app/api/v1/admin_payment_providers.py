from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

import httpx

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
from app.services import rollypay
from app.config import settings
from app.services import payment_provider_settings as provider_svc
from app.services.payment_settings import DEFAULT_PAYMENT_WEBHOOK_BASE_URL, get_payment_settings
from app.services.runtime_settings import refresh_runtime_settings
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import get_secret, set_secret

router = APIRouter(prefix="/admin/payment-providers", tags=["admin-payment-providers"])

_PROVIDERS = ("heleket", "platega", "moxin", "2328pay", "cispay", "rollypay", "stars")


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
    return AdminPaymentProviderOut(
        provider=provider,
        enabled=row.enabled if row else provider != "rollypay",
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
            bool(configured["api_key"] and configured["webhook_secret"]) if provider == "rollypay" else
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
    moxin_fields = {"shop_id", "public_key", "webhook_secret", "cash_key"}
    if provider == "rollypay":
        moxin_fields.remove("webhook_secret")
        if body.enabled is True:
            payment_settings = await get_payment_settings(db)
            if payment_settings.webhook_base_url == DEFAULT_PAYMENT_WEBHOOK_BASE_URL:
                raise HTTPException(status_code=422, detail="rollypay_webhook_url_not_configured")
        if body.api_key and (
            not body.api_key.isascii() or any(char.isspace() for char in body.api_key)
        ):
            raise HTTPException(status_code=422, detail="invalid_payment_provider_secret")
    if provider != "moxin" and body.model_fields_set & moxin_fields:
        raise HTTPException(status_code=422, detail="moxin_fields_only")
    if "payment_timeout_minutes" in body.model_fields_set:
        if provider not in {"moxin", "2328pay"}:
            raise HTTPException(status_code=422, detail="moxin_fields_only")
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
    if provider == "moxin" and "merchant_id" in body.model_fields_set:
        raise HTTPException(status_code=422, detail="moxin_uses_shop_id")
    if provider == "moxin" and body.api_key and (not body.api_key.isascii() or not body.api_key.strip()):
        raise HTTPException(status_code=422, detail="invalid_moxin_secret")
    await provider_svc.lock_provider_mutations(db, (provider,))
    row = await db.get(PaymentProviderSettings, provider)
    if row is None:
        row = PaymentProviderSettings(
            provider=provider,
            enabled=provider != "rollypay",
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
        if field in body.model_fields_set:
            value = getattr(body, field)
            if value and (not value.isascii() or not value.strip() or any(ch.isspace() for ch in value)):
                raise HTTPException(status_code=422, detail="invalid_moxin_secret")
            if provider == "moxin" and value and field == "webhook_secret" and not value.startswith(moxin_svc.WEBHOOK_SECRET_PREFIX):
                raise HTTPException(status_code=422, detail="invalid_moxin_webhook_secret")
            if value and field == "cash_key" and not value.startswith(moxin_svc.CASH_KEY_PREFIX):
                raise HTTPException(status_code=422, detail="invalid_moxin_cash_key")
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


@router.post("/rollypay/sandbox-invoice", dependencies=[AdminAuth])
async def create_rollypay_sandbox_invoice(db: AsyncSession = DB):
    api_key = await get_secret(db, "rollypay_api_key", SecretCategory.PAYMENTS)
    signing_secret = await get_secret(db, "rollypay_webhook_secret", SecretCategory.PAYMENTS)
    if not api_key or not signing_secret:
        raise HTTPException(status_code=409, detail="rollypay_not_configured")
    payment_settings = await get_payment_settings(db)
    provider = await provider_svc.get_provider_snapshot(db, "rollypay")
    site_origin = settings.get_public_https_origin()
    callback_base = payment_settings.webhook_base_url
    if callback_base == DEFAULT_PAYMENT_WEBHOOK_BASE_URL:
        callback_base = site_origin
    callback_url = callback_base + provider.webhook_path if callback_base else None
    try:
        async with httpx.AsyncClient() as client:
            invoice = await rollypay.create_invoice(
                client, api_key, f"prisma_sandbox_{uuid4().hex}", Decimal("100.00"), test=True,
                callback_url=callback_url,
                return_url=(
                    f"{site_origin}/admin/commerce/payment-providers?section=rollypay"
                    if site_origin else None
                ),
            )
    except rollypay.RollyPayError as exc:
        raise HTTPException(status_code=502, detail="payment_provider_error") from exc
    return {"payment_url": invoice.pay_url, "payment_id": invoice.payment_id}
