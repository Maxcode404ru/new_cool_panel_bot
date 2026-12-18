from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, StrictStr
from sqlalchemy import String, case, cast, func, literal, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AdminAuth, DB, resolve_session_user
from app.models import AdminBalanceAdjustment, PAYMENT_SYSTEM_PROVIDERS, Payment, User
from app.services.payment_detail import chargeback_refund_clause, status_page_payment_clause
from app.services.payment_method_labels import payment_method_display_name

router = APIRouter(prefix="/admin/users", tags=["admin", "admin-users", "admin-balance"])

_MAX_BALANCE = Decimal("9999999999.99")
_CENT = Decimal("0.01")


class AdminBalanceStatEntry(BaseModel):
    name: str
    display_name: str | None = None
    count: int
    total_amount: Decimal


class AdminUserBalanceStats(BaseModel):
    confirmed_topups: Decimal
    created_payments: int
    top_providers: list[AdminBalanceStatEntry]
    top_methods: list[AdminBalanceStatEntry]


class AdminUserBalanceOperation(BaseModel):
    id: int
    uuid: UUID
    payment_id: int | None
    type: Literal["payment", "promo", "admin_adjustment"]
    adjustment_mode: Literal["add", "deduct", "set"] | None
    description: str | None
    amount: Decimal
    currency: str
    status: str
    provider: str | None
    payment_method: str | None
    payment_method_display: str | None = None
    created_at: datetime
    completed_at: datetime | None
    is_admin_action: bool
    admin_comment: str | None
    provider_payment_url: str | None


class AdminUserBalanceResponse(BaseModel):
    balance: Decimal
    stats: AdminUserBalanceStats
    items: list[AdminUserBalanceOperation]
    total: int
    page: int
    page_size: int


class AdminBalanceAdjustmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["add", "deduct", "set"]
    amount: StrictStr = Field(
        min_length=1,
        max_length=13,
        pattern=r"^[0-9]{1,10}(?:\.[0-9]{1,2})?$",
    )
    comment: str | None = Field(default=None, max_length=500)


class AdminBalanceAdjustmentResponse(BaseModel):
    balance: Decimal
    operation: AdminUserBalanceOperation


def _payment_rows(user_id: int):
    payment_kind = case((Payment.payment_type == "promo", "promo"), else_="payment")
    status_page = status_page_payment_clause()
    payment_id = case((status_page, Payment.id), else_=cast(literal(None), Payment.id.type))
    displayed_status = case(
        (Payment.status.in_(("creating", "stars_reserved", "stars_approved", "provisioning", "reconciliation")), "processing"),
        (
            (Payment.status == "pending") & Payment.provider_confirmed_status.is_not(None),
            "processing",
        ),
        else_=Payment.status,
    )
    return select(
        Payment.id.label("id"),
        Payment.uuid.label("uuid"),
        payment_id.label("payment_id"),
        payment_kind.label("type"),
        cast(literal(None), String(8)).label("adjustment_mode"),
        cast(literal(None), String(256)).label("description"),
        case((chargeback_refund_clause(), -Payment.amount), else_=Payment.amount).label("amount"),
        Payment.currency.label("currency"),
        displayed_status.label("status"),
        Payment.provider.label("provider"),
        Payment.payment_method.label("payment_method"),
        Payment.created_at.label("created_at"),
        Payment.completed_at.label("completed_at"),
        literal(False).label("is_admin_action"),
        cast(literal(None), String(500)).label("admin_comment"),
        case(
            (status_page, Payment.payment_url),
            else_=cast(literal(None), String(512)),
        ).label("provider_payment_url"),
    ).where(Payment.user_id == user_id)


def _adjustment_rows(user_id: int):
    return select(
        AdminBalanceAdjustment.id.label("id"),
        AdminBalanceAdjustment.uuid.label("uuid"),
        cast(literal(None), Payment.id.type).label("payment_id"),
        literal("admin_adjustment").label("type"),
        AdminBalanceAdjustment.mode.label("adjustment_mode"),
        cast(literal(None), String(256)).label("description"),
        AdminBalanceAdjustment.amount.label("amount"),
        literal("RUB").label("currency"),
        literal("completed").label("status"),
        cast(literal(None), String(32)).label("provider"),
        cast(literal(None), String(32)).label("payment_method"),
        AdminBalanceAdjustment.created_at.label("created_at"),
        cast(literal(None), AdminBalanceAdjustment.created_at.type).label("completed_at"),
        literal(True).label("is_admin_action"),
        AdminBalanceAdjustment.comment.label("admin_comment"),
        cast(literal(None), String(512)).label("provider_payment_url"),
    ).where(AdminBalanceAdjustment.target_user_id_snapshot == user_id)


async def _balance_stats(db: AsyncSession, user_id: int) -> AdminUserBalanceStats:
    confirmed_topups = await db.scalar(
        select(func.coalesce(func.sum(Payment.amount), Decimal("0.00"))).where(
            Payment.user_id == user_id,
            Payment.provider.in_(PAYMENT_SYSTEM_PROVIDERS),
            Payment.payment_type == "balance",
            Payment.status == "completed",
        )
    )
    created_payments = await db.scalar(
        select(func.count(Payment.id)).where(
            Payment.user_id == user_id,
            Payment.provider.in_(PAYMENT_SYSTEM_PROVIDERS),
        )
    )

    provider_rows = await db.execute(
        select(
            Payment.provider.label("name"),
            func.count(Payment.id).label("count"),
            func.coalesce(func.sum(Payment.amount), Decimal("0.00")).label("total_amount"),
        )
        .where(Payment.user_id == user_id, Payment.provider.in_(PAYMENT_SYSTEM_PROVIDERS))
        .group_by(Payment.provider)
        .order_by(func.sum(Payment.amount).desc(), Payment.provider.asc())
        .limit(3)
    )
    method_rows = await db.execute(
        select(
            Payment.payment_method.label("name"),
            func.count(Payment.id).label("count"),
            func.coalesce(func.sum(Payment.amount), Decimal("0.00")).label("total_amount"),
        )
        .where(
            Payment.user_id == user_id,
            Payment.provider.in_(PAYMENT_SYSTEM_PROVIDERS),
            Payment.payment_method.is_not(None),
        )
        .group_by(Payment.payment_method)
        .order_by(func.sum(Payment.amount).desc(), Payment.payment_method.asc())
        .limit(3)
    )
    top_methods = []
    for row in method_rows:
        entry = AdminBalanceStatEntry(**row._mapping)
        if entry.name not in {"balance", "promo"}:
            entry.display_name = payment_method_display_name(None, entry.name)
        top_methods.append(entry)
    return AdminUserBalanceStats(
        confirmed_topups=Decimal(str(confirmed_topups or 0)).quantize(_CENT),
        created_payments=int(created_payments or 0),
        top_providers=[AdminBalanceStatEntry(**row._mapping) for row in provider_rows],
        top_methods=top_methods,
    )


def _status_filter(statement, filter_value: str):
    if filter_value == "confirmed":
        return statement.where(Payment.status == "completed")
    if filter_value == "cancelled":
        return statement.where(Payment.status.in_(["failed", "cancelled"]))
    if filter_value == "processing":
        return statement.where(Payment.status.in_(
            ["pending", "processing", "creating", "stars_reserved", "stars_approved", "provisioning", "reconciliation"]
        ))
    return statement


@router.get("/{user_id}/balance", response_model=AdminUserBalanceResponse, dependencies=[AdminAuth])
async def get_admin_user_balance(
    user_id: int,
    status_filter: Literal["all", "confirmed", "cancelled", "processing"] = Query(default="all", alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = DB,
):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="target_user_not_found")

    payment_statement = _payment_rows(user_id)
    adjustment_statement = _adjustment_rows(user_id)
    if status_filter == "confirmed":
        payment_statement = _status_filter(payment_statement, status_filter)
    elif status_filter == "cancelled":
        payment_statement = _status_filter(payment_statement, status_filter)
        adjustment_statement = adjustment_statement.where(literal(False))
    elif status_filter == "processing":
        payment_statement = _status_filter(payment_statement, status_filter)
        adjustment_statement = adjustment_statement.where(literal(False))

    operations = union_all(payment_statement, adjustment_statement).subquery("balance_operations")
    total = int(await db.scalar(select(func.count()).select_from(operations)) or 0)
    rows = await db.execute(
        select(operations)
        .order_by(operations.c.created_at.desc(), operations.c.type.asc(), operations.c.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = []
    for row in rows:
        item = AdminUserBalanceOperation(**row._mapping)
        if item.provider in PAYMENT_SYSTEM_PROVIDERS:
            item.payment_method_display = payment_method_display_name(
                item.provider, item.payment_method
            )
        items.append(item)
    return AdminUserBalanceResponse(
        balance=user.balance,
        stats=await _balance_stats(db, user_id),
        items=items,
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/{user_id}/balance/adjust",
    response_model=AdminBalanceAdjustmentResponse,
)
async def adjust_admin_user_balance(
    user_id: int,
    body: AdminBalanceAdjustmentRequest,
    session: dict = AdminAuth,
    db: AsyncSession = DB,
):
    actor = await resolve_session_user(db, session)
    if actor is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    from app.services.subscription_segments import lock_accounting
    from app.services.subscription_state import dispatch_panel_intents, mutate_user_balance
    await lock_accounting(db)

    user = await db.scalar(
        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    )
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="target_user_not_found")
    amount = Decimal(body.amount).quantize(_CENT)
    if body.mode != "set" and amount <= 0:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="balance_adjustment_amount_invalid")

    before = Decimal(user.balance).quantize(_CENT)
    if body.mode == "add":
        after = before + amount
    elif body.mode == "deduct":
        after = before - amount
    else:
        after = amount

    if after < 0:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="balance_adjustment_would_be_negative")
    if after > _MAX_BALANCE:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="balance_adjustment_amount_out_of_range")

    balance_intents = await mutate_user_balance(db, user, set_value=after)
    adjustment = AdminBalanceAdjustment(
        target_user_id=user.id,
        target_user_id_snapshot=user.id,
        actor_user_id=actor.id,
        actor_user_id_snapshot=actor.id,
        mode=body.mode,
        amount=amount,
        balance_before=before,
        balance_after=after,
        comment=(body.comment or "").strip() or None,
    )
    db.add(adjustment)
    await db.commit()
    await dispatch_panel_intents(db, balance_intents)
    await db.refresh(user)
    await db.refresh(adjustment)
    return AdminBalanceAdjustmentResponse(
        balance=user.balance,
        operation=AdminUserBalanceOperation(
            id=adjustment.id,
            uuid=adjustment.uuid,
            payment_id=None,
            type="admin_adjustment",
            adjustment_mode=adjustment.mode,
            description=None,
            amount=adjustment.amount,
            currency="RUB",
            status="completed",
            provider=None,
            payment_method=None,
            created_at=adjustment.created_at,
            completed_at=None,
            is_admin_action=True,
            admin_comment=adjustment.comment,
            provider_payment_url=None,
        ),
    )
