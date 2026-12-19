from collections import defaultdict, deque
import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from functools import wraps

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import selectinload, undefer

from app.api.deps import DB, AdminAuth
from app.models import GiftCode, Payment, Plan, PlanPeriod, User
from app.models.gift import GIFT_STATUS_ACTIVATING, GIFT_STATUS_AVAILABLE, GIFT_STATUS_REVOKED
from app.schemas.plan_location import (
    PlanLocationCategoryRead,
    PlanLocationGroupRead,
    PlanLocationRead,
)
from app.services.plan_labels import plan_key_from_names
from app.services.plan_locations import (
    SquadLocationCatalog,
    build_plan_locations,
    empty_squad_catalog,
    load_squad_locations,
)
from app.services.plan_sync import enqueue_plan_sync, plan_config_changed, remnawave_plan_config_signature
from app.services.plan_icons import InvalidPlanIcon, download_plan_icon, store_plan_icon
from app.services.payment_checker import TERMINAL_STATUSES
from app.services import user_notify

router = APIRouter(prefix="/admin/plans", tags=["admin-plans"])

_PLAN_TYPES = ("trial", "periodic", "daily")
_TRAFFIC_RESET_MODES = ("global_monthly", "billing_cycle_monthly")


def _retry_deadlock(func):
    @wraps(func)
    async def wrapped(*args, **kwargs):
        db = kwargs.get("db", args[-1] if args else None)
        for attempt in range(3):
            try:
                return await func(*args, **kwargs)
            except DBAPIError as exc:
                cause = exc.orig
                code = getattr(cause, "sqlstate", None) or getattr(getattr(cause, "__cause__", None), "sqlstate", None)
                if code not in ("40P01", "55P03"):
                    raise
                await db.rollback()
                if attempt == 2:
                    raise HTTPException(status_code=503, detail="plan_update_conflict") from exc
                await asyncio.sleep(0.05 * (attempt + 1))
    return wrapped


class AdminPlanPeriodIn(BaseModel):
    duration_days: int = Field(gt=0)
    price: Decimal = Field(ge=0)


class AdminPlanPeriodOut(BaseModel):
    id: int
    duration_days: int
    price: Decimal


class AdminPlanBase(BaseModel):
    model_config = ConfigDict(extra="ignore")

    plan_type: str
    name_ru: str
    name_en: str
    description_ru: str | None = None
    description_en: str | None = None
    is_active: bool = True
    is_archived: bool = False
    privilege_ids: list[int] = []
    sort_order: int = 0
    traffic_limit_bytes: int | None = None
    device_limit_default: int = 3
    device_limit_max: int | None = None
    device_addon_price_per_30_days: Decimal | None = None
    traffic_addon_enabled: bool = False
    traffic_addon_price_per_gb: Decimal | None = None
    traffic_reset_mode: str | None = None
    daily_price: Decimal | None = None
    trial_days: int | None = None
    trial_carry_over_enabled: bool | None = None
    squad_ids: list[str] = []
    periods: list[AdminPlanPeriodIn] = []
    icon_source_url: str | None = Field(default=None, max_length=2048)


class AdminPlanCreate(AdminPlanBase):
    name_ru: str = Field(min_length=1, max_length=128)
    name_en: str = Field(max_length=128)
    device_addon_price_per_30_days: Decimal | None = Field(default=None, ge=0)
    traffic_addon_price_per_gb: Decimal | None = Field(default=None, ge=0)
    daily_price: Decimal | None = Field(default=None, ge=0)
    trial_days: int | None = Field(default=None, ge=0)


class AdminPlanUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    plan_type: str | None = None
    name_ru: str | None = Field(default=None, max_length=128)
    name_en: str | None = Field(default=None, max_length=128)
    description_ru: str | None = None
    description_en: str | None = None
    is_active: bool | None = None
    is_archived: bool | None = None
    privilege_ids: list[int] | None = None
    sort_order: int | None = None
    traffic_limit_bytes: int | None = None
    device_limit_default: int | None = None
    device_limit_max: int | None = None
    device_addon_price_per_30_days: Decimal | None = Field(default=None, ge=0)
    traffic_addon_enabled: bool | None = None
    traffic_addon_price_per_gb: Decimal | None = Field(default=None, ge=0)
    traffic_reset_mode: str | None = None
    daily_price: Decimal | None = Field(default=None, ge=0)
    trial_days: int | None = Field(default=None, ge=0)
    trial_carry_over_enabled: bool | None = None
    squad_ids: list[str] | None = None
    periods: list[AdminPlanPeriodIn] | None = None
    icon_source_url: str | None = Field(default=None, max_length=2048)


class AdminPlan(AdminPlanBase):
    id: int
    periods: list[AdminPlanPeriodOut] = []
    icon_revision: int | None = None
    locations: list[PlanLocationRead] = Field(default_factory=list)
    location_categories: list[PlanLocationCategoryRead] = Field(default_factory=list)
    location_groups: list[PlanLocationGroupRead] = Field(default_factory=list)


async def _prepare_icon(url: str | None):
    if url is None:
        return None
    try:
        return await download_plan_icon(url)
    except InvalidPlanIcon as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc


def _validate_plan_type(plan_type: str) -> None:
    if plan_type not in _PLAN_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"plan_type must be one of {_PLAN_TYPES}",
        )


def _validate_traffic_reset_mode(mode: str | None) -> None:
    if mode is not None and mode not in _TRAFFIC_RESET_MODES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"traffic_reset_mode must be one of {_TRAFFIC_RESET_MODES}",
        )


def _sync_legacy_fields(plan: Plan, periods: list[AdminPlanPeriodIn] | None) -> None:
    if plan.plan_type == "periodic":
        if periods:
            plan.duration_days = periods[0].duration_days
            plan.price = periods[0].price
        elif plan.duration_days is None or plan.price is None:
            plan.duration_days = 1
            plan.price = Decimal("0")
    elif plan.plan_type == "daily":
        plan.duration_days = 1
        plan.price = plan.daily_price or Decimal("0")
    elif plan.plan_type == "trial":
        plan.duration_days = plan.trial_days or 0
        plan.price = Decimal("0")


async def _load_plan(db: AsyncSession, plan_id: int, *, for_update: bool = False) -> Plan:
    query = select(Plan).options(
        selectinload(Plan.periods),
    ).where(Plan.id == plan_id).execution_options(populate_existing=True)
    if for_update:
        query = query.options(undefer(Plan.icon_data)).with_for_update()
    result = await db.execute(query)
    plan = result.scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found")
    return plan


def _open_plan_payments(plan_id: int):
    return Payment.status.not_in(TERMINAL_STATUSES), or_(
        Payment.plan_id == plan_id,
        (Payment.pending_purchase_plan_id == plan_id) & Payment.pending_purchase_consumed_at.is_(None),
    )


async def _refund_unused_gifts(db: AsyncSession, plan_id: int, period_ids: set[int] | None = None) -> None:
    query = select(GiftCode.id, GiftCode.payment_id).where(GiftCode.plan_id == plan_id)
    if period_ids is not None:
        if not period_ids:
            return
        query = query.where(GiftCode.plan_period_id.in_(period_ids))
    rows = (await db.execute(query.order_by(GiftCode.id))).all()
    for gift_id, payment_id in rows:
        # Match the activation/dispute lock order: purchase payment, gift, user.
        payment = await db.scalar(
            select(Payment).where(Payment.id == payment_id).with_for_update().execution_options(populate_existing=True)
        ) if payment_id else None
        gift = await db.scalar(
            select(GiftCode).where(GiftCode.id == gift_id).with_for_update().execution_options(populate_existing=True)
        )
        if gift is None or gift.status not in (GIFT_STATUS_AVAILABLE, GIFT_STATUS_ACTIVATING):
            continue
        if gift.status == GIFT_STATUS_ACTIVATING:
            raise HTTPException(status_code=409, detail="gift_activation_in_progress")
        # Payment.amount is the RUB price snapshot; currency describes the
        # provider denomination (e.g. XTR or USDT), not the balance currency.
        if (payment is None or payment.status != "completed" or payment.amount < 0
                or gift.purchaser_user_id is None):
            raise HTTPException(status_code=409, detail="gift_refund_unavailable")
        purchaser_id = gift.purchaser_user_id
        seen: set[int] = set()
        purchaser = None
        while purchaser_id is not None and purchaser_id not in seen and len(seen) < 20:
            seen.add(purchaser_id)
            purchaser = await db.scalar(
                select(User).where(User.id == purchaser_id).with_for_update().execution_options(populate_existing=True)
            )
            if purchaser is None or purchaser.merged_into_user_id is None:
                break
            purchaser_id = purchaser.merged_into_user_id
        if purchaser is None or purchaser.merged_into_user_id is not None or payment.user_id != purchaser.id:
            raise HTTPException(status_code=409, detail="gift_refund_unavailable")
        from app.services.subscription_state import mutate_user_balance
        await mutate_user_balance(db, purchaser, delta=payment.amount)
        gift.status = GIFT_STATUS_REVOKED
        db.add(Payment(
            user_id=purchaser.id, amount=payment.amount, currency="RUB", provider="gift_refund",
            payment_type="balance", status="completed", confirmation_method="gift_refund",
            external_id=f"gift:{gift.id}", completed_at=datetime.now(timezone.utc),
        ))
        await user_notify.add_notification(
            db, purchaser, "gift_refunded",
            message=f"Неактивированный подарок отменён. На баланс возвращено {payment.amount} ₽.",
        )


async def _replace_periods(db: AsyncSession, plan: Plan, periods: list[AdminPlanPeriodIn]) -> None:
    rows = await db.execute(
        select(Payment.plan_period_id, Payment.pending_purchase_period_id).where(*_open_plan_payments(plan.id))
    )
    protected = {period_id for row in rows for period_id in row}
    gift_periods = set((await db.scalars(select(GiftCode.plan_period_id).where(
        GiftCode.plan_id == plan.id, GiftCode.status.in_((GIFT_STATUS_AVAILABLE, GIFT_STATUS_ACTIVATING)),
        GiftCode.plan_period_id.is_not(None),
    ))).all())
    existing = defaultdict(deque)
    for period in sorted(plan.periods, key=lambda p: (p.id not in protected, p.id not in gift_periods, p.id)):
        existing[period.duration_days, period.price].append(period)

    updated = []
    for period in periods:
        matches = existing[period.duration_days, period.price]
        updated.append(matches.popleft() if matches else PlanPeriod(
            duration_days=period.duration_days, price=period.price,
        ))
    if any(period.id in protected for matches in existing.values() for period in matches):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="plan_period_has_open_payments")
    removed_ids = {period.id for matches in existing.values() for period in matches}
    if removed_ids & gift_periods:
        removed = {period.id: period for matches in existing.values() for period in matches}
        gifts = (await db.scalars(select(GiftCode).where(
            GiftCode.plan_period_id.in_(removed_ids),
            GiftCode.status.in_((GIFT_STATUS_AVAILABLE, GIFT_STATUS_ACTIVATING)),
        ).order_by(GiftCode.id).with_for_update().execution_options(populate_existing=True))).all()
        for gift in gifts:
            if gift.status == GIFT_STATUS_ACTIVATING:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="gift_activation_in_progress")
            if gift.purchased_duration_days is None:
                period = removed.get(gift.plan_period_id)
                if period is None or period.duration_days <= 0:
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="gift_period_unavailable")
                gift.purchased_duration_days = period.duration_days
    plan.periods = updated


async def _require_default_terms_editable(db: AsyncSession, plan_id: int) -> None:
    query = select(Payment.id).where(
        Payment.status.not_in(TERMINAL_STATUSES),
        or_(
            (Payment.plan_id == plan_id)
            & (Payment.payment_type == "subscription")
            & Payment.plan_period_id.is_(None),
            (Payment.pending_purchase_plan_id == plan_id)
            & Payment.pending_purchase_consumed_at.is_(None)
            & Payment.pending_purchase_period_id.is_(None),
        ),
    ).limit(1)
    with db.no_autoflush:
        open_payment_id = await db.scalar(query)
    if open_payment_id is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="plan_defaults_have_open_payments")


def _to_admin_plan(
    plan: Plan, squad_locations: SquadLocationCatalog | None = None
) -> AdminPlan:
    locations, legacy_categories, location_groups = build_plan_locations(
        plan.squad_ids or [], squad_locations or empty_squad_catalog()
    )
    return AdminPlan(
        id=plan.id, plan_type=plan.plan_type, name_ru=plan.name_ru, name_en=plan.name_en,
        description_ru=plan.description_ru, description_en=plan.description_en,
        is_active=plan.is_active, is_archived=plan.is_archived,
        privilege_ids=list(plan.privilege_ids or []), sort_order=plan.sort_order,
        traffic_limit_bytes=plan.traffic_limit_bytes,
        device_limit_default=plan.device_limit_default, device_limit_max=plan.device_limit_max,
        device_addon_price_per_30_days=plan.device_addon_price_per_30_days,
        traffic_addon_enabled=plan.traffic_addon_enabled,
        traffic_addon_price_per_gb=plan.traffic_addon_price_per_gb,
        traffic_reset_mode=plan.traffic_reset_mode,
        daily_price=plan.daily_price, trial_days=plan.trial_days,
        trial_carry_over_enabled=plan.trial_carry_over_enabled,
        squad_ids=list(plan.squad_ids or []),
        icon_source_url=plan.icon_source_url, icon_revision=plan.icon_revision,
        locations=locations,
        location_categories=legacy_categories,
        location_groups=location_groups,
        periods=[
            AdminPlanPeriodOut(id=p.id, duration_days=p.duration_days, price=p.price)
            for p in sorted(plan.periods, key=lambda p: p.duration_days)
        ],
    )


@router.get("", response_model=list[AdminPlan], dependencies=[AdminAuth])
async def list_admin_plans(db: AsyncSession = DB):
    result = await db.execute(
        select(Plan).options(selectinload(Plan.periods)).order_by(Plan.sort_order, Plan.id)
    )
    squad_locations = await load_squad_locations(db)
    return [_to_admin_plan(p, squad_locations) for p in result.scalars().unique().all()]


@router.get("/{plan_id}", response_model=AdminPlan, dependencies=[AdminAuth])
async def get_admin_plan(plan_id: int, db: AsyncSession = DB):
    plan = await _load_plan(db, plan_id)
    return _to_admin_plan(plan, await load_squad_locations(db))


@router.post("", response_model=AdminPlan, status_code=status.HTTP_201_CREATED, dependencies=[AdminAuth])
async def create_admin_plan(body: AdminPlanCreate, db: AsyncSession = DB):
    _validate_plan_type(body.plan_type)
    _validate_traffic_reset_mode(body.traffic_reset_mode)
    key = plan_key_from_names(body.name_en, body.name_ru)
    if not key:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="invalid_plan_name",
        )
    existing = await db.scalar(select(Plan.id).where(Plan.name == key))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="duplicate_plan_name",
        )
    icon = await _prepare_icon(body.icon_source_url)

    plan = Plan(
        name=key,
        name_ru=body.name_ru, name_en=body.name_en,
        description_ru=body.description_ru, description_en=body.description_en,
        plan_type=body.plan_type, is_active=body.is_active, is_archived=body.is_archived,
        privilege_ids=body.privilege_ids, sort_order=body.sort_order,
        traffic_limit_bytes=body.traffic_limit_bytes,
        device_limit_default=body.device_limit_default, device_limit_max=body.device_limit_max,
        device_addon_price_per_30_days=body.device_addon_price_per_30_days,
        traffic_addon_enabled=body.traffic_addon_enabled,
        traffic_addon_price_per_gb=body.traffic_addon_price_per_gb,
        traffic_reset_mode=body.traffic_reset_mode,
        daily_price=body.daily_price, trial_days=body.trial_days,
        trial_carry_over_enabled=body.trial_carry_over_enabled,
        squad_ids=body.squad_ids,
    )
    _sync_legacy_fields(plan, body.periods)
    store_plan_icon(plan, body.icon_source_url, icon)
    plan.periods = [PlanPeriod(duration_days=p.duration_days, price=p.price) for p in body.periods]

    db.add(plan)
    await db.flush()
    await db.commit()
    plan = await _load_plan(db, plan.id)
    return _to_admin_plan(plan, await load_squad_locations(db))


@router.patch("/{plan_id}", response_model=AdminPlan, dependencies=[AdminAuth])
@_retry_deadlock
async def update_admin_plan(plan_id: int, body: AdminPlanUpdate, db: AsyncSession = DB):
    icon_supplied = "icon_source_url" in body.model_fields_set
    icon = await _prepare_icon(body.icon_source_url) if icon_supplied else None
    await db.execute(text("SET LOCAL lock_timeout = '250ms'"))
    plan = await _load_plan(db, plan_id, for_update=True)
    stars_hold = await db.scalar(select(Payment.id).where(
        Payment.plan_id == plan_id, Payment.provider == "telegram_stars",
        Payment.status.in_(("stars_reserved", "stars_approved", "pending")),
    ).limit(1))
    if stars_hold is not None:
        raise HTTPException(status_code=409, detail="plan_has_open_stars_reservation")
    before_signature = remnawave_plan_config_signature(plan)
    before_plan_type = plan.plan_type
    before_default_terms = plan.duration_days, plan.price
    if body.periods is not None:
        await _replace_periods(db, plan, body.periods)

    if body.plan_type is not None:
        _validate_plan_type(body.plan_type)
    _validate_traffic_reset_mode(
        body.traffic_reset_mode if body.traffic_reset_mode is not None else plan.traffic_reset_mode
    )
    for name_field in ("name_ru", "name_en"):
        if name_field in body.model_fields_set and getattr(body, name_field) is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="invalid_plan_name",
            )

    data = body.model_dump(exclude_unset=True, exclude={"periods", "icon_source_url"})
    for field, value in data.items():
        setattr(plan, field, value)

    if (
        body.periods is not None
        or plan.plan_type != before_plan_type
        or (plan.plan_type == "daily" and "daily_price" in data)
        or (plan.plan_type == "trial" and "trial_days" in data)
    ):
        _sync_legacy_fields(plan, body.periods if body.periods is not None else plan.periods)
    if (plan.duration_days, plan.price) != before_default_terms:
        await _require_default_terms_editable(db, plan_id)

    new_key = plan_key_from_names(plan.name_en, plan.name_ru)
    if not new_key:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="invalid_plan_name",
        )
    if new_key != plan.name:
        collision = await db.scalar(
            select(Plan.id).where(Plan.name == new_key, Plan.id != plan.id)
        )
        if collision is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="duplicate_plan_name",
            )
        old_key = plan.name
        plan.name = new_key
        # A concurrent checkout may already hold a matching User and wait
        # for this Plan through an FK. Bound the wait and retry the entire
        # edit after rollback instead of deadlocking the customer's payment.
        await db.execute(
            update(User).where(User.current_plan_name == old_key).values(
                current_plan_name=new_key
            )
        )
    if icon_supplied:
        store_plan_icon(plan, body.icon_source_url, icon)

    if plan_config_changed(plan, before_signature):
        plan.config_revision += 1
        await enqueue_plan_sync(db, plan)

    await db.commit()
    plan = await _load_plan(db, plan.id)
    return _to_admin_plan(plan, await load_squad_locations(db))


@router.delete("/{plan_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[AdminAuth])
@_retry_deadlock
async def delete_admin_plan(plan_id: int, db: AsyncSession = DB):
    await _load_plan(db, plan_id)
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="plan_deletion_disabled")
