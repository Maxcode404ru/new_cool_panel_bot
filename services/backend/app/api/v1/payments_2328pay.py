from dataclasses import asdict

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, InternalAuth, reject_banned_user
from app.api.v1.payments import (
    _get_user_locked,
    _prepare_subscription_purchase,
    _price_subscription_purchase,
    _resolve_plan_period,
)
from app.models import Payment, User
from app.schemas.pay2328 import (
    Pay2328BotPurchaseRequest,
    Pay2328BotTopupRequest,
    Payment2328InvoiceResponse,
    pay2328_invoice_response,
)
from app.schemas.payment import PaymentCheckResponse
from app.services import payment_invoice
from app.services.exchange_rate import compute_payment_usd_fields
from app.services.payment_invoice import check_payment_cooldown
from app.services.payment_provider_settings import require_provider_enabled
from app.services.user import checkout

router = APIRouter(prefix="/payments", tags=["payments"])


@router.post(
    "/2328pay/create",
    response_model=Payment2328InvoiceResponse,
    dependencies=[InternalAuth],
)
async def create_2328pay_invoice(body: Pay2328BotPurchaseRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "2328pay")
    method = await checkout.require_2328pay_method(db, scope="bot")
    checkout.require_remnawave_online("remnawave_unavailable")
    user, membership_override = await _prepare_subscription_purchase(db, body.telegram_id)
    plan, period = await _resolve_plan_period(
        db, user, body.plan_id, body.period_id, is_gift=body.is_gift
    )
    amount, discount_code, error_code, addon_target = await _price_subscription_purchase(
        db, user, plan, period, membership_override,
        device_addon_quantity=body.device_addon_quantity, is_gift=body.is_gift,
    )
    if error_code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_code)
    await check_payment_cooldown(db, user.id, "2328pay")
    usd_fields = await compute_payment_usd_fields(db, "2328pay", amount)
    payment = checkout.subscription_payment(
        user,
        plan,
        period,
        amount=amount,
        provider="2328pay",
        currency="RUB",
        payment_method="crypto",
        promo_code=discount_code,
        device_addon_target=addon_target,
        device_addon_quantity=body.device_addon_quantity,
        gift=body.is_gift,
        **usd_fields,
    )
    result = await payment_invoice.create_2328pay_invoice(
        db,
        payment,
        user=user,
        amount_rub=amount,
        invoice_type="subscription",
        markup_pct=method.markup_percent,
    )
    return pay2328_invoice_response(payment, result)


@router.post(
    "/2328pay/topup",
    response_model=Payment2328InvoiceResponse,
    dependencies=[InternalAuth],
)
async def create_2328pay_topup(body: Pay2328BotTopupRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "2328pay")
    method = await checkout.require_2328pay_method(db, scope="bot")
    await checkout.require_topup_within_maximum(db, body.amount_rub)
    user = await _get_user_locked(db, body.telegram_id)
    await check_payment_cooldown(db, user.id, "2328pay", "balance")
    usd_fields = await compute_payment_usd_fields(db, "2328pay", body.amount_rub)
    payment = checkout.topup_payment(
        user,
        amount=body.amount_rub,
        provider="2328pay",
        currency="RUB",
        payment_method="crypto",
        **usd_fields,
    )
    result = await payment_invoice.create_2328pay_invoice(
        db,
        payment,
        user=user,
        amount_rub=body.amount_rub,
        invoice_type="topup",
        markup_pct=method.markup_percent,
    )
    return pay2328_invoice_response(payment, result)


@router.post(
    "/2328pay/check/{payment_id}",
    response_model=PaymentCheckResponse,
    dependencies=[InternalAuth],
)
async def check_2328pay_payment(payment_id: int, telegram_id: int, db: AsyncSession = DB):
    result = await db.execute(
        select(Payment, User)
        .join(User, Payment.user_id == User.id)
        .where(
            Payment.id == payment_id,
            Payment.provider == "2328pay",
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


__all__ = ["router"]
