from fastapi import APIRouter, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CabinetAuth, DB
from app.api.v1.me_common import _get_and_lock_session_user
from app.schemas.rollypay import (
    RollyPayInvoiceResponse,
    RollyPayPurchaseRequest,
    RollyPayTopupRequest,
    rollypay_invoice_response,
)
from app.services import payment_invoice
from app.services import rollypay as rollypay_svc
from app.services.payment_invoice import check_payment_cooldown
from app.services.payment_provider_settings import require_provider_enabled
from app.services.user import checkout
from app.api.v1.me_payments import (
    _load_purchasable_period,
    _prepare_subscription_user,
    _quote_purchase,
)

router = APIRouter(prefix="/me", tags=["cabinet"])


@router.post("/subscription/purchase/rollypay", response_model=RollyPayInvoiceResponse)
async def purchase_me_subscription_rollypay(
    body: RollyPayPurchaseRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    await require_provider_enabled(db, "rollypay")
    method_key = rollypay_svc.canonical_method_key(body.payment_method)
    method = await checkout.require_rollypay_method(db, method_key, scope="site")
    checkout.require_remnawave_online()
    user, membership_override = await _prepare_subscription_user(db, session)
    plan, period = await _load_purchasable_period(
        db, user, body.plan_id, body.period_id, is_gift=body.is_gift
    )
    await check_payment_cooldown(db, user.id, "rollypay")
    quote = await _quote_purchase(
        db, user, plan, period, body.device_addon_quantity, membership_override,
        is_gift=body.is_gift,
    )
    payment = checkout.subscription_payment(
        user,
        plan,
        period,
        amount=quote.total,
        provider="rollypay",
        currency="RUB",
        payment_method=method_key,
        promo_code=quote.discount_code,
        device_addon_target=quote.resulting_device_addon_count,
        device_addon_quantity=body.device_addon_quantity,
        gift=body.is_gift,
    )
    result = await payment_invoice.create_rollypay_invoice(
        db,
        payment,
        user=user,
        amount_rub=quote.total,
        method_key=method_key,
        invoice_type="subscription",
        markup_pct=method.markup_percent,
    )
    return rollypay_invoice_response(payment, result)


@router.post("/balance/topup/rollypay", response_model=RollyPayInvoiceResponse)
async def topup_me_balance_rollypay(
    body: RollyPayTopupRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    await require_provider_enabled(db, "rollypay")
    method_key = rollypay_svc.canonical_method_key(body.payment_method)
    method = await checkout.require_rollypay_method(db, method_key, scope="site")
    await checkout.require_topup_within_maximum(db, body.amount)
    user = await _get_and_lock_session_user(db, session)
    await check_payment_cooldown(db, user.id, "rollypay", "balance")
    payment = checkout.topup_payment(
        user,
        amount=body.amount,
        provider="rollypay",
        currency="RUB",
        payment_method=method_key,
    )
    result = await payment_invoice.create_rollypay_invoice(
        db,
        payment,
        user=user,
        amount_rub=body.amount,
        method_key=method_key,
        invoice_type="topup",
        markup_pct=method.markup_percent,
    )
    return rollypay_invoice_response(payment, result)
