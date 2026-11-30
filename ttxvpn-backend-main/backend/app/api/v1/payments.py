from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from typing import Literal
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, InternalAuth, reject_banned_user
from app.api.v1.users_common import bot_user_read
from app.config import settings
from app.models import Payment, Plan, PlanPeriod, User
from app.schemas.payment import (
    MoxinInvoiceResponse, moxin_invoice_response,
    HeleketInvoiceResponse,
    PaymentCheckResponse,
    PlategaInvoiceResponse,
    heleket_invoice_response,
    platega_invoice_response,
)
from app.schemas.user import UserRead
from app.services import device_addon, payment_invoice
from app.services import payment_methods as payment_methods_svc
from app.services import platega as platega_svc
from app.services import user_service
from app.services.user import checkout
from app.services.payment_invoice import check_payment_cooldown
from app.services.payment_provider_settings import require_provider_enabled
from app.services.plan_labels import localized_plan_name, resolve_language
from app.services.remnawave import RemnawaveSquadNotFound
from app.services.exchange_rate import compute_payment_usd_fields

router = APIRouter(prefix="/payments", tags=["payments"])


async def _get_user_locked(db: AsyncSession, telegram_id: int) -> User:
    result = await db.execute(
        select(User).where(User.telegram_id == telegram_id).with_for_update().execution_options(populate_existing=True)
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    await reject_banned_user(db, user)
    return user


async def _price_subscription_purchase(
    db: AsyncSession, user: User, plan: Plan, period: PlanPeriod | None,
    community_membership_override: bool | None = None,
) -> tuple[Decimal, str | None, str | None, int | None]:
    if period is None:
        amount, discount_code = await user_service.compute_discounted_price(
            db, user, plan.id, plan.price, community_membership_override=community_membership_override
        )
        return amount, discount_code, None, None
    quote = await user_service.quote_subscription_purchase(
        db, user, plan, period, 0, community_membership_override
    )
    return quote.total, quote.discount_code, quote.error_code, quote.resulting_device_addon_count


async def _prepare_subscription_purchase(
    db: AsyncSession, telegram_id: int,
) -> tuple[User, bool | None]:
    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    await reject_banned_user(db, user)
    membership_override = await checkout.refresh_membership_for_pricing(db, user)
    return await _get_user_locked(db, telegram_id), membership_override


async def _resolve_plan_period(
    db: AsyncSession, user: User, plan_id: int, period_id: int | None
) -> tuple[Plan, PlanPeriod | None]:
    return await checkout.load_purchasable_plan(db, user, plan_id, period_id, periodic_only=False)


# ─── Subscription quote ───────────────────────────────────────────────────────

class SubscriptionQuoteRequest(BaseModel):
    telegram_id: int
    plan_id: int
    period_id: int | None = None


class SubscriptionQuoteResponse(BaseModel):
    mode: str
    plan_price: Decimal
    auto_renew_addon_price: Decimal
    switch_addon_surcharge: Decimal
    total: Decimal
    converted_days: int
    resulting_device_addon_count: int
    promo_code: str | None = None
    error_code: str | None = None


@router.post("/subscription/quote", response_model=SubscriptionQuoteResponse, dependencies=[InternalAuth])
async def quote_subscription(body: SubscriptionQuoteRequest, db: AsyncSession = DB):
    user_result = await db.execute(select(User).where(User.telegram_id == body.telegram_id))
    user = user_result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    membership_override = await checkout.refresh_membership_for_pricing(db, user)
    plan, period = await _resolve_plan_period(db, user, body.plan_id, body.period_id)
    if period is None:
        amount, discount_code = await user_service.compute_discounted_price(
            db, user, plan.id, plan.price,
            community_membership_override=membership_override,
        )
        return SubscriptionQuoteResponse(
            mode="fresh", plan_price=amount, auto_renew_addon_price=Decimal("0"),
            switch_addon_surcharge=Decimal("0"), total=amount, converted_days=0,
            resulting_device_addon_count=0, promo_code=discount_code,
        )
    quote = await user_service.quote_subscription_purchase(
        db, user, plan, period, 0, membership_override
    )
    return SubscriptionQuoteResponse(
        mode=quote.mode,
        plan_price=quote.plan_price,
        auto_renew_addon_price=quote.auto_renew_addon_price,
        switch_addon_surcharge=quote.switch_addon_surcharge,
        total=quote.total,
        converted_days=quote.converted_days,
        resulting_device_addon_count=quote.resulting_device_addon_count,
        promo_code=quote.discount_code,
        error_code=quote.error_code,
    )


# ─── Telegram Stars ───────────────────────────────────────────────────────────

async def _find_stars_payment(db: AsyncSession, telegram_charge_id: str) -> Payment | None:
    result = await db.execute(
        select(Payment).where(
            Payment.provider == "telegram_stars", Payment.external_id == telegram_charge_id
        )
    )
    return result.scalar_one_or_none()


class StarsActivateRequest(BaseModel):
    telegram_id: int
    plan_id: int
    period_id: int | None = None
    telegram_charge_id: str
    stars_amount: int
    quoted_plan_price_rub: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    promo_code: str | None = Field(default=None, max_length=64)


class StarsTopupRequest(BaseModel):
    telegram_id: int
    telegram_charge_id: str
    stars_amount: int


@router.post("/stars/topup", response_model=UserRead, dependencies=[InternalAuth])
async def topup_stars(body: StarsTopupRequest, db: AsyncSession = DB):
    user = await user_service.get_user_by_telegram_id(db, body.telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if await _find_stars_payment(db, body.telegram_charge_id):
        return await bot_user_read(db, user)

    await reject_banned_user(db, user)

    stars_method = await payment_methods_svc.get_stars_method(db)
    rate = stars_method.rate_to_rub if stars_method and stars_method.rate_to_rub is not None else Decimal(
        str(settings.stars_to_rub_rate)
    )
    rub_amount = Decimal(str(body.stars_amount)) * Decimal(str(rate))

    payment = Payment(
        user_id=user.id,
        plan_id=None,
        amount=rub_amount,
        currency="XTR",
        provider="telegram_stars",
        external_id=body.telegram_charge_id,
        status="pending",
        payment_type="balance",
        payment_method="stars",
    )
    db.add(payment)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        return await bot_user_read(db, await user_service.get_user_by_telegram_id(db, body.telegram_id))

    updated_user = await user_service.complete_balance_payment(db, payment, confirmation_method="stars")
    if not updated_user:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Failed to credit balance")
    return await bot_user_read(db, updated_user)


@router.post("/stars/activate", response_model=UserRead, dependencies=[InternalAuth])
async def activate_stars(body: StarsActivateRequest, db: AsyncSession = DB):
    checkout.require_remnawave_online()

    user = await user_service.get_user_by_telegram_id(db, body.telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if await _find_stars_payment(db, body.telegram_charge_id):
        return await bot_user_read(db, user)

    await reject_banned_user(db, user)

    plan, period = await _resolve_plan_period(db, user, body.plan_id, body.period_id)
    base_price = period.price if period else plan.price
    if body.quoted_plan_price_rub is not None:
        if body.quoted_plan_price_rub > base_price:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid_quoted_plan_price")
        amount = body.quoted_plan_price_rub
        discount_code = body.promo_code
    else:
        amount, discount_code = await user_service.compute_discounted_price(
            db, user, plan.id, base_price, period.id if period else None,
            community_membership_override=False,
        )

    payment = Payment(
        user_id=user.id,
        plan_id=plan.id,
        plan_period_id=period.id if period else None,
        amount=amount,
        currency="XTR",
        provider="telegram_stars",
        external_id=body.telegram_charge_id,
        status="pending",
        payment_type="subscription",
        promo_code=discount_code,
    )
    db.add(payment)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        return await bot_user_read(db, await user_service.get_user_by_telegram_id(db, body.telegram_id))

    try:
        updated_user = await user_service.complete_subscription_payment(db, payment, confirmation_method="stars")
    except RemnawaveSquadNotFound:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="plan_unavailable")
    if not updated_user:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Failed to activate subscription")
    return await bot_user_read(db, updated_user)


# ─── Heleket ─────────────────────────────────────────────────────────────────

class HeleketInvoiceRequest(BaseModel):
    telegram_id: int
    plan_id: int
    period_id: int | None = None
    currency: str = "USDT"


@router.post("/heleket/create", response_model=HeleketInvoiceResponse, dependencies=[InternalAuth])
async def create_heleket_invoice(body: HeleketInvoiceRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "heleket")
    method = await checkout.require_heleket_method(db)
    checkout.require_remnawave_online()

    option = checkout.require_heleket_option(method, body.currency)
    currency, networks = payment_methods_svc.heleket_invoice_target(method, option)
    _, markup_pct = payment_methods_svc.effective_min_markup(method, option)

    user, membership_override = await _prepare_subscription_purchase(db, body.telegram_id)
    plan, period = await _resolve_plan_period(db, user, body.plan_id, body.period_id)
    amount, discount_code, error_code, addon_target = await _price_subscription_purchase(
        db, user, plan, period, membership_override
    )
    if error_code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_code)

    await check_payment_cooldown(db, user.id, "heleket")

    usd_fields = await compute_payment_usd_fields(db, "heleket", amount)
    payment = checkout.subscription_payment(
        user, plan, period, amount=amount, provider="heleket", currency=currency,
        payment_method=currency.lower(), promo_code=discount_code,
        device_addon_target=addon_target, **usd_fields,
    )
    result = await payment_invoice.create_heleket_invoice(
        db, payment, user=user, amount_rub=float(amount), currency=currency,
        markup_pct=float(markup_pct), networks=networks,
    )
    return heleket_invoice_response(payment, result, currency=currency, rub_amount=float(amount))


# ─── Platega ─────────────────────────────────────────────────────────────────

class PlategaInvoiceRequest(BaseModel):
    telegram_id: int
    plan_id: int
    period_id: int | None = None
    method_id: int = 2


@router.post("/platega/create", response_model=PlategaInvoiceResponse, dependencies=[InternalAuth])
async def create_platega_invoice(body: PlategaInvoiceRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "platega")
    method = await checkout.require_platega_method(db, body.method_id)
    checkout.require_remnawave_online()

    _, markup_pct = payment_methods_svc.effective_min_markup(method, None)

    user, membership_override = await _prepare_subscription_purchase(db, body.telegram_id)
    plan, period = await _resolve_plan_period(db, user, body.plan_id, body.period_id)
    amount, discount_code, error_code, addon_target = await _price_subscription_purchase(
        db, user, plan, period, membership_override
    )
    if error_code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_code)

    await check_payment_cooldown(db, user.id, "platega")

    payment = checkout.subscription_payment(
        user, plan, period, amount=amount, provider="platega", currency="RUB",
        payment_method=platega_svc.METHOD_SLUGS.get(body.method_id, str(body.method_id)),
        promo_code=discount_code, device_addon_target=addon_target,
    )
    result = await payment_invoice.create_platega_invoice(
        db, payment, user=user, amount_rub=float(amount), method_id=body.method_id,
        invoice_type="subscription",
        tariff_name=localized_plan_name(plan, resolve_language(None, user)),
        markup_pct=float(markup_pct),
    )
    return platega_invoice_response(payment, result)


# ─── Balance ─────────────────────────────────────────────────────────────────

class BalancePurchaseRequest(BaseModel):
    telegram_id: int
    plan_id: int
    period_id: int | None = None


@router.post("/balance/purchase", response_model=UserRead, dependencies=[InternalAuth])
async def purchase_balance(body: BalancePurchaseRequest, db: AsyncSession = DB):
    checkout.require_remnawave_online()

    user, membership_override = await _prepare_subscription_purchase(db, body.telegram_id)
    plan, period = await _resolve_plan_period(db, user, body.plan_id, body.period_id)
    amount, discount_code, error_code, addon_target = await _price_subscription_purchase(
        db, user, plan, period, membership_override
    )
    if error_code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_code)

    return await bot_user_read(db, await checkout.purchase_from_balance(
        db, user, plan, period, amount=amount, promo_code=discount_code,
        device_addon_target=addon_target,
    ))


# ─── Device add-on ──────────────────────────────────────────────────────────

class DeviceAddonPurchaseRequest(BaseModel):
    telegram_id: int
    quantity: int = 1


class DeviceAddonPurchaseResponse(BaseModel):
    status: str
    price: Decimal
    required_topup: Decimal | None = None
    devices_total: int | None = None
    balance: Decimal


@router.post("/device-addon/purchase", response_model=DeviceAddonPurchaseResponse, dependencies=[InternalAuth])
async def purchase_device_addon(body: DeviceAddonPurchaseRequest, db: AsyncSession = DB):
    if body.quantity < 1 or body.quantity > 20:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid_quantity")
    checkout.require_remnawave_online()

    user = await _get_user_locked(db, body.telegram_id)
    plan = await checkout.require_current_plan(db, user)

    try:
        success, reason, price = await user_service.apply_device_addon(db, user, plan, body.quantity)
    except RemnawaveSquadNotFound:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="plan_unavailable")

    if not success:
        if reason == "insufficient_balance":
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={"code": reason, "price": str(price), "required_topup": str(price - user.balance)},
            )
        if reason == "device_addon_unavailable":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=reason)

    return DeviceAddonPurchaseResponse(
        status="ok",
        price=price,
        devices_total=user_service.compute_remnawave_fields(plan, user)["hwid_device_limit"],
        balance=user.balance,
    )


class DeviceAddonQuoteRequest(BaseModel):
    telegram_id: int
    quantity: int = 1


class DeviceAddonQuoteResponse(BaseModel):
    price: Decimal
    error_code: str | None = None


@router.post("/device-addon/quote", response_model=DeviceAddonQuoteResponse, dependencies=[InternalAuth])
async def quote_device_addon(body: DeviceAddonQuoteRequest, db: AsyncSession = DB):
    user_result = await db.execute(select(User).where(User.telegram_id == body.telegram_id))
    user = user_result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    plan = await checkout.require_current_plan(db, user)

    price, error_code = user_service.price_device_addon_increase(plan, user, body.quantity)
    return DeviceAddonQuoteResponse(price=price, error_code=error_code)


class DeviceAddonDecreaseRequest(BaseModel):
    telegram_id: int
    target_count: int


class DeviceAddonDecreaseResponse(BaseModel):
    status: str
    current_count: int
    pending_target: int | None
    effective_from: str = "next_renewal"


@router.post("/device-addon/decrease", response_model=DeviceAddonDecreaseResponse, dependencies=[InternalAuth])
async def decrease_device_addon(body: DeviceAddonDecreaseRequest, db: AsyncSession = DB):
    user = await _get_user_locked(db, body.telegram_id)
    now = datetime.now(timezone.utc)
    current_count = device_addon.active_addon_count(user, now)
    success, reason = user_service.schedule_device_addon_decrease(user, body.target_count)
    if not success:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)
    await db.commit()
    return DeviceAddonDecreaseResponse(
        status="ok", current_count=current_count, pending_target=user.device_addon_pending_count,
    )


# ─── Heleket Topup ───────────────────────────────────────────────────────────

class HeleketTopupRequest(BaseModel):
    telegram_id: int
    amount_rub: float = Field(gt=0, allow_inf_nan=False)
    currency: str = "USDT"


@router.post("/heleket/topup", response_model=HeleketInvoiceResponse, dependencies=[InternalAuth])
async def create_heleket_topup(body: HeleketTopupRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "heleket")
    method = await checkout.require_heleket_method(db)

    option = checkout.require_heleket_option(method, body.currency)
    currency, networks = payment_methods_svc.heleket_invoice_target(method, option)

    min_amount, markup_pct = payment_methods_svc.effective_min_markup(method, option)
    if body.amount_rub < min_amount:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Amount below minimum {min_amount}",
        )
    await checkout.require_topup_within_maximum(db, body.amount_rub)

    user = await _get_user_locked(db, body.telegram_id)

    await check_payment_cooldown(db, user.id, "heleket", "balance")

    rub_amount = round(body.amount_rub, 2)
    usd_fields = await compute_payment_usd_fields(db, "heleket", Decimal(str(rub_amount)))
    payment = checkout.topup_payment(
        user, amount=Decimal(str(rub_amount)), provider="heleket", currency=currency,
        payment_method=currency.lower(), **usd_fields,
    )
    result = await payment_invoice.create_heleket_invoice(
        db, payment, user=user, amount_rub=rub_amount, currency=currency,
        markup_pct=float(markup_pct), networks=networks,
    )
    return heleket_invoice_response(payment, result, currency=currency, rub_amount=rub_amount)


# ─── Platega Topup ───────────────────────────────────────────────────────────

class PlategaTopupRequest(BaseModel):
    telegram_id: int
    amount_rub: float = Field(gt=0, allow_inf_nan=False)
    method_id: int = 2


@router.post("/platega/topup", response_model=PlategaInvoiceResponse, dependencies=[InternalAuth])
async def create_platega_topup(body: PlategaTopupRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "platega")
    method = await checkout.require_platega_method(db, body.method_id)

    min_amount, markup_pct = payment_methods_svc.effective_min_markup(method, None)
    if body.amount_rub < min_amount:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Amount below minimum {min_amount}",
        )
    await checkout.require_topup_within_maximum(db, body.amount_rub)

    user = await _get_user_locked(db, body.telegram_id)

    await check_payment_cooldown(db, user.id, "platega", "balance")

    rub_amount = round(body.amount_rub, 2)
    payment = checkout.topup_payment(
        user, amount=Decimal(str(rub_amount)), provider="platega", currency="RUB",
        payment_method=platega_svc.METHOD_SLUGS.get(body.method_id, str(body.method_id)),
    )
    result = await payment_invoice.create_platega_invoice(
        db, payment, user=user, amount_rub=rub_amount, method_id=body.method_id,
        invoice_type="topup", tariff_name=None, markup_pct=float(markup_pct),
    )
    return platega_invoice_response(payment, result)


# ─── Moxin ────────────────────────────────────────────────────────────────

class MoxinInvoiceRequest(BaseModel):
    telegram_id: int
    plan_id: int = Field(gt=0)
    period_id: int | None = Field(default=None, gt=0)
    method_key: Literal["sbp", "crypto"] = "sbp"


class MoxinBotTopupRequest(BaseModel):
    telegram_id: int
    amount_rub: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method_key: Literal["sbp", "crypto"] = "sbp"


@router.post("/moxin/create", response_model=MoxinInvoiceResponse, dependencies=[InternalAuth])
async def create_moxin_invoice(body: MoxinInvoiceRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "moxin")
    method = await checkout.require_moxin_method(db, body.method_key, scope="bot")
    checkout.require_remnawave_online("remnawave_unavailable")
    user, membership_override = await _prepare_subscription_purchase(db, body.telegram_id)
    plan, period = await _resolve_plan_period(db, user, body.plan_id, body.period_id)
    amount, discount_code, error_code, addon_target = await _price_subscription_purchase(
        db, user, plan, period, membership_override
    )
    if error_code:
        raise HTTPException(status_code=400, detail=error_code)
    await check_payment_cooldown(db, user.id, "moxin")
    payment = checkout.subscription_payment(
        user, plan, period, amount=amount, provider="moxin", currency="RUB",
        payment_method=body.method_key, promo_code=discount_code, device_addon_target=addon_target,
    )
    result = await payment_invoice.create_moxin_invoice(
        db, payment, user=user, amount_rub=amount, method_key=body.method_key,
        invoice_type="subscription", markup_pct=method.markup_percent,
    )
    return moxin_invoice_response(payment, result)


@router.post("/moxin/topup", response_model=MoxinInvoiceResponse, dependencies=[InternalAuth])
async def create_moxin_topup(body: MoxinBotTopupRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "moxin")
    method = await checkout.require_moxin_method(db, body.method_key, scope="bot")
    if body.amount_rub < method.min_amount_rub:
        raise HTTPException(status_code=400, detail="payment_amount_below_minimum")
    await checkout.require_topup_within_maximum(db, body.amount_rub)
    user = await _get_user_locked(db, body.telegram_id)
    await check_payment_cooldown(db, user.id, "moxin", "balance")
    payment = checkout.topup_payment(
        user, amount=body.amount_rub, provider="moxin", currency="RUB", payment_method=body.method_key,
    )
    result = await payment_invoice.create_moxin_invoice(
        db, payment, user=user, amount_rub=body.amount_rub, method_key=body.method_key,
        invoice_type="topup", markup_pct=method.markup_percent,
    )
    return moxin_invoice_response(payment, result)


# ─── Manual payment check ────────────────────────────────────────────────────

@router.post("/{provider}/check/{payment_id}", response_model=PaymentCheckResponse, dependencies=[InternalAuth])
async def check_payment(provider: str, payment_id: int, telegram_id: int, db: AsyncSession = DB):
    if provider not in ("heleket", "platega", "moxin", "cispay", "rollypay"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported provider")

    result = await db.execute(
        select(Payment, User)
        .join(User, Payment.user_id == User.id)
        .where(
            Payment.id == payment_id,
            Payment.provider == provider,
            User.telegram_id == telegram_id,
        )
    )
    owner_payment = result.one_or_none()
    if not owner_payment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")
    payment, owner = owner_payment
    await reject_banned_user(db, owner)

    checked = await payment_invoice.check_payment_status(db, payment)
    return PaymentCheckResponse(**asdict(checked))
