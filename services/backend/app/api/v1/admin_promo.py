import re
from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth
from app.models import Plan, PromoCode

router = APIRouter(prefix="/admin/promo-codes", tags=["admin-promo"])

_PROMO_TYPES = ("balance_topup", "subscription_days", "full_plan", "discount")
_CODE_RE = re.compile(r"^[A-Z0-9]{3,32}$")


class AdminPromoCodeBase(BaseModel):
    code: str
    promo_type: str
    balance_amount: Decimal | None = None
    subscription_days: int | None = None
    plan_id: int | None = None
    plan_duration_days: int | None = None
    discount_percent: int | None = None
    discount_plan_id: int | None = None
    discount_duration_hours: int | None = None
    max_uses: int = 0
    expires_at: datetime
    is_active: bool = True


class AdminPromoCodeCreate(AdminPromoCodeBase):
    pass


class AdminPromoCodeUpdate(BaseModel):
    code: str | None = None
    promo_type: str | None = None
    balance_amount: Decimal | None = None
    subscription_days: int | None = None
    plan_id: int | None = None
    plan_duration_days: int | None = None
    discount_percent: int | None = None
    discount_plan_id: int | None = None
    discount_duration_hours: int | None = None
    max_uses: int | None = None
    expires_at: datetime | None = None
    is_active: bool | None = None


class AdminPromoCode(AdminPromoCodeBase):
    id: int
    uses_count: int
    created_at: datetime


def _normalize_code(code: str) -> str:
    normalized = code.strip().upper()
    if not _CODE_RE.match(normalized):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="code must be 3-32 uppercase letters/digits",
        )
    return normalized


def _validate_promo_type(promo_type: str) -> None:
    if promo_type not in _PROMO_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"promo_type must be one of {_PROMO_TYPES}",
        )


def _validate_type_fields(promo_type: str, data: dict) -> None:
    if promo_type == "balance_topup":
        if not data.get("balance_amount") or data["balance_amount"] <= 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "balance_amount must be positive for balance_topup")
    elif promo_type == "subscription_days":
        if not data.get("subscription_days") or data["subscription_days"] <= 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "subscription_days must be positive for subscription_days")
    elif promo_type == "full_plan":
        if not data.get("plan_id"):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "plan_id is required for full_plan")
        if not data.get("plan_duration_days") or data["plan_duration_days"] <= 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "plan_duration_days must be positive for full_plan")
    elif promo_type == "discount":
        pct = data.get("discount_percent")
        if not pct or pct < 1 or pct > 100:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "discount_percent must be 1-100 for discount")
        if data.get("discount_duration_hours") is None or data["discount_duration_hours"] < 0:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "discount_duration_hours is required (0 = never expires) for discount"
            )


async def _validate_plan_refs(db: AsyncSession, plan_id: int | None, discount_plan_id: int | None) -> None:
    for ref_id in (plan_id, discount_plan_id):
        if ref_id is not None and await db.get(Plan, ref_id) is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Plan {ref_id} not found")


async def _load_promo(db: AsyncSession, promo_id: int) -> PromoCode:
    promo = await db.get(PromoCode, promo_id)
    if not promo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Promo code not found")
    return promo


def _to_admin_promo(p: PromoCode) -> AdminPromoCode:
    return AdminPromoCode(
        id=p.id, code=p.code, promo_type=p.promo_type,
        balance_amount=p.balance_amount, subscription_days=p.subscription_days,
        plan_id=p.plan_id, plan_duration_days=p.plan_duration_days,
        discount_percent=p.discount_percent, discount_plan_id=p.discount_plan_id,
        discount_duration_hours=p.discount_duration_hours,
        max_uses=p.max_uses, uses_count=p.uses_count, expires_at=p.expires_at,
        is_active=p.is_active, created_at=p.created_at,
    )


@router.get("", response_model=list[AdminPromoCode], dependencies=[AdminAuth])
async def list_admin_promo_codes(db: AsyncSession = DB):
    result = await db.execute(select(PromoCode).order_by(PromoCode.created_at.desc()))
    return [_to_admin_promo(p) for p in result.scalars().all()]


@router.get("/{promo_id}", response_model=AdminPromoCode, dependencies=[AdminAuth])
async def get_admin_promo_code(promo_id: int, db: AsyncSession = DB):
    return _to_admin_promo(await _load_promo(db, promo_id))


@router.post("", response_model=AdminPromoCode, status_code=status.HTTP_201_CREATED, dependencies=[AdminAuth])
async def create_admin_promo_code(body: AdminPromoCodeCreate, db: AsyncSession = DB):
    _validate_promo_type(body.promo_type)
    code = _normalize_code(body.code)
    data = body.model_dump()
    data["code"] = code
    _validate_type_fields(body.promo_type, data)
    await _validate_plan_refs(db, body.plan_id, body.discount_plan_id)

    promo = PromoCode(
        code=code, promo_type=body.promo_type,
        balance_amount=body.balance_amount, subscription_days=body.subscription_days,
        plan_id=body.plan_id, plan_duration_days=body.plan_duration_days,
        discount_percent=body.discount_percent, discount_plan_id=body.discount_plan_id,
        discount_duration_hours=body.discount_duration_hours,
        max_uses=body.max_uses, expires_at=body.expires_at, is_active=body.is_active,
    )
    db.add(promo)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Promo code already exists")
    await db.refresh(promo)
    return _to_admin_promo(promo)


@router.patch("/{promo_id}", response_model=AdminPromoCode, dependencies=[AdminAuth])
async def update_admin_promo_code(promo_id: int, body: AdminPromoCodeUpdate, db: AsyncSession = DB):
    promo = await _load_promo(db, promo_id)

    updates = body.model_dump(exclude_unset=True)
    if "code" in updates:
        updates["code"] = _normalize_code(updates["code"])
    if "promo_type" in updates:
        _validate_promo_type(updates["promo_type"])

    for field, value in updates.items():
        setattr(promo, field, value)

    merged = _to_admin_promo(promo).model_dump()
    _validate_type_fields(promo.promo_type, merged)
    await _validate_plan_refs(db, promo.plan_id, promo.discount_plan_id)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Promo code already exists")
    await db.refresh(promo)
    return _to_admin_promo(promo)


@router.delete("/{promo_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[AdminAuth])
async def delete_admin_promo_code(promo_id: int, db: AsyncSession = DB):
    promo = await _load_promo(db, promo_id)
    await db.delete(promo)
    await db.commit()
