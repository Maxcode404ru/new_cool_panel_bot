from fastapi import APIRouter, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, InternalAuth
from app.api.v1.payments import (
    _get_user_locked,
    _prepare_subscription_purchase,
    _price_subscription_purchase,
    _resolve_plan_period,
)
from app.schemas.rollypay import (
    RollyPayBotPurchaseRequest,
    RollyPayBotTopupRequest,
    RollyPayInvoiceResponse,
    rollypay_invoice_response,
)
from app.services import payment_invoice
from app.services.payment_invoice import check_payment_cooldown
from app.services.payment_provider_settings import require_provider_enabled
from app.services.user import checkout

router = APIRouter(prefix="/payments", tags=["payments"])


@router.post(
    "/rollypay/create",
    response_model=RollyPayInvoiceResponse,
    dependencies=[InternalAuth],
)
async def create_rollypay_invoice(body: RollyPayBotPurchaseRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "rollypay")
    method_key = body.payment_method
    method = await checkout.require_rollypay_method(db, method_key, scope="bot")
    checkout.require_remnawave_online("remnawave_unavailable")
    user, membership_override = await _prepare_subscription_purchase(db, body.telegram_id)
    plan, period = await _resolve_plan_period(db, user, body.plan_id, body.period_id)
    amount, discount_code, error_code, addon_target = await _price_subscription_purchase(
        db, user, plan, period, membership_override
    )
    if error_code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_code)
    await check_payment_cooldown(db, user.id, "rollypay")
    payment = checkout.subscription_payment(
        user,
        plan,
        period,
        amount=amount,
        provider="rollypay",
        currency="RUB",
        payment_method=method_key,
        promo_code=discount_code,
        device_addon_target=addon_target,
    )
    result = await payment_invoice.create_rollypay_invoice(
        db,
        payment,
        amount_rub=amount,
        method_key=method_key,
        markup_pct=method.markup_percent,
    )
    return rollypay_invoice_response(payment, result)


@router.post(
    "/rollypay/topup",
    response_model=RollyPayInvoiceResponse,
    dependencies=[InternalAuth],
)
async def create_rollypay_topup(body: RollyPayBotTopupRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "rollypay")
    method_key = body.payment_method
    method = await checkout.require_rollypay_method(db, method_key, scope="bot")
    if body.amount_rub < method.min_amount_rub:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="payment_amount_below_minimum")
    await checkout.require_topup_within_maximum(db, body.amount_rub)
    user = await _get_user_locked(db, body.telegram_id)
    await check_payment_cooldown(db, user.id, "rollypay", "balance")
    payment = checkout.topup_payment(
        user,
        amount=body.amount_rub,
        provider="rollypay",
        currency="RUB",
        payment_method=method_key,
    )
    result = await payment_invoice.create_rollypay_invoice(
        db,
        payment,
        amount_rub=body.amount_rub,
        method_key=method_key,
        markup_pct=method.markup_percent,
    )
    return rollypay_invoice_response(payment, result)
