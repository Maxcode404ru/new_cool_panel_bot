from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import and_, func, literal, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import DB, CabinetAuth
from app.api.v1.me_common import _PAGE_SIZES, _get_session_user
from app.models import PAYMENT_SYSTEM_PROVIDERS, AdminBalanceAdjustment, Payment, ReferralEarning
from app.services.payment_detail import has_status_page, signed_history_amount
from app.services.payment_method_labels import payment_method_display_name

router = APIRouter(prefix="/me", tags=["cabinet"])

HistorySource = Literal["balance", "promo", "cashback", "bonus", "support", "referral_reward"]

_HISTORY_PAYMENT_TYPES = ("balance", "subscription", "promo", "gift")
_FAILED_PAYMENT_VISIBILITY = timedelta(hours=72)
_SOURCE_PAYMENT, _SOURCE_REFERRAL, _SOURCE_ADJUSTMENT = 0, 1, 2


class CabinetBalanceHistoryItem(BaseModel):
    id: int
    uuid: UUID
    provider: str
    payment_type: str
    history_source: HistorySource | None = None
    payment_id: int | None = None
    plan_id: int | None = None
    plan_icon_revision: int | None = None
    plan_name: str | None
    amount: Decimal
    currency: str
    status: str
    payment_method: str | None
    payment_method_display: str | None
    external_id: str | None
    payment_url: str | None
    created_at: datetime
    completed_at: datetime | None
    usd_amount: Decimal | None
    usd_rub_rate_at_payment: Decimal | None
    promo_code: str | None = None
    promo_type: str | None = None
    promo_days: int | None = None
    promo_plan_name_ru: str | None = None
    promo_plan_name_en: str | None = None
    promo_discount_percent: int | None = None


class CabinetBalanceHistoryResponse(BaseModel):
    items: list[CabinetBalanceHistoryItem]
    total: int
    page: int
    page_size: int


# ─── Feed queries ────────────────────────────────────────────────────────────

def _payment_feed(user_id: int):
    failed_payment_visible = or_(
        ~Payment.status.in_(["failed", "cancelled"]),
        Payment.terminal_at.is_(None),
        Payment.terminal_at >= datetime.now(timezone.utc) - _FAILED_PAYMENT_VISIBILITY,
    )
    return select(
        literal(_SOURCE_PAYMENT).label("source"),
        Payment.id.label("id"),
        Payment.created_at.label("created_at"),
    ).where(
        Payment.user_id == user_id,
        Payment.payment_type.in_(_HISTORY_PAYMENT_TYPES),
        failed_payment_visible,
    )


def _referral_feed(user_id: int):
    return select(
        literal(_SOURCE_REFERRAL).label("source"),
        ReferralEarning.id.label("id"),
        ReferralEarning.created_at.label("created_at"),
    ).where(
        or_(
            ReferralEarning.referrer_id == user_id,
            and_(ReferralEarning.kind == "referred_bonus", ReferralEarning.referred_id == user_id),
        )
    )


def _adjustment_feed(user_id: int):
    return select(
        literal(_SOURCE_ADJUSTMENT).label("source"),
        AdminBalanceAdjustment.id.label("id"),
        AdminBalanceAdjustment.created_at.label("created_at"),
    ).where(
        AdminBalanceAdjustment.target_user_id_snapshot == user_id,
        AdminBalanceAdjustment.balance_after > AdminBalanceAdjustment.balance_before,
    )


# ─── Item builders ───────────────────────────────────────────────────────────

def _payment_history_source(payment: Payment) -> HistorySource | None:
    if payment.provider == "balance":
        return "balance"
    if payment.provider == "campaign" and payment.promo_type == "balance_topup":
        return "bonus"
    if payment.provider == "promo" and payment.promo_type == "balance_topup":
        return "promo"
    return None


def _payment_item(payment: Payment) -> CabinetBalanceHistoryItem:
    is_promo = payment.payment_type == "promo"
    subscription_plan = (
        payment.plan if payment.payment_type in ("subscription", "gift") else None
    )
    status_page = has_status_page(payment)
    return CabinetBalanceHistoryItem(
        id=payment.id,
        uuid=payment.uuid,
        provider=payment.provider,
        payment_type=payment.payment_type,
        history_source=_payment_history_source(payment),
        payment_id=payment.id if status_page else None,
        plan_id=subscription_plan.id if subscription_plan else None,
        plan_icon_revision=subscription_plan.icon_revision if subscription_plan else None,
        plan_name=subscription_plan.name if subscription_plan else None,
        amount=signed_history_amount(payment),
        currency=payment.currency,
        status="processing" if payment.status in ("creating", "stars_reserved", "stars_approved", "provisioning", "reconciliation") or (payment.status == "pending" and payment.provider_confirmed_status) else payment.status,
        payment_method=payment.payment_method,
        payment_method_display=(
            payment_method_display_name(payment.provider, payment.payment_method)
            if payment.provider in PAYMENT_SYSTEM_PROVIDERS
            else None
        ),
        external_id=payment.external_id,
        payment_url=payment.payment_url if status_page else None,
        created_at=payment.created_at,
        completed_at=payment.completed_at,
        usd_amount=payment.usd_amount,
        usd_rub_rate_at_payment=payment.usd_rub_rate_at_payment,
        promo_code=payment.promo_code if is_promo else None,
        promo_type=payment.promo_type if is_promo else None,
        promo_days=payment.promo_days if is_promo else None,
        promo_plan_name_ru=payment.promo_plan.name_ru if is_promo and payment.promo_plan else None,
        promo_plan_name_en=payment.promo_plan.name_en if is_promo and payment.promo_plan else None,
        promo_discount_percent=payment.promo_discount_percent if is_promo else None,
    )


def _referral_history_source(earning: ReferralEarning) -> HistorySource:
    if earning.kind == "cashback" or (earning.kind is None and not earning.is_bonus):
        return "cashback"
    if earning.kind in ("referrer_bonus", "referred_bonus"):
        return "bonus"
    return "referral_reward"


def _credit_item(
    *, row_id: int, row_uuid: UUID, source: HistorySource, amount: Decimal, created_at: datetime
) -> CabinetBalanceHistoryItem:
    return CabinetBalanceHistoryItem(
        id=row_id,
        uuid=row_uuid,
        provider=source,
        payment_type="balance",
        history_source=source,
        plan_name=None,
        amount=amount,
        currency="RUB",
        status="completed",
        payment_method=None,
        payment_method_display=None,
        external_id=None,
        payment_url=None,
        created_at=created_at,
        completed_at=created_at,
        usd_amount=None,
        usd_rub_rate_at_payment=None,
    )


def _referral_item(earning: ReferralEarning) -> CabinetBalanceHistoryItem:
    return _credit_item(
        row_id=earning.id,
        row_uuid=earning.uuid,
        source=_referral_history_source(earning),
        amount=earning.amount,
        created_at=earning.created_at,
    )


def _adjustment_item(adjustment: AdminBalanceAdjustment) -> CabinetBalanceHistoryItem:
    return _credit_item(
        row_id=adjustment.id,
        row_uuid=adjustment.uuid,
        source="support",
        amount=adjustment.balance_after - adjustment.balance_before,
        created_at=adjustment.created_at,
    )


async def _load_by_ids(db: AsyncSession, model, ids: list[int], *options) -> dict[int, object]:
    if not ids:
        return {}
    result = await db.execute(select(model).options(*options).where(model.id.in_(ids)))
    return {row.id: row for row in result.scalars().all()}


# ─── Route ───────────────────────────────────────────────────────────────────

@router.get("/balance/history", response_model=CabinetBalanceHistoryResponse)
async def get_me_balance_history(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20),
    session: dict = CabinetAuth,
    db: AsyncSession = DB,
):
    user = await _get_session_user(db, session)
    if page_size not in _PAGE_SIZES:
        page_size = 20

    feed = union_all(
        _payment_feed(user.id), _referral_feed(user.id), _adjustment_feed(user.id)
    ).subquery("balance_history")
    total = int(await db.scalar(select(func.count()).select_from(feed)) or 0)
    rows = (
        await db.execute(
            select(feed.c.source, feed.c.id)
            .order_by(feed.c.created_at.desc(), feed.c.source.asc(), feed.c.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()

    def ids_for(source: int) -> list[int]:
        return [row.id for row in rows if row.source == source]

    payments = await _load_by_ids(
        db, Payment, ids_for(_SOURCE_PAYMENT), selectinload(Payment.plan), selectinload(Payment.promo_plan)
    )
    earnings = await _load_by_ids(db, ReferralEarning, ids_for(_SOURCE_REFERRAL))
    adjustments = await _load_by_ids(db, AdminBalanceAdjustment, ids_for(_SOURCE_ADJUSTMENT))

    items = []
    for row in rows:
        if row.source == _SOURCE_PAYMENT:
            items.append(_payment_item(payments[row.id]))
        elif row.source == _SOURCE_REFERRAL:
            items.append(_referral_item(earnings[row.id]))
        else:
            items.append(_adjustment_item(adjustments[row.id]))

    return CabinetBalanceHistoryResponse(items=items, total=total, page=page, page_size=page_size)
