from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AdminAuth, DB, resolve_session_user
from app.models import AdminPaymentSettings, AdminReferralSettings
from app.services.payment_settings import (
    get_payment_settings,
    validate_webhook_base_url,
)
from app.services.referral_settings import get_referral_settings
from app.services.runtime_settings import refresh_runtime_settings


router = APIRouter(prefix="/admin/settings", tags=["admin-settings"])


_MAX_SECONDS = 86_400
_MAX_HOURS = 720
_MAX_INTEGER = 2_147_483_647


class AdminPaymentSettingsOut(BaseModel):
    webhook_base_url: str
    check_interval_minutes: int
    check_max_hours: int
    check_cooldown_seconds: int
    recreate_cooldown_seconds: int
    balance_topup_max_amount: int
    updated_at: datetime | None


class AdminPaymentSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    webhook_base_url: str | None = Field(default=None, max_length=512)
    check_interval_minutes: int | None = Field(default=None, ge=1, le=1440)
    check_max_hours: int | None = Field(default=None, ge=1, le=_MAX_HOURS)
    check_cooldown_seconds: int | None = Field(default=None, ge=0, le=_MAX_SECONDS)
    recreate_cooldown_seconds: int | None = Field(default=None, ge=0, le=_MAX_SECONDS)
    balance_topup_max_amount: int | None = Field(default=None, ge=1, le=_MAX_INTEGER)


def _payment_settings_out(snapshot) -> AdminPaymentSettingsOut:
    return AdminPaymentSettingsOut(
        webhook_base_url=snapshot.webhook_base_url,
        check_interval_minutes=snapshot.check_interval_minutes,
        check_max_hours=snapshot.check_max_hours,
        check_cooldown_seconds=snapshot.check_cooldown_seconds,
        recreate_cooldown_seconds=snapshot.recreate_cooldown_seconds,
        balance_topup_max_amount=snapshot.balance_topup_max_amount,
        updated_at=snapshot.updated_at,
    )


@router.get("/payments", response_model=AdminPaymentSettingsOut, dependencies=[AdminAuth])
async def get_admin_payment_settings(db: AsyncSession = DB) -> AdminPaymentSettingsOut:
    return _payment_settings_out(await get_payment_settings(db))


@router.patch("/payments", response_model=AdminPaymentSettingsOut)
async def update_admin_payment_settings(
    body: AdminPaymentSettingsUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
) -> AdminPaymentSettingsOut:
    current = await get_payment_settings(db)
    values = {
        "webhook_base_url": current.webhook_base_url,
        "check_interval_minutes": current.check_interval_minutes,
        "check_max_hours": current.check_max_hours,
        "check_cooldown_seconds": current.check_cooldown_seconds,
        "recreate_cooldown_seconds": current.recreate_cooldown_seconds,
        "balance_topup_max_amount": current.balance_topup_max_amount,
    }

    for field in values:
        if field not in body.model_fields_set:
            continue
        value = getattr(body, field)
        if value is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{field}_cannot_be_null",
            )
        if field == "webhook_base_url":
            try:
                value = validate_webhook_base_url(value)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=str(exc),
                ) from exc
        values[field] = value

    row = await db.get(AdminPaymentSettings, 1)
    if row is None:
        row = AdminPaymentSettings(id=1, **values)
        db.add(row)
    else:
        for field, value in values.items():
            setattr(row, field, value)

    actor = await resolve_session_user(db, session)
    row.updated_by_user_id = actor.id if actor else None
    await db.commit()
    await db.refresh(row)
    await refresh_runtime_settings(db, import_legacy=False)
    return _payment_settings_out(await get_payment_settings(db))


class AdminReferralSettingsOut(BaseModel):
    cashback_percent: float
    bonus_min_topup: int
    referrer_bonus: int
    referred_bonus: int
    updated_at: datetime | None


class AdminReferralSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    cashback_percent: Decimal | None = Field(
        default=None,
        ge=Decimal("0"),
        le=Decimal("100"),
        max_digits=5,
        decimal_places=2,
    )
    bonus_min_topup: int | None = Field(default=None, ge=0, le=_MAX_INTEGER)
    referrer_bonus: int | None = Field(default=None, ge=0, le=_MAX_INTEGER)
    referred_bonus: int | None = Field(default=None, ge=0, le=_MAX_INTEGER)


def _referral_settings_out(snapshot) -> AdminReferralSettingsOut:
    return AdminReferralSettingsOut(
        cashback_percent=float(snapshot.cashback_percent),
        bonus_min_topup=snapshot.bonus_min_topup,
        referrer_bonus=snapshot.referrer_bonus,
        referred_bonus=snapshot.referred_bonus,
        updated_at=snapshot.updated_at,
    )


@router.get("/referral", response_model=AdminReferralSettingsOut, dependencies=[AdminAuth])
async def get_admin_referral_settings(db: AsyncSession = DB) -> AdminReferralSettingsOut:
    return _referral_settings_out(await get_referral_settings(db))


@router.patch("/referral", response_model=AdminReferralSettingsOut)
async def update_admin_referral_settings(
    body: AdminReferralSettingsUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
) -> AdminReferralSettingsOut:
    current = await get_referral_settings(db)
    values = {
        "cashback_percent": current.cashback_percent,
        "bonus_min_topup": current.bonus_min_topup,
        "referrer_bonus": current.referrer_bonus,
        "referred_bonus": current.referred_bonus,
    }

    for field in values:
        if field not in body.model_fields_set:
            continue
        value = getattr(body, field)
        if value is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{field}_cannot_be_null",
            )
        values[field] = value

    row = await db.get(AdminReferralSettings, 1)
    if row is None:
        row = AdminReferralSettings(id=1, **values)
        db.add(row)
    else:
        for field, value in values.items():
            setattr(row, field, value)

    actor = await resolve_session_user(db, session)
    row.updated_by_user_id = actor.id if actor else None
    await db.commit()
    await db.refresh(row)
    await refresh_runtime_settings(db, import_legacy=False)
    return _referral_settings_out(await get_referral_settings(db))
